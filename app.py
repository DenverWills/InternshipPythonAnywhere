"""
Network Map - a Flask app that serves an interactive Leaflet map of
network devices (switches, wireless APs, IP cameras, IDFs, and any custom
types the user adds), with satellite/street base layers, rotatable and
draggable image overlays, and floor-level filtering.

Run with:  python app.py
Then open: http://localhost:5000
"""
import io
import json
import logging
import os
import random
import re
import secrets
import subprocess
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from functools import wraps

import fitz  # PyMuPDF - used to rasterize the first page of an uploaded PDF
import requests
from authlib.integrations.flask_client import OAuth
from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_user,
    logout_user,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import config
import ldap_client

# ------------------------------------------------------- YouTube live view ---
# Camera-type nodes show a live "Live View" popup on the map backed by a
# YouTube livestream (see get_node_stream below) - a plain client-side
# <iframe> embed, no RTSP/NVR/MediaMTX or any other backend plumbing
# needed at all beyond a public YouTube video id.
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_URL_PATTERNS = (
    re.compile(r"[?&]v=([A-Za-z0-9_-]{11})"),
    re.compile(r"youtu\.be/([A-Za-z0-9_-]{11})"),
    re.compile(r"/(?:live|embed|shorts)/([A-Za-z0-9_-]{11})"),
)


def _extract_youtube_id(value):
    """Accepts either a bare 11-character YouTube video/livestream id or a
    pasted watch/live/youtu.be/embed/shorts URL, and returns just the id
    ("" if `value` is blank or unrecognized) - so a node always stores one
    normalized value regardless of what an editor pastes into the form.
    Deliberately permissive rather than validated against YouTube's own
    API: the id only ever feeds a client-side iframe embed (see
    get_node_stream below), so an unrecognized/mistyped id just shows
    YouTube's own "video unavailable" state in the Live View popup rather
    than breaking anything server-side."""
    value = (value or "").strip()
    if not value:
        return ""
    if _YOUTUBE_ID_RE.match(value):
        return value
    for pattern in _YOUTUBE_URL_PATTERNS:
        m = pattern.search(value)
        if m:
            return m.group(1)
    return ""

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(config.MAX_UPLOAD_SIZE_MB * 1024 * 1024)

# Flask's app.logger has no level of its own set outside debug mode, so it
# falls back to the root logger's default (WARNING) - meaning every
# app.logger.info(...) call in this file (tile/vendor-cache fetch
# failures, the /live/ stream proxy's failure reason, etc.) was being
# silently dropped in production, since gunicorn.conf.py's `loglevel`
# only configures gunicorn's own "gunicorn.error"/"gunicorn.access"
# loggers, not this one. Reusing GUNICORN_LOG_LEVEL here (same default,
# "info") keeps the app's own diagnostic breadcrumbs actually visible in
# the server's console/log output without introducing a second
# log-level setting to keep in sync.
app.logger.setLevel(os.environ.get("GUNICORN_LOG_LEVEL", "info").upper())

_lock = threading.Lock()

UPLOAD_DIR = os.path.join(app.static_folder, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(config.PHOTOS_DIR, exist_ok=True)
os.makedirs(config.TILE_CACHE_DIR, exist_ok=True)
os.makedirs(config.VENDOR_CACHE_DIR, exist_ok=True)
ALLOWED_IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp", "svg", "pdf"}
TILE_COORD_MAX_Z = 22  # generous upper bound - both configured providers cap well below this


# --------------------------------------------------------------------- auth --
def _get_or_create_secret_key():
    """Session cookies are signed with this. Prefer an explicit SECRET_KEY
    env var; otherwise generate one on first run and persist it alongside
    the rest of data/ so it (and therefore every login session) survives
    container restarts instead of invalidating on every redeploy."""
    if config.SECRET_KEY:
        return config.SECRET_KEY
    os.makedirs(config.DATA_DIR, exist_ok=True)
    if os.path.exists(config.SECRET_KEY_FILE):
        with open(config.SECRET_KEY_FILE, "r") as f:
            existing = f.read().strip()
            if existing:
                return existing
    key = secrets.token_hex(32)
    with open(config.SECRET_KEY_FILE, "w") as f:
        f.write(key)
    return key


app.secret_key = _get_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = config.SESSION_COOKIE_SECURE

if config.TRUST_PROXY:
    # Only trust these headers when actually sitting behind a reverse
    # proxy we control - otherwise a client could spoof them.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


# ------------------------------------------------------------------ storage --
def _load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r") as f:
        return json.load(f)


def _save(path, data):
    """Crash-safe: writes the new content to a temp file in the same
    directory, then atomically renames it into place (os.replace). A
    plain open(path, "w") truncates the existing file before writing a
    single byte of the new content - if the process is killed mid-write
    (OOM, container restart, host power loss), that leaves a truncated,
    corrupt JSON file behind. os.replace is atomic on both POSIX and
    Windows, so any reader/writer only ever sees the fully-old or
    fully-new file, never a half-written one. Same pattern already used
    for the tile/vendor cache (_write_cache_file_atomically) - this is
    the same idea applied to the actual map data."""
    tmp_path = f"{path}.tmp-{uuid.uuid4().hex[:8]}"
    with open(tmp_path, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp_path, path)


def _ensure_safety_fields(items):
    """Back-fills the create/update/soft-delete tracking fields the data
    safety feature (see "data safety" section below) added onto any
    record saved before it existed - same idea as load_nodes()'s own
    "images" migration just below: every write path already re-saves the
    file in the new shape, so this only ever needs to run against
    whatever's still missing them. Used by every soft-deletable entity's
    load_*() function (nodes, shapes, layers, views)."""
    for item in items:
        item.setdefault("created_at", None)
        item.setdefault("created_by", None)
        item.setdefault("updated_at", None)
        item.setdefault("updated_by", None)
        item.setdefault("deleted_at", None)
        item.setdefault("deleted_by", None)
    return items


def load_nodes():
    nodes = _load(config.NODES_FILE, [])
    for n in nodes:
        # Nodes now support any number of attached photos via "images"
        # (a list of URLs). Older records (hand-entered, imported from the
        # drawio import script, or synced before this feature existed) only
        # ever had a single "image" string - fold that in here on read
        # rather than requiring a one-time migration script, since every
        # write path already re-saves the file in the new shape anyway.
        if "images" not in n:
            legacy = n.get("image")
            n["images"] = [legacy] if legacy else []
    return _ensure_safety_fields(nodes)


def save_nodes(nodes):
    _save(config.NODES_FILE, nodes)


def load_layers():
    return _ensure_safety_fields(_load(config.LAYERS_FILE, []))


def save_layers(layers):
    _save(config.LAYERS_FILE, layers)


def load_node_types():
    types = _load(config.NODE_TYPES_FILE, None)
    if types is None:
        types = dict(config.DEFAULT_NODE_TYPES)
        save_node_types(types)
    return types


def save_node_types(types):
    _save(config.NODE_TYPES_FILE, types)


def load_floors():
    floors = _load(config.FLOORS_FILE, None)
    if floors is None:
        floors = list(config.DEFAULT_FLOORS)
        save_floors(floors)
    return floors


def save_floors(floors):
    _save(config.FLOORS_FILE, floors)


def load_shapes():
    return _ensure_safety_fields(_load(config.SHAPES_FILE, []))


def save_shapes(shapes):
    _save(config.SHAPES_FILE, shapes)


def load_views():
    views = _load(config.VIEWS_FILE, None)
    if views is None:
        views = list(config.DEFAULT_VIEWS)
        save_views(views)
    return _ensure_safety_fields(views)


def save_views(views):
    _save(config.VIEWS_FILE, views)


def load_users():
    return _load(config.USERS_FILE, [])


def save_users(users):
    _save(config.USERS_FILE, users)


# ------------------------------------------------------------ data safety --
# Everything in this section backs the config page's "Data Safety" tab -
# soft-delete/trash, an audit log, warning on a stale overwrite, and
# versioned snapshots of data/ - see config.DEFAULT_DATA_SAFETY_SETTINGS
# for what each setting does. All four are separately toggleable at
# runtime (data/settings.json, managed via /api/settings) rather than
# fixed at deploy time, so an admin can turn any of them off without a
# restart if one ever gets in the way.
def load_settings():
    settings = _load(config.SETTINGS_FILE, None)
    if settings is None:
        settings = dict(config.DEFAULT_DATA_SAFETY_SETTINGS)
        save_settings(settings)
    else:
        # Fold in any settings keys added by a newer version of the app
        # that this on-disk file predates, so upgrading never crashes on
        # a missing key - existing values the admin already changed are
        # left alone.
        changed = False
        for key, value in config.DEFAULT_DATA_SAFETY_SETTINGS.items():
            if key not in settings:
                settings[key] = value
                changed = True
        if changed:
            save_settings(settings)
    return settings


def save_settings(settings):
    _save(config.SETTINGS_FILE, settings)


def _current_username():
    """Best-effort attribution for the audit log/snapshot commits/soft-
    delete records - falls back to "system" for anything triggered
    without a logged-in user in the request context (there currently
    isn't one, since every mutating route requires login, but this
    keeps _record_change safe to call from anywhere)."""
    try:
        if current_user and current_user.is_authenticated:
            return current_user.record.get("username") or current_user.get_id()
    except Exception:
        pass
    return "system"


def _now_iso():
    return datetime.now(timezone.utc).isoformat()



# ---- audit log --------------------------------------------------------------
def load_audit_log():
    return _load(config.AUDIT_LOG_FILE, [])


def save_audit_log(entries):
    _save(config.AUDIT_LOG_FILE, entries)


def _append_audit_entry(action, entity_type, entity_id, summary, settings):
    entries = load_audit_log()
    entries.append(
        {
            "id": f"audit-{uuid.uuid4().hex[:10]}",
            "when": _now_iso(),
            "who": _current_username(),
            "action": action,  # create | update | delete | restore | purge | snapshot
            "entity_type": entity_type,  # node | shape | layer | view | user | node_type | floor | data
            "entity_id": entity_id,
            "summary": summary,
        }
    )
    max_entries = settings.get("audit_log_max_entries") or 0
    if max_entries and len(entries) > max_entries:
        entries = entries[-max_entries:]
    save_audit_log(entries)


# ---- snapshots (git-backed) --------------------------------------------------
# Every commit is made against a repo rooted at data/ itself (data/.git),
# tracking only the JSON files - the tile/vendor caches and any photos/
# uploads live elsewhere on disk already, and are excluded via .gitignore
# below regardless. Never raises: a snapshot failing (git missing, disk
# full, permissions) must never take down the actual save it's
# describing, which has already succeeded by the time any of this runs.
_SNAPSHOT_AUTHOR_NAME = "Network Map"
_SNAPSHOT_AUTHOR_EMAIL = "network-map@localhost"
_snapshot_repo_ready = False


def _git_common_args():
    git_dir = os.path.join(config.DATA_DIR, ".git")
    return [
        "git",
        # Covers the (normally impossible here, since the app always runs
        # as the same user that owns this directory) case of a bind-mount
        # whose ownership doesn't match the container's UID - git 2.36+
        # otherwise refuses to operate on a repo it doesn't recognize as
        # "safely" owned.
        "-c", "safe.directory=*",
        "-c", f"user.name={_SNAPSHOT_AUTHOR_NAME}",
        "-c", f"user.email={_SNAPSHOT_AUTHOR_EMAIL}",
        "--git-dir", git_dir,
        "--work-tree", config.DATA_DIR,
    ]


def _ensure_snapshot_repo():
    global _snapshot_repo_ready
    if _snapshot_repo_ready:
        return
    git_dir = os.path.join(config.DATA_DIR, ".git")
    if not os.path.isdir(git_dir):
        subprocess.run(
            ["git", "-c", "safe.directory=*", "init", "-q", config.DATA_DIR],
            capture_output=True, timeout=10, check=True,
        )
    # Checked (and patched if needed) every time, not just on first-ever
    # init - so a deployment that already had a snapshot repo before
    # oidc_settings.json/ldap_settings.json existed still gets them
    # excluded once upgraded, rather than any of these files (which hold
    # OIDC/LDAP credentials in the clear - see load_oidc_settings() and
    # load_ldap_settings()) silently ending up committed to snapshot
    # history. ldap_ca_bundle.pem isn't a secret (a CA cert is public) but
    # is excluded too - see its comment in config.py.
    required_lines = ["tile_cache/", "vendor_cache/", "*.tmp-*", "secret_key.txt", "oidc_settings.json", "ldap_settings.json", "ldap_ca_bundle.pem"]
    gitignore_path = os.path.join(config.DATA_DIR, ".gitignore")
    existing = []
    if os.path.exists(gitignore_path):
        with open(gitignore_path) as f:
            existing = [line.strip() for line in f if line.strip()]
    missing = [line for line in required_lines if line not in existing]
    if missing:
        with open(gitignore_path, "a") as f:
            for line in missing:
                f.write(line + "\n")
    _snapshot_repo_ready = True


def _snapshot_commit(message):
    try:
        _ensure_snapshot_repo()
        args = _git_common_args()
        subprocess.run(args + ["add", "-A"], capture_output=True, timeout=10)
        # Deliberately not checked for a non-zero exit - that just means
        # "nothing changed since the last snapshot" (e.g. a save that
        # wrote byte-identical content), not a real failure.
        subprocess.run(args + ["commit", "-q", "-m", message], capture_output=True, timeout=10)
    except Exception as exc:  # noqa: BLE001 - a snapshot must never fail the request it's describing
        app.logger.warning("Data snapshot commit failed (continuing anyway): %s", exc)


def list_snapshots(limit=100):
    """Recent commits, newest first, as [{hash, when, message}, ...]."""
    try:
        _ensure_snapshot_repo()
        args = _git_common_args()
        result = subprocess.run(
            args + ["log", f"-{int(limit)}", "--date=iso-strict", "--pretty=format:%H%x1f%ad%x1f%s"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return []
        snapshots = []
        for line in result.stdout.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 3:
                snapshots.append({"hash": parts[0], "when": parts[1], "message": parts[2]})
        return snapshots
    except Exception as exc:  # noqa: BLE001
        app.logger.warning("Listing data snapshots failed: %s", exc)
        return []


def restore_snapshot(commit_hash):
    """Restores every tracked *.json file to exactly how it looked at
    commit_hash - never touches .git/.gitignore themselves. Doesn't
    rewrite history (no `git reset`): the restored state is left staged
    so the caller can commit it as a new snapshot, keeping the log
    append-only and the restore itself undoable, same as any other
    change."""
    _ensure_snapshot_repo()
    args = _git_common_args()
    subprocess.run(args + ["checkout", commit_hash, "--", "*.json"], check=True, capture_output=True, timeout=10)


def _record_change(action, entity_type, entity_id, summary):
    """Called once per logical mutation, from inside the same `with
    _lock:` block as the save(s) it's describing (after they've already
    happened) - appends an audit-log entry and takes a data/ snapshot,
    each gated by its own setting, both describing the same event so an
    audit entry and its corresponding snapshot commit stay easy to
    correlate. Safe to call unconditionally; each half no-ops if its
    setting is off."""
    settings = load_settings()
    if settings.get("audit_log_enabled", True):
        _append_audit_entry(action, entity_type, entity_id, summary, settings)
    if settings.get("data_snapshots_enabled", True):
        _snapshot_commit(f"{summary} ({_current_username()})")


# ---- soft delete --------------------------------------------------------------
def _mark_or_remove(items, item_id, id_field="id"):
    """Used by every soft-deletable entity's DELETE route below. Returns
    (found, items_to_save): with soft-delete on, the matching item is
    marked deleted in place and the same list is returned (unchanged
    length); with it off, the item is actually removed and a shorter list
    is returned - so exactly one setting controls this for every entity
    type at once."""
    if load_settings().get("soft_delete_enabled", True):
        item = next((i for i in items if i[id_field] == item_id), None)
        if item is None:
            return False, items
        item["deleted_at"] = _now_iso()
        item["deleted_by"] = _current_username()
        return True, items
    new_items = [i for i in items if i[id_field] != item_id]
    return len(new_items) != len(items), new_items


def _visible(items):
    """What every normal GET/list route returns - hides soft-deleted
    records without needing every route to repeat the same filter
    expression."""
    return [i for i in items if not i.get("deleted_at")]


def _trashed(items):
    return [i for i in items if i.get("deleted_at")]


# ---- stale-write protection ---------------------------------------------------
def _check_stale(record, payload):
    """Returns a (body, status) error tuple if payload carries an
    expected_updated_at that doesn't match the record's actual
    updated_at - meaning someone else's change landed since whoever's
    calling this last loaded their copy - or None if it's safe to
    proceed. A payload that doesn't include expected_updated_at at all
    skips the check entirely (last-write-wins, exactly like before this
    feature existed) so older or not-yet-updated callers keep working
    unchanged; only callers that opt in by sending it get protected."""
    if not load_settings().get("stale_write_protection_enabled", True):
        return None
    expected = payload.get("expected_updated_at")
    if expected is None:
        return None
    if record.get("updated_at") != expected:
        return (
            jsonify(
                {
                    "error": "stale_write",
                    "message": "This was changed by someone else since you loaded it. Reload to see the latest version before saving again.",
                }
            ),
            409,
        )
    return None


def _ensure_bootstrap_admin():
    """Seed a single local admin account the very first time the app runs
    (i.e. data/users.json doesn't exist yet) so there's always a way to log
    in - after that, accounts are managed entirely through the Users panel
    / users API, and this is never consulted again."""
    if os.path.exists(config.USERS_FILE):
        return
    password = config.INITIAL_ADMIN_PASSWORD or secrets.token_urlsafe(12)
    admin = {
        "id": f"user-{uuid.uuid4().hex[:8]}",
        "username": config.INITIAL_ADMIN_USERNAME,
        "email": config.INITIAL_ADMIN_EMAIL,
        "name": "Administrator",
        "password_hash": generate_password_hash(password),
        "role": "admin",
        "auth_source": "local",
        "oidc_sub": None,
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_login": None,
    }
    save_users([admin])
    banner = "=" * 72
    lines = [banner, f"[auth] Created initial admin account - username: {admin['username']!r}"]
    if config.INITIAL_ADMIN_PASSWORD:
        lines.append("[auth] Using INITIAL_ADMIN_PASSWORD from the environment.")
    else:
        lines.append(f"[auth] Generated password (change it after logging in): {password}")
    lines.append(banner)
    print("\n".join(lines), flush=True)


_ensure_bootstrap_admin()


# ------------------------------------------------------------ flask-login --
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login_page"


class AppUser(UserMixin):
    """Thin Flask-Login wrapper around a raw user dict from users.json."""

    def __init__(self, record):
        self.record = record

    def get_id(self):
        return self.record["id"]

    @property
    def role(self):
        return self.record.get("role", "user")

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_editor(self):
        # Admins implicitly have editor-level access too - "editor" is the
        # role that can create/edit/delete map data (nodes, shapes, image
        # layers, floors, node types, saved views)
        # without also being able to manage other users. Plain "user" is a
        # read-only viewer: can see the whole map but not change it.
        return self.role in ("admin", "editor")


@login_manager.user_loader
def load_logged_in_user(user_id):
    user = next((u for u in load_users() if u["id"] == user_id), None)
    if user is None or not user.get("active", True):
        return None
    return AppUser(user)


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            return jsonify({"error": "Admin privileges required"}), 403
        return fn(*args, **kwargs)

    return wrapper


def editor_required(fn):
    """Gates every endpoint that creates/edits/deletes map data (nodes,
    shapes, image layers, floors, node types, saved views).
    Admins pass too, since is_editor is true for both roles. Plain
    "user" accounts get a 403 - they're read-only viewers of the map."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_editor:
            return jsonify({"error": "Editor privileges required"}), 403
        return fn(*args, **kwargs)

    return wrapper


def _safe_next_path(path):
    """Only ever redirect to a same-site relative path after login - never
    follow an attacker-supplied absolute/protocol-relative ?next= URL."""
    if path and path.startswith("/") and not path.startswith("//"):
        return path
    return "/"


# --------------------------------------------------------- OIDC (Keycloak) --
# Same first-run-seed-then-JSON-is-authoritative pattern as
# load_ldap_settings() below, just for data/oidc_settings.json - it
# holds the OIDC client secret in the clear and gets the same
# git-snapshot exclusion (see _ensure_snapshot_repo's required_lines).
def load_oidc_settings():
    settings = _load(config.OIDC_SETTINGS_FILE, None)
    if settings is None:
        settings = dict(config.DEFAULT_OIDC_SETTINGS)
        save_oidc_settings(settings)
    else:
        changed = False
        for key, value in config.DEFAULT_OIDC_SETTINGS.items():
            if key not in settings:
                settings[key] = value
                changed = True
        if changed:
            save_oidc_settings(settings)
    return settings


def save_oidc_settings(settings):
    _save(config.OIDC_SETTINGS_FILE, settings)


def _apply_oidc_settings(settings):
    """Pushes the persisted OIDC settings into config's own module
    attributes and rebuilds the Authlib OAuth client against them.

    Unlike a plain `requests` call (which would read fresh config
    attributes on every single call, so updating those attributes alone
    would be enough), Authlib's Flask integration registers a
    named client once via oauth.register() and caches its resolved
    metadata/session on the `oauth` object itself - just updating
    config.OIDC_* wouldn't touch that cached registration. So this
    discards the whole `oauth` object and builds a fresh one every time,
    which sidesteps needing to know anything about Authlib's internal
    client cache. Called once at startup (with whatever's already on
    disk, or the env-var-seeded defaults on a first run) and again after
    every successful PUT /api/settings/oidc, so a settings change takes
    effect immediately for the next login attempt - no restart needed.
    If OIDC ever behaves oddly right after a settings change in a long-
    running process, a full app restart is always a safe fallback."""
    global oauth
    config.OIDC_ISSUER = (settings.get("issuer") or "").strip().rstrip("/")
    config.OIDC_CLIENT_ID = (settings.get("client_id") or "").strip()
    config.OIDC_CLIENT_SECRET = settings.get("client_secret") or ""
    config.OIDC_ENABLED = bool(config.OIDC_ISSUER and config.OIDC_CLIENT_ID and config.OIDC_CLIENT_SECRET)
    config.OIDC_BUTTON_LABEL = settings.get("button_label") or "Sign in with SSO"
    config.OIDC_CA_BUNDLE = settings.get("ca_bundle") or ""
    config.OIDC_VERIFY_SSL = bool(settings.get("verify_ssl", True))
    config.OIDC_ADMIN_EMAILS_RAW = settings.get("admin_emails") or ""
    config.OIDC_ADMIN_EMAILS = {
        e.strip().lower() for e in config.OIDC_ADMIN_EMAILS_RAW.split(",") if e.strip()
    }

    oauth = OAuth(app)
    if config.OIDC_ENABLED:
        oidc_client_kwargs = {"scope": "openid email profile"}
        if config.OIDC_CA_BUNDLE:
            # Trust this specific CA (e.g. an internal/private one) for
            # every request this client makes to Keycloak - discovery,
            # token exchange, and userinfo alike - instead of only the
            # public trust store. `verify` here accepts a path to a PEM
            # file, same as requests' own `verify=` parameter (Authlib's
            # HTTP client is requests-based under the hood).
            oidc_client_kwargs["verify"] = config.OIDC_CA_BUNDLE
            # Belt-and-suspenders: also honored directly by the
            # underlying `requests` library for any call Authlib makes
            # outside the main client session (e.g. JWKS fetches), in
            # case client_kwargs alone doesn't reach every internal
            # request.
            os.environ.setdefault("REQUESTS_CA_BUNDLE", config.OIDC_CA_BUNDLE)
        elif not config.OIDC_VERIFY_SSL:
            # Insecure - only ever meant as a stopgap on a trusted
            # internal network when OIDC_CA_BUNDLE isn't available yet.
            oidc_client_kwargs["verify"] = False
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        oauth.register(
            name="keycloak",
            server_metadata_url=f"{config.OIDC_ISSUER}/.well-known/openid-configuration",
            client_id=config.OIDC_CLIENT_ID,
            client_secret=config.OIDC_CLIENT_SECRET,
            client_kwargs=oidc_client_kwargs,
        )


_apply_oidc_settings(load_oidc_settings())


# --------------------------------------------------- LDAP / Active Directory --
# Same first-run-seed-then-JSON-is-authoritative pattern as
# load_oidc_settings() above, just for data/ldap_settings.json - it holds
# the service account's password in the clear and gets the same
# git-snapshot exclusion (see _ensure_snapshot_repo's required_lines).
def load_ldap_settings():
    settings = _load(config.LDAP_SETTINGS_FILE, None)
    if settings is None:
        settings = dict(config.DEFAULT_LDAP_SETTINGS)
        save_ldap_settings(settings)
    else:
        changed = False
        for key, value in config.DEFAULT_LDAP_SETTINGS.items():
            if key not in settings:
                settings[key] = value
                changed = True
        if changed:
            save_ldap_settings(settings)
    return settings


def save_ldap_settings(settings):
    _save(config.LDAP_SETTINGS_FILE, settings)


def _apply_ldap_settings(settings):
    """Pushes the persisted LDAP settings into config's own module
    attributes - unlike OIDC's Authlib client, ldap_client.py takes the
    settings dict directly on every call (see login_page()) rather than
    reading config.LDAP_* itself, so this is really just about keeping
    config.LDAP_ENABLED (and the individual attributes, for anything that
    still reads them directly, e.g. a future background job) in sync with
    whatever's now saved. Called once at startup and again after every
    successful PUT /api/settings/ldap or CA bundle upload/removal, so a
    settings change takes effect immediately for the next login attempt -
    no restart needed."""
    config.LDAP_HOST = (settings.get("host") or "").strip()
    config.LDAP_PORT = int(settings.get("port") or 636)
    config.LDAP_USE_SSL = bool(settings.get("use_ssl", True))
    config.LDAP_VERIFY_SSL = bool(settings.get("verify_ssl", True))
    config.LDAP_BIND_DN = (settings.get("bind_dn") or "").strip()
    config.LDAP_BIND_PASSWORD = settings.get("bind_password") or ""
    config.LDAP_BASE_DN = (settings.get("base_dn") or "").strip()
    config.LDAP_USER_FILTER = settings.get("user_filter") or config.DEFAULT_LDAP_SETTINGS["user_filter"]
    config.LDAP_ACCESS_GROUP_DN = (settings.get("access_group_dn") or "").strip()
    config.LDAP_TIMEOUT = float(settings.get("timeout") or 5)
    # Access-group DN is deliberately part of this check (not just "host/
    # bind account/base DN present") - see config.py's LDAP_ACCESS_GROUP_DN
    # comment for why LDAP login must never be enabled without it.
    config.LDAP_ENABLED = bool(
        config.LDAP_HOST and config.LDAP_BIND_DN and config.LDAP_BIND_PASSWORD
        and config.LDAP_BASE_DN and config.LDAP_ACCESS_GROUP_DN
    )


_apply_ldap_settings(load_ldap_settings())


# Endpoints reachable without being logged in. Everything else - every
# other page and every other /api/* route - requires an authenticated
# session.
#
# The map and help pages, and every read-only endpoint they need to
# render (nodes/layers/shapes/floors/node types/saved views/config/tiles/
# vendor assets/camera stream/current-user), are deliberately public so
# a logged-out "guest" can view the whole map read-only with no account
# at all - see get_me() below for the guest identity this returns, and
# the "profile icon" account menu in static/js/app.js for how a guest
# reaches the login page. Every *write* route (create/update/delete
# anything) still goes through @editor_required/@admin_required, which
# reject an unauthenticated request regardless of this list - being
# public here only ever grants read access.
PUBLIC_ENDPOINTS = {
    "login_page",
    "logout",
    "login_oidc",
    "login_oidc_callback",
    "auth_config",
    "healthz",
    "static",
    "index",
    "help_page",
    "app_config",
    "get_me",
    "get_nodes",
    "get_node_types",
    "get_floors",
    "get_shapes",
    "get_node_stream",
    "get_layers",
    "get_views",
    "get_tile",
    "vendor_cache_asset",
}


@app.before_request
def _require_login():
    if request.endpoint is None or request.endpoint in PUBLIC_ENDPOINTS:
        return
    if current_user.is_authenticated:
        return
    if request.path.startswith("/api/"):
        return jsonify({"error": "Authentication required"}), 401
    return redirect(url_for("login_page", next=request.path))


# --------------------------------------------------------------------- pages --
@app.route("/")
def index():
    return send_from_directory("templates", "index.html")


@app.route("/config")
def config_page():
    """The separate site-configuration page (Views/Floors/Types/
    Sync/Layers/Account/Users) - same login requirement as everything else
    (enforced by _require_login above), with each tab's own actions further
    gated server-side by @editor_required / @admin_required exactly like
    the main map page."""
    return send_from_directory("templates", "config.html")


@app.route("/help")
def help_page():
    """A standalone how-to/reference page consolidating every explanatory
    "hint" that used to live scattered across the map and configuration
    pages - same login requirement as the rest of the app, no special
    role gating (everyone benefits from the how-to content, regardless of
    role)."""
    return send_from_directory("templates", "help.html")


@app.route("/healthz")
def healthz():
    """Lightweight liveness/readiness check for a process manager or
    uptime monitor - just checks that this process is up and its data
    directory is actually readable/writable."""
    try:
        os.makedirs(config.DATA_DIR, exist_ok=True)
        probe = os.path.join(config.DATA_DIR, ".healthz_probe")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except OSError as exc:
        return jsonify({"status": "error", "detail": str(exc)}), 503
    return jsonify({"status": "ok"})


@app.route("/config.json")
def app_config():
    return jsonify(
        {
            "default_center": config.DEFAULT_MAP_CENTER,
            "default_zoom": config.DEFAULT_MAP_ZOOM,
            "node_shapes": config.NODE_SHAPES,
            "status_colors": config.STATUS_COLORS,
            # The real upstream URL template for each basemap layer - not
            # used for the primary tile src (that's always our own
            # /tile-cache/ proxy, see app.js), only as a client-side
            # fallback for a tile our server can't serve from cache and
            # can't (or isn't configured to) fetch itself. Whatever the
            # browser manages to fetch this way gets POSTed back to
            # /tile-cache/... to populate the shared cache for everyone.
            "tile_layers": {
                name: {"url": cfg["url"], "subdomains": list(cfg["subdomains"])}
                for name, cfg in config.TILE_LAYERS.items()
            },
        }
    )


# --------------------------------------------------------------------- auth --
@app.route("/api/auth_config")
def auth_config():
    """Public - the login page needs this before anyone is signed in, to
    know whether to show the SSO button at all."""
    return jsonify({"oidc_enabled": config.OIDC_ENABLED, "oidc_label": config.OIDC_BUTTON_LABEL})


# In-memory brute-force slow-down for /login - see config.LOGIN_MAX_ATTEMPTS/
# LOGIN_LOCKOUT_SECONDS. Keyed on the submitted username (lowercased, same
# normalization the login lookup itself uses) rather than IP, since the
# thing being protected is the account, and this is a single-process app
# (gunicorn.conf.py's workers=1) so a plain dict + its own lock is safe -
# no need for a JSON file/the app's main _lock for something this
# throwaway. Never persisted, and that's fine: the point is throttling an
# attacker in real time, not keeping a permanent record (the audit log
# already covers real account activity).
_login_failures = {}
_login_failures_lock = threading.Lock()


def _login_lockout_remaining(username):
    """Seconds left in an active lockout for this username, or 0 if it's
    free to try again. Also prunes attempts older than the lockout window
    so old failures don't linger in memory forever."""
    key = username.strip().lower()
    if not key:
        return 0
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=config.LOGIN_LOCKOUT_SECONDS)
    with _login_failures_lock:
        attempts = [t for t in _login_failures.get(key, []) if t > cutoff]
        if attempts:
            _login_failures[key] = attempts
        else:
            _login_failures.pop(key, None)
        if len(attempts) < config.LOGIN_MAX_ATTEMPTS:
            return 0
        locked_until = attempts[-1] + timedelta(seconds=config.LOGIN_LOCKOUT_SECONDS)
        return max(0, int((locked_until - now).total_seconds()))


def _record_login_failure(username):
    key = username.strip().lower()
    if not key:
        return
    with _login_failures_lock:
        _login_failures.setdefault(key, []).append(datetime.now(timezone.utc))


def _clear_login_failures(username):
    key = username.strip().lower()
    with _login_failures_lock:
        _login_failures.pop(key, None)


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if current_user.is_authenticated:
        return redirect("/")

    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        lockout_remaining = _login_lockout_remaining(username)
        if lockout_remaining:
            minutes, seconds = divmod(lockout_remaining, 60)
            wait_desc = f"{minutes}m {seconds}s" if minutes else f"{seconds}s"
            error = f"Too many failed login attempts. Try again in {wait_desc}."
        else:
            authenticated = False
            with _lock:
                users = load_users()
                user = next(
                    (u for u in users if u["username"].lower() == username.lower() and u.get("active", True)),
                    None,
                )
                if user and user.get("auth_source", "local") == "local":
                    # A known local account - checked only against its
                    # own stored hash, never handed off to LDAP. This
                    # keeps a local admin/service account working even if
                    # LDAP is misconfigured or unreachable, and avoids
                    # ever sending a mistyped local password to Active
                    # Directory.
                    if user.get("password_hash") and check_password_hash(user["password_hash"], password):
                        authenticated = True
                elif config.LDAP_ENABLED:
                    # No local account with this username, or an existing
                    # account that's already LDAP/OIDC-sourced - try
                    # Active Directory instead. See ldap_client.py for
                    # the two-bind flow this wraps: a service-account
                    # search (which also confirms access-group
                    # membership) finds the directory entry, then a
                    # second bind as that entry with the password just
                    # typed is what actually verifies it.
                    try:
                        ldap_result = ldap_client.authenticate(load_ldap_settings(), username, password)
                    except ldap_client.LDAPError as exc:
                        ldap_result = None
                        app.logger.warning("LDAP authentication error for %r: %s", username, exc)
                    if ldap_result:
                        authenticated = True
                        if user is None:
                            # First time this AD account has signed in -
                            # auto-provision, same as a first OIDC login.
                            # Starts as the read-only "user" role; an
                            # admin promotes them from the Users tab.
                            user = {
                                "id": f"user-{uuid.uuid4().hex[:8]}",
                                "username": ldap_result["username"] or username,
                                "email": ldap_result["email"],
                                "name": ldap_result["name"],
                                "password_hash": None,
                                "role": "user",
                                "auth_source": "ldap",
                                "active": True,
                                "created_at": datetime.now(timezone.utc).isoformat(),
                                "last_login": None,
                            }
                            users.append(user)
                        else:
                            user["auth_source"] = "ldap"
                            user["name"] = ldap_result["name"] or user.get("name")
                            if ldap_result["email"]:
                                user["email"] = ldap_result["email"]
                if authenticated:
                    user["last_login"] = datetime.now(timezone.utc).isoformat()
                    save_users(users)
                    login_user(AppUser(user))
            if authenticated:
                _clear_login_failures(username)
                return redirect(_safe_next_path(request.args.get("next")))
            _record_login_failure(username)
            error = "Invalid username or password."

    return render_template(
        "login.html",
        error=error,
        oidc_enabled=config.OIDC_ENABLED,
        oidc_label=config.OIDC_BUTTON_LABEL,
    )


@app.route("/logout")
def logout():
    logout_user()
    return redirect(url_for("login_page"))


@app.route("/login/oidc")
def login_oidc():
    if not config.OIDC_ENABLED:
        return jsonify({"error": "OIDC is not configured on the server"}), 404
    # Stashed in the session (not the redirect URI) so it round-trips
    # through Keycloak without needing to be part of the registered
    # redirect URI itself.
    session["post_login_next"] = _safe_next_path(request.args.get("next"))
    redirect_uri = url_for("login_oidc_callback", _external=True)
    return oauth.keycloak.authorize_redirect(redirect_uri)


@app.route("/login/oidc/callback")
def login_oidc_callback():
    if not config.OIDC_ENABLED:
        return jsonify({"error": "OIDC is not configured on the server"}), 404

    token = oauth.keycloak.authorize_access_token()
    claims = token.get("userinfo") or oauth.keycloak.userinfo(token=token)

    sub = claims.get("sub")
    if not sub:
        return jsonify({"error": "OIDC provider did not return a subject claim"}), 502
    email = (claims.get("email") or "").strip().lower()
    preferred_username = claims.get("preferred_username") or email or sub
    name = claims.get("name") or preferred_username

    with _lock:
        users = load_users()
        user = next((u for u in users if u.get("oidc_sub") == sub), None)

        if user is None and email:
            # Link to an existing account (e.g. one an admin pre-created
            # locally under the same email) instead of creating a
            # duplicate for the same person.
            user = next((u for u in users if (u.get("email") or "").lower() == email), None)

        if user is None:
            # No existing account at all - auto-provision one.
            user = {
                "id": f"user-{uuid.uuid4().hex[:8]}",
                "username": preferred_username,
                "email": email,
                "name": name,
                "password_hash": None,
                "role": "user",
                "auth_source": "oidc",
                "oidc_sub": sub,
                "active": True,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "last_login": None,
            }
            users.append(user)
        else:
            user["oidc_sub"] = sub
            user["name"] = name or user.get("name")
            if email:
                user["email"] = email

        if email and email in config.OIDC_ADMIN_EMAILS:
            user["role"] = "admin"

        if not user.get("active", True):
            return jsonify({"error": "This account has been disabled."}), 403

        user["last_login"] = datetime.now(timezone.utc).isoformat()
        save_users(users)

    login_user(AppUser(user))
    return redirect(session.pop("post_login_next", None) or "/")


@app.route("/api/me")
def get_me():
    """Returns the signed-in user's own info - or, for a logged-out
    "guest" (the map/help pages are public - see PUBLIC_ENDPOINTS above),
    a fixed read-only guest identity instead of erroring, so the frontend
    can treat both cases uniformly (role-based UI, filter/view defaults,
    etc.) via a single currentUserInfo.role check rather than special-
    casing "not logged in" everywhere. A guest's role is always "guest" -
    never editor/admin - and its prefs are always empty, since there's no
    account to persist anything to (see static/js/app.js's
    scheduleFilterPrefsSave, which already no-ops without a currentUserInfo
    to attribute a save to)."""
    if not current_user.is_authenticated:
        return jsonify(
            {
                "id": None,
                "username": None,
                "email": "",
                "name": "Guest",
                "role": "guest",
                "auth_source": None,
                "prefs": {},
            }
        )
    u = current_user.record
    return jsonify(
        {
            "id": u["id"],
            "username": u["username"],
            "email": u.get("email", ""),
            "name": u.get("name", ""),
            "role": u.get("role", "user"),
            "auth_source": u.get("auth_source", "local"),
            # Personal, cross-device UI state (filter checkboxes, last
            # selected floor, etc.) - see PUT /api/me/prefs below. An
            # opaque blob as far as the server's concerned; the frontend
            # decides what goes in it.
            "prefs": u.get("prefs") or {},
        }
    )


@app.route("/api/me", methods=["PUT"])
def update_me():
    payload = request.get_json(force=True)
    with _lock:
        users = load_users()
        user = next((u for u in users if u["id"] == current_user.record["id"]), None)
        if user is None:
            return jsonify({"error": "User not found"}), 404
        if "name" in payload and payload["name"]:
            user["name"] = payload["name"]
        password_changed = False
        if payload.get("password"):
            if len(payload["password"]) < 8:
                return jsonify({"error": "Password must be at least 8 characters"}), 400
            user["password_hash"] = generate_password_hash(payload["password"])
            password_changed = True
        save_users(users)
        _record_change("update", "user", user["id"], f"'{user['username']}' updated their own account" + (" (password changed)" if password_changed else ""))
    return jsonify({"id": user["id"], "username": user["username"], "name": user.get("name", "")})


@app.route("/api/me/prefs", methods=["PUT"])
def update_me_prefs():
    """Persists the logged-in user's own filter/UI preferences (node type
    and status filter checkboxes, last-selected floor, shape filter tree
    checkboxes - see static/js/app.js's applySavedFilterPrefs and
    geoman-integration.js's initialFilterPrefs) so they carry over across
    reloads *and* across devices/browsers, tied to the account rather than
    a single browser's localStorage. Deliberately schema-less here - the
    server just stores and returns back whatever JSON object the frontend
    sends, a full replace each time rather than a merge, since the
    frontend always sends its complete current state (see
    scheduleFilterPrefsSave). No audit log entry: this fires on every
    filter checkbox click (debounced, but still frequent) and isn't
    meaningful "content" the way a node/shape edit is."""
    payload = request.get_json(force=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Body must be a JSON object"}), 400
    with _lock:
        users = load_users()
        user = next((u for u in users if u["id"] == current_user.record["id"]), None)
        if user is None:
            return jsonify({"error": "User not found"}), 404
        user["prefs"] = payload
        save_users(users)
    return jsonify(user["prefs"])


USER_PUBLIC_FIELDS = ("id", "username", "email", "name", "role", "auth_source", "active", "last_login", "created_at")
USER_FIELDS_EDITABLE = ("name", "email", "role", "active")


@app.route("/api/users", methods=["GET"])
@admin_required
def list_users():
    return jsonify([{k: u.get(k) for k in USER_PUBLIC_FIELDS} for u in load_users()])


@app.route("/api/users", methods=["POST"])
@admin_required
def create_user():
    payload = request.get_json(force=True)
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not username:
        return jsonify({"error": "A username is required"}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), 400
    role = payload.get("role") if payload.get("role") in ("admin", "editor", "user") else "user"

    with _lock:
        users = load_users()
        if any(u["username"].lower() == username.lower() for u in users):
            return jsonify({"error": "That username is already taken"}), 409
        user = {
            "id": f"user-{uuid.uuid4().hex[:8]}",
            "username": username,
            "email": (payload.get("email") or "").strip(),
            "name": payload.get("name") or username,
            "password_hash": generate_password_hash(password),
            "role": role,
            "auth_source": "local",
            "oidc_sub": None,
            "active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "last_login": None,
        }
        users.append(user)
        save_users(users)
        _record_change("create", "user", user["id"], f"Created user '{user['username']}' ({role})")
    return jsonify({k: user.get(k) for k in USER_PUBLIC_FIELDS}), 201


@app.route("/api/users/<user_id>", methods=["PUT"])
@admin_required
def update_user(user_id):
    payload = request.get_json(force=True)
    with _lock:
        users = load_users()
        user = next((u for u in users if u["id"] == user_id), None)
        if user is None:
            return jsonify({"error": "User not found"}), 404

        if "role" in payload and payload["role"] not in ("admin", "editor", "user"):
            return jsonify({"error": "role must be 'admin', 'editor', or 'user'"}), 400
        if payload.get("role") in ("editor", "user") and user["role"] == "admin":
            remaining_admins = sum(1 for u in users if u["role"] == "admin" and u["id"] != user_id)
            if remaining_admins == 0:
                return jsonify({"error": "Can't demote the last remaining admin"}), 400
        if "active" in payload and not payload["active"]:
            if user_id == current_user.record["id"]:
                return jsonify({"error": "You can't deactivate your own account"}), 400
            if user["role"] == "admin":
                remaining_admins = sum(1 for u in users if u["role"] == "admin" and u["id"] != user_id and u.get("active", True))
                if remaining_admins == 0:
                    return jsonify({"error": "Can't deactivate the last remaining admin"}), 400

        user.update({k: payload[k] for k in USER_FIELDS_EDITABLE if k in payload})
        if payload.get("password"):
            if len(payload["password"]) < 8:
                return jsonify({"error": "Password must be at least 8 characters"}), 400
            user["password_hash"] = generate_password_hash(payload["password"])
        save_users(users)
        _record_change("update", "user", user_id, f"Updated user '{user.get('username', user_id)}'")
    return jsonify({k: user.get(k) for k in USER_PUBLIC_FIELDS})


@app.route("/api/users/<user_id>", methods=["DELETE"])
@admin_required
def delete_user(user_id):
    with _lock:
        users = load_users()
        user = next((u for u in users if u["id"] == user_id), None)
        if user is None:
            return jsonify({"error": "User not found"}), 404
        if user_id == current_user.record["id"]:
            return jsonify({"error": "You can't delete your own account"}), 400
        if user["role"] == "admin":
            remaining_admins = sum(1 for u in users if u["role"] == "admin" and u["id"] != user_id)
            if remaining_admins == 0:
                return jsonify({"error": "Can't delete the last remaining admin"}), 400
        users = [u for u in users if u["id"] != user_id]
        save_users(users)
        _record_change("delete", "user", user_id, f"Deleted user '{user.get('username', user_id)}'")
    return jsonify({"ok": True})


# ---------------------------------------------------------- node type API ---
@app.route("/api/node_types", methods=["GET"])
def get_node_types():
    return jsonify(load_node_types())


@app.route("/api/node_types", methods=["POST"])
@editor_required
def create_or_update_node_type():
    payload = request.get_json(force=True)
    key = (payload.get("key") or "").strip().lower().replace(" ", "_")
    if not key:
        return jsonify({"error": "A type key is required"}), 400
    if not payload.get("label"):
        return jsonify({"error": "label is required"}), 400
    shape = payload.get("shape", "circle")
    if shape not in config.NODE_SHAPES:
        return jsonify({"error": f"shape must be one of {config.NODE_SHAPES}"}), 400

    with _lock:
        types = load_node_types()
        action = "update" if key in types else "create"
        types[key] = {
            "label": payload["label"],
            "shape": shape,
            "icon": payload.get("icon", "circle-question"),
        }
        save_node_types(types)
        _record_change(action, "node_type", key, f"{'Updated' if action == 'update' else 'Created'} node type '{payload['label']}'")
    return jsonify({key: types[key]}), 201


@app.route("/api/node_types/<key>", methods=["DELETE"])
@editor_required
def delete_node_type(key):
    with _lock:
        types = load_node_types()
        if key not in types:
            return jsonify({"error": "Type not found"}), 404
        nodes = _visible(load_nodes())
        in_use = sum(1 for n in nodes if n["type"] == key)
        if in_use and request.args.get("force") != "true":
            return jsonify(
                {"error": f"{in_use} node(s) still use this type", "in_use": in_use}
            ), 409
        label = types[key].get("label", key)
        del types[key]
        save_node_types(types)
        _record_change("delete", "node_type", key, f"Deleted node type '{label}'")
    return jsonify({"ok": True})


# -------------------------------------------------------------- floor API ---
@app.route("/api/floors", methods=["GET"])
def get_floors():
    return jsonify(load_floors())


@app.route("/api/floors", methods=["POST"])
@editor_required
def create_floor():
    payload = request.get_json(force=True)
    name = (payload.get("name") or "").strip()
    if not name:
        return jsonify({"error": "A floor name is required"}), 400
    with _lock:
        floors = load_floors()
        if name not in floors:
            floors.append(name)
            save_floors(floors)
            _record_change("create", "floor", name, f"Created floor '{name}'")
    return jsonify(floors), 201


@app.route("/api/floors/<name>", methods=["PUT"])
@editor_required
def rename_floor(name):
    """Renames a floor and cascades the new name onto every node/shape/
    layer currently assigned to it, so nothing silently falls back
    to "First" (the default for an unrecognized floor value) after a
    rename. Used by the configuration page's Floors tab."""
    payload = request.get_json(force=True)
    new_name = (payload.get("name") or "").strip()
    if not new_name:
        return jsonify({"error": "A new floor name is required"}), 400
    with _lock:
        floors = load_floors()
        if name not in floors:
            return jsonify({"error": "Floor not found"}), 404
        if new_name != name and new_name in floors:
            return jsonify({"error": "A floor with that name already exists"}), 409

        floors[floors.index(name)] = new_name
        save_floors(floors)

        if new_name != name:
            nodes = load_nodes()
            shapes = load_shapes()
            layers = load_layers()
            now = _now_iso()
            who = _current_username()
            for n in nodes:
                if (n.get("floor") or "First") == name:
                    n["floor"] = new_name
                    n["updated_at"] = now
                    n["updated_by"] = who
            for s in shapes:
                if (s.get("floor") or "First") == name:
                    s["floor"] = new_name
                    s["updated_at"] = now
                    s["updated_by"] = who
            for l in layers:
                if (l.get("floor") or "First") == name:
                    l["floor"] = new_name
                    l["updated_at"] = now
                    l["updated_by"] = who
            save_nodes(nodes)
            save_shapes(shapes)
            save_layers(layers)
        _record_change("update", "floor", new_name, f"Renamed floor '{name}' to '{new_name}'")
    return jsonify(floors)


@app.route("/api/floors/<name>", methods=["DELETE"])
@editor_required
def delete_floor(name):
    with _lock:
        floors = load_floors()
        if name not in floors:
            return jsonify({"error": "Floor not found"}), 404

        nodes = load_nodes()
        shapes = load_shapes()
        layers = load_layers()
        # in_use only counts live (non-trashed) items - a floor referenced
        # only by soft-deleted records shouldn't be blocked from deletion
        vis_nodes = _visible(nodes)
        vis_shapes = _visible(shapes)
        vis_layers = _visible(layers)
        in_use = sum(1 for n in vis_nodes if (n.get("floor") or "First") == name)
        in_use += sum(1 for s in vis_shapes if (s.get("floor") or "First") == name)
        in_use += sum(1 for l in vis_layers if (l.get("floor") or "First") == name)

        reassign_to = request.args.get("reassign_to")
        if in_use:
            if not reassign_to:
                return jsonify(
                    {"error": f"{in_use} item(s) still use this floor", "in_use": in_use}
                ), 409
            if reassign_to == name or (reassign_to not in floors and reassign_to not in ["Unassigned"]):
                return jsonify({"error": "Invalid reassign_to floor"}), 400
            for n in nodes:
                if (n.get("floor") or "First") == name:
                    n["floor"] = reassign_to
            for s in shapes:
                if (s.get("floor") or "First") == name:
                    s["floor"] = reassign_to
            for l in layers:
                if (l.get("floor") or "First") == name:
                    l["floor"] = reassign_to
            save_nodes(nodes)
            save_shapes(shapes)
            save_layers(layers)

        floors.remove(name)
        save_floors(floors)
        _record_change("delete", "floor", name, f"Deleted floor '{name}'")
    return jsonify(floors)


# -------------------------------------------------------------- shape API ---
# Shapes can nest via "parent_id" (pointing at another shape's id), which
# is what backs the sidebar's "Filter shapes" tree: a shape with children
# renders as an expandable parent row, and hiding a parent hides every
# descendant while leaving each descendant's own checkbox state untouched
# (see shapeEffectivelyVisible in geoman-integration.js). This replaced an
# earlier design where shapes belonged to separate, non-shape "group"
# records (data/groups.json) - that concept is gone entirely now that any
# shape can act as a parent for any other. See _creates_cycle below for
# the cycle guard shared with saved-views nesting.
SHAPE_FIELDS = ("kind", "floor", "coords", "text", "style", "parent_id", "name")


def _creates_cycle(items, id_field, item_id, new_parent_id):
    """True if setting item_id's parent to new_parent_id would make
    item_id its own ancestor - walks the parent chain upward from
    new_parent_id looking for item_id. Shared by the saved-views and
    shape-parenting nesting features, which use the same parent_id
    convention."""
    if not new_parent_id:
        return False
    if new_parent_id == item_id:
        return True
    by_id = {i[id_field]: i for i in items}
    seen = set()
    current = new_parent_id
    while current:
        if current == item_id:
            return True
        if current in seen:
            break  # a pre-existing cycle elsewhere isn't this call's problem
        seen.add(current)
        parent = by_id.get(current)
        current = parent.get("parent_id") if parent else None
    return False


@app.route("/api/shapes", methods=["GET"])
def get_shapes():
    return jsonify(_visible(load_shapes()))


@app.route("/api/shapes", methods=["POST"])
@editor_required
def create_shape():
    payload = request.get_json(force=True)
    if "kind" not in payload or "coords" not in payload:
        return jsonify({"error": "kind and coords are required"}), 400
    parent_id = payload.get("parent_id")
    if parent_id is not None:
        parent = next((s for s in load_shapes() if s["id"] == parent_id), None)
        if parent is None or parent.get("deleted_at"):
            return jsonify({"error": "Parent shape not found"}), 400

    shape = {
        "id": payload.get("id") or f"shape-{uuid.uuid4().hex[:8]}",
        "kind": payload["kind"],  # polygon | rectangle | polyline | circle | text
        "floor": payload.get("floor") or "First",
        "coords": payload["coords"],
        "text": payload.get("text", ""),
        # A user-assigned label, independent of "text" (which is the
        # actual displayed content of a text-annotation shape) - lets any
        # shape kind be named for the "Filter shapes" tree and for picking
        # it back out later. Optional; falls back to the shape's kind
        # when blank anywhere it's displayed.
        "name": payload.get("name", ""),
        "style": payload.get(
            "style",
            {"color": "#4f8ef7", "fillColor": "#4f8ef7", "opacity": 1, "fillOpacity": 0.3, "weight": 3},
        ),
        # Another shape's id, or null for a top-level shape - see the
        # section comment above.
        "parent_id": payload.get("parent_id"),
        "created_at": _now_iso(),
        "created_by": _current_username(),
        "updated_at": _now_iso(),
        "updated_by": _current_username(),
        "deleted_at": None,
        "deleted_by": None,
    }
    with _lock:
        shapes = load_shapes()
        shapes = [s for s in shapes if s["id"] != shape["id"]]
        shapes.append(shape)
        save_shapes(shapes)
        _record_change("create", "shape", shape["id"], f"Created {shape['kind']} shape")
    return jsonify(shape), 201


@app.route("/api/shapes/<shape_id>", methods=["PUT"])
@editor_required
def update_shape(shape_id):
    payload = request.get_json(force=True)
    with _lock:
        shapes = load_shapes()
        s = next((s for s in shapes if s["id"] == shape_id and not s.get("deleted_at")), None)
        if s is None:
            return jsonify({"error": "Shape not found"}), 404
        stale = _check_stale(s, payload)
        if stale:
            return stale
        if "parent_id" in payload and payload["parent_id"] is not None:
            parent = next((p for p in shapes if p["id"] == payload["parent_id"]), None)
            if parent is None or parent.get("deleted_at"):
                return jsonify({"error": "Parent shape not found"}), 400
            if _creates_cycle(shapes, "id", shape_id, payload["parent_id"]):
                return jsonify({"error": "That would nest a shape inside itself"}), 400
        s.update({k: payload[k] for k in SHAPE_FIELDS if k in payload})
        s["updated_at"] = _now_iso()
        s["updated_by"] = _current_username()
        save_shapes(shapes)
        _record_change("update", "shape", shape_id, f"Updated {s.get('kind', 'shape')}")
        return jsonify(s)


@app.route("/api/shapes/<shape_id>", methods=["DELETE"])
@editor_required
def delete_shape(shape_id):
    """Deleting a shape that other shapes are parented to un-parents
    those children (they move up to top-level in the Filter shapes tree)
    rather than disappearing along with their former parent - true
    regardless of soft- vs hard-delete, since either way the parent is
    gone from the tree as far as its children are concerned."""
    with _lock:
        shapes = load_shapes()
        shape = next((s for s in shapes if s["id"] == shape_id and not s.get("deleted_at")), None)
        if shape is None:
            return jsonify({"error": "Shape not found"}), 404
        found, shapes = _mark_or_remove(shapes, shape_id)
        for s in shapes:
            if s.get("parent_id") == shape_id:
                s["parent_id"] = None
        save_shapes(shapes)
        _record_change("delete", "shape", shape_id, f"Deleted {shape.get('kind', 'shape')}")
    return jsonify({"ok": True})


@app.route("/api/shapes/reorder", methods=["POST"])
@editor_required
def reorder_shapes():
    """Persists a brand-new full order (and parenting, since drag-and-drop
    nesting reparents in the same gesture) for every shape at once - same
    contract as reorder_views()/reorder_layers() above, used by the
    configuration page's Shapes tab. Body: {"items": [{"id": ...,
    "parent_id": ...|null}, ...]} listing every visible (non-trashed)
    shape exactly once, in the desired display order. Soft-deleted shapes
    are excluded from the reorder and simply stay put in the underlying
    list."""
    payload = request.get_json(force=True)
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return jsonify({"error": "items must be a non-empty list"}), 400

    with _lock:
        shapes = load_shapes()
        by_id = {s["id"]: s for s in shapes}
        visible_ids = {s["id"] for s in shapes if not s.get("deleted_at")}
        ids = [item.get("id") for item in items]
        if set(ids) != visible_ids or len(ids) != len(visible_ids):
            return jsonify({"error": "items must include every visible shape id exactly once"}), 400

        for item in items:
            parent_id = item.get("parent_id")
            if parent_id is not None and (parent_id not in by_id or by_id[parent_id].get("deleted_at")):
                return jsonify({"error": f"Unknown parent_id '{parent_id}'"}), 400
            if parent_id is not None and _creates_cycle(shapes, "id", item["id"], parent_id):
                return jsonify({"error": "That ordering would nest a shape inside itself"}), 400

        reordered_visible = []
        for item in items:
            s = by_id[item["id"]]
            s["parent_id"] = item.get("parent_id")
            reordered_visible.append(s)
        new_shapes = []
        visible_iter = iter(reordered_visible)
        for s in shapes:
            new_shapes.append(s if s.get("deleted_at") else next(visible_iter))
        save_shapes(new_shapes)
        _record_change("update", "shape", None, "Reordered/reparented shapes")
    return jsonify(_visible(new_shapes))


# ---------------------------------------------------------------- node API ---
@app.route("/api/nodes", methods=["GET"])
def get_nodes():
    return jsonify(_visible(load_nodes()))


NODE_FIELDS = ("name", "type", "lat", "lng", "floor", "source", "source_url", "images", "meta")


@app.route("/api/nodes", methods=["POST"])
@editor_required
def create_node():
    payload = request.get_json(force=True)
    required = ("name", "type", "lat", "lng")
    if not all(k in payload for k in required):
        return jsonify({"error": f"Missing one of required fields: {required}"}), 400

    with _lock:
        types = load_node_types()
        if payload["type"] not in types:
            return jsonify({"error": f"Unknown type '{payload['type']}'"}), 400

        images = payload.get("images")
        if images is None:
            # back-compat for any caller still sending the old singular field
            images = [payload["image"]] if payload.get("image") else []
        now = _now_iso()
        who = _current_username()
        node = {
            "id": payload.get("id") or f"manual-{uuid.uuid4().hex[:8]}",
            "name": payload["name"],
            "type": payload["type"],
            "lat": float(payload["lat"]),
            "lng": float(payload["lng"]),
            "floor": payload.get("floor") or "First",
            "source": payload.get("source", "manual"),
            "source_url": payload.get("source_url", ""),
            "images": images,
            "meta": payload.get("meta", {}),
            "created_at": now,
            "created_by": who,
            "updated_at": now,
            "updated_by": who,
            "deleted_at": None,
            "deleted_by": None,
        }
        if node["meta"].get("camera_youtube_id"):
            node["meta"]["camera_youtube_id"] = _extract_youtube_id(node["meta"]["camera_youtube_id"])

        nodes = load_nodes()
        nodes = [n for n in nodes if n["id"] != node["id"]]
        nodes.append(node)
        save_nodes(nodes)
        _record_change("create", "node", node["id"], f"Created node '{node['name']}'")

    _sync_node_status(node)
    return jsonify(node), 201


@app.route("/api/nodes/<node_id>", methods=["PUT"])
@editor_required
def update_node(node_id):
    payload = request.get_json(force=True)
    updated_node = None
    with _lock:
        if "type" in payload:
            types = load_node_types()
            if payload["type"] not in types:
                return jsonify({"error": f"Unknown type '{payload['type']}'"}), 400

        nodes = load_nodes()
        for n in nodes:
            if n["id"] == node_id and not n.get("deleted_at"):
                stale = _check_stale(n, payload)
                if stale:
                    return stale
                # "meta" is merged rather than replaced wholesale - callers
                # (e.g. the edit-node form) only ever send the handful of
                # meta keys they actually have a field for
                # (DeviceLocation/IPAddress/notes, camera_youtube_id/
                # status_override), so a plain dict.update() here would
                # otherwise blow away whatever else was already in there -
                # "status" set by _sync_node_status, PhotoName from an
                # import, etc.
                if "meta" in payload:
                    n["meta"] = {**n.get("meta", {}), **payload["meta"]}
                    if n["meta"].get("camera_youtube_id"):
                        n["meta"]["camera_youtube_id"] = _extract_youtube_id(n["meta"]["camera_youtube_id"])
                n.update({k: payload[k] for k in NODE_FIELDS if k in payload and k != "meta"})
                n["updated_at"] = _now_iso()
                n["updated_by"] = _current_username()
                save_nodes(nodes)
                _record_change("update", "node", node_id, f"Updated node '{n.get('name', node_id)}'")
                updated_node = n
                break
    if updated_node is None:
        return jsonify({"error": "Node not found"}), 404
    _sync_node_status(updated_node)
    return jsonify(updated_node)


@app.route("/api/nodes/<node_id>", methods=["DELETE"])
@editor_required
def delete_node(node_id):
    with _lock:
        nodes = load_nodes()
        node = next((n for n in nodes if n["id"] == node_id and not n.get("deleted_at")), None)
        if node is None:
            return jsonify({"error": "Node not found"}), 404
        found, nodes = _mark_or_remove(nodes, node_id)
        save_nodes(nodes)
        _record_change("delete", "node", node_id, f"Deleted node '{node.get('name', node_id)}'")
    return jsonify({"ok": True})


# ---------------------------------------------------------- node status ---
# A node's up/down/unmonitored color comes from a manual override an
# editor set on the node's own edit form's Status field
# (meta.status_override = "up"/"down") - a node with no override set has
# no status source and stays "unmonitored" (grey). There's no automatic
# checking of any kind (an earlier YouTube-feed health check turned out
# to be unreliable and was removed) - status only ever changes when
# someone edits the node.
def _compute_node_status(node):
    meta = node.get("meta") or {}
    override = meta.get("status_override")
    if override in ("up", "down"):
        return override
    return None


def _sync_node_status(node):
    """Best-effort: recomputes and writes this one node's status right
    after it's saved (see _compute_node_status), so the map's coloring
    reflects a manual override the moment it's set rather than needing a
    reload."""
    try:
        new_status = _compute_node_status(node)
    except Exception:
        app.logger.exception("Unexpected error computing status for node %s", node.get("id"))
        return
    with _lock:
        nodes = load_nodes()
        for n in nodes:
            if n["id"] == node["id"]:
                meta = n.setdefault("meta", {})
                if meta.get("status") != new_status:
                    meta["status"] = new_status
                    save_nodes(nodes)
                break


@app.route("/api/nodes/<node_id>/stream", methods=["GET"])
def get_node_stream(node_id):
    """Returns the YouTube video id backing a camera-type node's Live View
    popup (see the node edit form's "YouTube livestream" field). Not
    gated by @editor_required - any authenticated user who can see the
    node can watch its feed, same as viewing its photos."""
    node = next((n for n in _visible(load_nodes()) if n["id"] == node_id), None)
    if node is None:
        return jsonify({"error": "Node not found"}), 404
    youtube_id = (node.get("meta") or {}).get("camera_youtube_id")
    if not youtube_id:
        return jsonify({"error": "This node has no YouTube livestream configured"}), 400
    return jsonify({"youtube_id": youtube_id})


# -------------------------------------------------------------- layer API ---
# Layers are rendered client-side with Leaflet.DistortableImage, whose native
# model is 4 independently-movable corners [topleft, topright, bottomleft,
# bottomright] - that's what we store, rather than a center/width/height/
# rotation, so a distorted (non-rectangular) quadrilateral round-trips as-is.
LAYER_FIELDS = ("name", "image_url", "corners", "opacity", "visible", "floor")


@app.route("/api/layers", methods=["GET"])
def get_layers():
    return jsonify(_visible(load_layers()))


@app.route("/api/layers", methods=["POST"])
@editor_required
def create_layer():
    payload = request.get_json(force=True)
    required = ("name", "image_url", "corners")
    if not all(k in payload for k in required):
        return jsonify({"error": f"Missing one of required fields: {required}"}), 400
    if len(payload["corners"]) != 4:
        return jsonify({"error": "corners must be an array of exactly 4 [lat, lng] pairs"}), 400

    now = _now_iso()
    who = _current_username()
    layer = {
        "id": payload.get("id") or f"layer-{uuid.uuid4().hex[:8]}",
        "name": payload["name"],
        "image_url": payload["image_url"],
        "corners": payload["corners"],  # [topleft, topright, bottomleft, bottomright]
        "opacity": float(payload.get("opacity", 0.7)),
        "visible": payload.get("visible", True),
        "floor": payload.get("floor") or "First",
        "created_at": now,
        "created_by": who,
        "updated_at": now,
        "updated_by": who,
        "deleted_at": None,
        "deleted_by": None,
    }
    with _lock:
        layers = load_layers()
        layers = [l for l in layers if l["id"] != layer["id"]]
        layers.append(layer)
        save_layers(layers)
        _record_change("create", "layer", layer["id"], f"Created layer '{layer['name']}'")
    return jsonify(layer), 201


@app.route("/api/layers/<layer_id>", methods=["PUT"])
@editor_required
def update_layer(layer_id):
    payload = request.get_json(force=True)
    with _lock:
        layers = load_layers()
        for l in layers:
            if l["id"] == layer_id and not l.get("deleted_at"):
                stale = _check_stale(l, payload)
                if stale:
                    return stale
                l.update({k: payload[k] for k in LAYER_FIELDS if k in payload})
                l["updated_at"] = _now_iso()
                l["updated_by"] = _current_username()
                save_layers(layers)
                _record_change("update", "layer", layer_id, f"Updated layer '{l.get('name', layer_id)}'")
                return jsonify(l)
    return jsonify({"error": "Layer not found"}), 404


@app.route("/api/layers/<layer_id>", methods=["DELETE"])
@editor_required
def delete_layer(layer_id):
    with _lock:
        layers = load_layers()
        layer = next((l for l in layers if l["id"] == layer_id and not l.get("deleted_at")), None)
        if layer is None:
            return jsonify({"error": "Layer not found"}), 404
        found, layers = _mark_or_remove(layers, layer_id)
        save_layers(layers)
        _record_change("delete", "layer", layer_id, f"Deleted layer '{layer.get('name', layer_id)}'")
    return jsonify({"ok": True})


@app.route("/api/layers/reorder", methods=["POST"])
@editor_required
def reorder_layers():
    """Persists a new display order for every image layer at once - used by
    the Layers tab's drag-and-drop list on the configuration page. Body:
    {"order": ["layer-id-1", "layer-id-2", ...]} listing every visible
    (non-trashed) layer id exactly once. Any soft-deleted layers are kept
    out of the reorder entirely and simply stay wherever they already were
    in the underlying list - the trash UI doesn't expose ordering, and the
    caller (the config page) never even sees trashed layers to include
    them in `order`."""
    payload = request.get_json(force=True)
    order = payload.get("order")
    if not isinstance(order, list) or not order:
        return jsonify({"error": "order must be a non-empty list of layer ids"}), 400
    with _lock:
        layers = load_layers()
        visible_ids = {l["id"] for l in layers if not l.get("deleted_at")}
        if set(order) != visible_ids or len(order) != len(visible_ids):
            return jsonify({"error": "order must include every visible layer id exactly once"}), 400
        by_id = {l["id"]: l for l in layers}
        reordered_visible = [by_id[i] for i in order]
        new_layers = []
        visible_iter = iter(reordered_visible)
        for l in layers:
            new_layers.append(l if l.get("deleted_at") else next(visible_iter))
        save_layers(new_layers)
        _record_change("update", "layer", None, "Reordered image layers")
    return jsonify(_visible(new_layers))


# --------------------------------------------------------------- views API ---
# Views can nest inside one another (see _creates_cycle above) - display
# order AND parent/child structure both live entirely in the order/contents
# of this list, which is why reorder_views() below replaces the whole list
# in one shot rather than shuffling individual entries.
VIEW_FIELDS = ("name", "lat", "lng", "zoom", "parent_id", "bearing")


@app.route("/api/views", methods=["GET"])
def get_views():
    return jsonify(_visible(load_views()))


@app.route("/api/views", methods=["POST"])
@editor_required
def create_view():
    payload = request.get_json(force=True)
    required = ("name", "lat", "lng", "zoom")
    if not all(k in payload for k in required):
        return jsonify({"error": f"Missing one of required fields: {required}"}), 400

    parent_id = payload.get("parent_id")
    if parent_id is not None:
        parent = next((v for v in load_views() if v["id"] == parent_id), None)
        if parent is None or parent.get("deleted_at"):
            return jsonify({"error": "Parent view not found"}), 400

    now = _now_iso()
    who = _current_username()
    view = {
        "id": payload.get("id") or f"view-{uuid.uuid4().hex[:8]}",
        "name": payload["name"],
        "lat": float(payload["lat"]),
        "lng": float(payload["lng"]),
        "zoom": float(payload["zoom"]),
        # Map rotation (leaflet-rotate) at save time, in degrees - optional
        # and defaults to 0 (north-up) for views saved before this field
        # existed, or from a client where the plugin didn't load.
        "bearing": float(payload.get("bearing", 0) or 0),
        "parent_id": payload.get("parent_id"),
        "created_at": now,
        "created_by": who,
        "updated_at": now,
        "updated_by": who,
        "deleted_at": None,
        "deleted_by": None,
    }
    with _lock:
        views = load_views()
        views = [v for v in views if v["id"] != view["id"]]
        views.append(view)
        save_views(views)
        _record_change("create", "view", view["id"], f"Created view '{view['name']}'")
    return jsonify(view), 201


@app.route("/api/views/<view_id>", methods=["PUT"])
@editor_required
def update_view(view_id):
    """Renames a view, edits its stored lat/lng/zoom, and/or reparents it
    (moves it in/out of a nested view). Reordering siblings/moving whole
    subtrees around in the list is handled by reorder_views() below instead,
    since that needs to touch every view's position at once."""
    payload = request.get_json(force=True)
    with _lock:
        views = load_views()
        view = next((v for v in views if v["id"] == view_id and not v.get("deleted_at")), None)
        if view is None:
            return jsonify({"error": "View not found"}), 404

        stale = _check_stale(view, payload)
        if stale:
            return stale

        if "parent_id" in payload and payload["parent_id"] is not None:
            parent = next((v for v in views if v["id"] == payload["parent_id"]), None)
            if parent is None or parent.get("deleted_at"):
                return jsonify({"error": "Parent view not found"}), 400
            if _creates_cycle(views, "id", view_id, payload["parent_id"]):
                return jsonify({"error": "That would nest a view inside itself"}), 400

        for k in VIEW_FIELDS:
            if k in payload:
                view[k] = payload[k]
        view["updated_at"] = _now_iso()
        view["updated_by"] = _current_username()
        save_views(views)
        _record_change("update", "view", view_id, f"Updated view '{view.get('name', view_id)}'")
    return jsonify(view)


@app.route("/api/views/<view_id>", methods=["DELETE"])
@editor_required
def delete_view(view_id):
    with _lock:
        views = load_views()
        view = next((v for v in views if v["id"] == view_id and not v.get("deleted_at")), None)
        if view is None:
            return jsonify({"error": "View not found"}), 404
        found, views = _mark_or_remove(views, view_id)
        # Orphaned children of a deleted parent become top-level views
        # rather than silently vanishing from the list.
        for v in views:
            if v.get("parent_id") == view_id:
                v["parent_id"] = None
        save_views(views)
        _record_change("delete", "view", view_id, f"Deleted view '{view.get('name', view_id)}'")
    return jsonify(_visible(views))


@app.route("/api/views/reorder", methods=["POST"])
@editor_required
def reorder_views():
    """Persists a brand-new full order (and parenting, since drag-and-drop
    nesting reparents in the same gesture) for every saved view at once.
    Body: {"items": [{"id": ..., "parent_id": ...|null}, ...]} listing
    every visible (non-trashed) view exactly once, in the desired display
    order. Soft-deleted views are excluded from the reorder and simply stay
    put in the underlying list, same as reorder_layers() above."""
    payload = request.get_json(force=True)
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return jsonify({"error": "items must be a non-empty list"}), 400

    with _lock:
        views = load_views()
        by_id = {v["id"]: v for v in views}
        visible_ids = {v["id"] for v in views if not v.get("deleted_at")}
        ids = [item.get("id") for item in items]
        if set(ids) != visible_ids or len(ids) != len(visible_ids):
            return jsonify({"error": "items must include every visible view id exactly once"}), 400

        for item in items:
            parent_id = item.get("parent_id")
            if parent_id is not None and (parent_id not in by_id or by_id[parent_id].get("deleted_at")):
                return jsonify({"error": f"Unknown parent_id '{parent_id}'"}), 400
            if parent_id is not None and _creates_cycle(views, "id", item["id"], parent_id):
                return jsonify({"error": "That ordering would nest a view inside itself"}), 400

        reordered_visible = []
        for item in items:
            v = by_id[item["id"]]
            v["parent_id"] = item.get("parent_id")
            reordered_visible.append(v)
        new_views = []
        visible_iter = iter(reordered_visible)
        for v in views:
            new_views.append(v if v.get("deleted_at") else next(visible_iter))
        save_views(new_views)
        _record_change("update", "view", None, "Reordered/reparented saved views")
    return jsonify(_visible(new_views))


# ---------------------------------------------------------- data safety API ---
# Ties together the five data-safety features (atomic writes, soft-delete/
# trash, audit log, snapshots, stale-write protection) with a small set of
# routes: read/change the settings themselves, browse and restore/purge the
# trash, read the audit log, and list/create/restore git snapshots. All of
# this is read+write to files that back every other route above, so every
# handler below still goes through the same `_lock`.
ENTITY_STORES = {
    "node": (load_nodes, save_nodes),
    "shape": (load_shapes, save_shapes),
    "layer": (load_layers, save_layers),
    "view": (load_views, save_views),
}


def _trash_label(item):
    return item.get("name") or item.get("kind") or item.get("id")


@app.route("/api/settings/data_safety", methods=["GET"])
@admin_required
def get_data_safety_settings():
    return jsonify(load_settings())


@app.route("/api/settings/data_safety", methods=["PUT"])
@admin_required
def update_data_safety_settings():
    payload = request.get_json(force=True)
    bool_keys = (
        "soft_delete_enabled", "audit_log_enabled",
        "stale_write_protection_enabled", "data_snapshots_enabled",
    )
    int_keys = ("audit_log_max_entries",)
    with _lock:
        settings = load_settings()
        for k in bool_keys:
            if k in payload:
                settings[k] = bool(payload[k])
        for k in int_keys:
            if k in payload:
                try:
                    settings[k] = max(0, int(payload[k]))
                except (TypeError, ValueError):
                    return jsonify({"error": f"{k} must be a whole number"}), 400
        save_settings(settings)
    return jsonify(settings)


@app.route("/api/trash", methods=["GET"])
@editor_required
def list_trash():
    """Every soft-deleted node/shape/layer/view across all entity
    types, newest-deleted first, each tagged with its entity_type so the
    config page's Trash tab can render one combined list."""
    items = []
    for entity_type, (loader, _saver) in ENTITY_STORES.items():
        for item in _trashed(loader()):
            tagged = dict(item)
            tagged["entity_type"] = entity_type
            items.append(tagged)
    items.sort(key=lambda i: i.get("deleted_at") or "", reverse=True)
    return jsonify(items)


@app.route("/api/trash/<entity_type>/<item_id>/restore", methods=["POST"])
@editor_required
def restore_trash_item(entity_type, item_id):
    """Undoes a soft-delete. Note this does not undo any cascade that ran
    at delete time (e.g. a restored shape's former children stay
    un-parented, a restored view's former children stay top-level) - only
    the item's own deleted state is reversed."""
    store = ENTITY_STORES.get(entity_type)
    if store is None:
        return jsonify({"error": f"Unknown entity_type '{entity_type}'"}), 404
    loader, saver = store
    with _lock:
        items = loader()
        item = next((i for i in items if i["id"] == item_id and i.get("deleted_at")), None)
        if item is None:
            return jsonify({"error": "Item not found in trash"}), 404
        item["deleted_at"] = None
        item["deleted_by"] = None
        item["updated_at"] = _now_iso()
        item["updated_by"] = _current_username()
        saver(items)
        _record_change("restore", entity_type, item_id, f"Restored {entity_type} '{_trash_label(item)}' from trash")
    return jsonify(item)


@app.route("/api/trash/<entity_type>/<item_id>", methods=["DELETE"])
@editor_required
def purge_trash_item(entity_type, item_id):
    """Permanently removes a single trashed item - this always actually
    deletes the record, regardless of the soft_delete_enabled setting,
    since the whole point of the trash view is giving someone a way to
    finish what a soft-delete only postponed."""
    store = ENTITY_STORES.get(entity_type)
    if store is None:
        return jsonify({"error": f"Unknown entity_type '{entity_type}'"}), 404
    loader, saver = store
    with _lock:
        items = loader()
        item = next((i for i in items if i["id"] == item_id and i.get("deleted_at")), None)
        if item is None:
            return jsonify({"error": "Item not found in trash"}), 404
        new_items = [i for i in items if i["id"] != item_id]
        saver(new_items)
        _record_change("purge", entity_type, item_id, f"Permanently deleted {entity_type} '{_trash_label(item)}' from trash")
    return jsonify({"ok": True})


@app.route("/api/trash", methods=["DELETE"])
@editor_required
def empty_trash():
    """Empties the trash across every entity type at once - the config
    page's "Empty Trash" button."""
    with _lock:
        purged = 0
        for entity_type, (loader, saver) in ENTITY_STORES.items():
            items = loader()
            kept = [i for i in items if not i.get("deleted_at")]
            if len(kept) != len(items):
                purged += len(items) - len(kept)
                saver(kept)
        if purged:
            _record_change("purge", "trash", None, f"Emptied trash ({purged} item(s) permanently deleted)")
    return jsonify({"purged": purged})


@app.route("/api/audit_log", methods=["GET"])
@editor_required
def get_audit_log():
    """Newest-first, optionally capped via ?limit= (default 200, matching
    the config page's default page size - the full log up to
    audit_log_max_entries is still on disk regardless)."""
    try:
        limit = int(request.args.get("limit", 200))
    except (TypeError, ValueError):
        limit = 200
    entries = list(reversed(load_audit_log()))
    if limit > 0:
        entries = entries[:limit]
    return jsonify(entries)


@app.route("/api/snapshots", methods=["GET"])
@admin_required
def get_snapshots():
    try:
        limit = int(request.args.get("limit", 100))
    except (TypeError, ValueError):
        limit = 100
    return jsonify(list_snapshots(limit=limit))


@app.route("/api/snapshots", methods=["POST"])
@admin_required
def create_snapshot():
    """Manual snapshot on demand, in addition to the automatic one taken
    after every save (when data_snapshots_enabled is on) - useful right
    before a risky bulk change."""
    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip() or "Manual snapshot"
    with _lock:
        _snapshot_commit(f"{message} ({_current_username()})")
    return jsonify({"ok": True, "snapshots": list_snapshots(limit=1)}), 201


@app.route("/api/snapshots/<commit_hash>/restore", methods=["POST"])
@admin_required
def restore_snapshot_route(commit_hash):
    """Rolls every data/*.json file back to exactly how it looked at
    commit_hash. The restore itself is then committed as a new snapshot
    (see restore_snapshot()'s docstring) so the log stays append-only and
    this action is itself undoable by restoring the snapshot from just
    before it."""
    with _lock:
        try:
            restore_snapshot(commit_hash)
        except Exception as exc:  # noqa: BLE001 - surface git failures as a clean error
            return jsonify({"error": f"Restore failed: {exc}"}), 500
        _snapshot_commit(f"Restored data to snapshot {commit_hash[:8]} ({_current_username()})")
        settings = load_settings()
        if settings.get("audit_log_enabled", True):
            _append_audit_entry("restore", "snapshot", commit_hash, f"Restored all data to snapshot {commit_hash[:8]}", settings)
    return jsonify({"ok": True})


@app.route("/api/backup/export", methods=["GET"])
@admin_required
def export_backup():
    """Zips every file directly under data/ into a single downloadable
    archive - a full-volume disaster-recovery backup, complementary to
    the git snapshot history above (which protects against a bad edit,
    not against losing the whole data/ directory - e.g. a dead disk, a
    deleted volume, or moving to a new host without carrying the volume
    over). Skips tile_cache/, vendor_cache/, and data/.git themselves
    (all directories, not files) - the first two are large and entirely
    regenerable, and the snapshot history has its own restore path via
    the Snapshots tab above.

    The archive contains real secrets - camera passwords, local password
    hashes, and the session-signing key - so treat the downloaded file
    with the same care as the data directory itself. Read-only: doesn't
    change any data or take a snapshot, so it's safe to run anytime
    without disturbing the snapshot history's
    own timeline."""
    buf = io.BytesIO()
    with _lock:  # consistent point-in-time copy, not a file changing mid-zip
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in sorted(os.listdir(config.DATA_DIR)):
                full_path = os.path.join(config.DATA_DIR, name)
                if os.path.isfile(full_path):
                    zf.write(full_path, arcname=name)
    buf.seek(0)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"network-map-backup-{stamp}.zip",
    )


# ------------------------------------------------------------- image upload --
@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": f"File too large - the limit is {config.MAX_UPLOAD_SIZE_MB:g} MB."}), 413


@app.route("/api/upload", methods=["POST"])
@editor_required
def upload_image():
    if "file" not in request.files:
        return jsonify({"error": "No file part"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No selected file"}), 400
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED_IMAGE_EXT:
        return jsonify({"error": f"Unsupported file extension: {ext}"}), 400

    filename = secure_filename(f"{uuid.uuid4().hex[:10]}_{file.filename}")

    if ext == "pdf":
        # Leaflet (and Leaflet.DistortableImage in particular) needs an
        # actual raster image, not a PDF - rasterize the first page to a
        # PNG at a reasonable resolution and store/serve that instead.
        pdf_path = os.path.join(UPLOAD_DIR, filename)
        file.save(pdf_path)
        try:
            doc = fitz.open(pdf_path)
            if doc.page_count < 1:
                doc.close()
                os.remove(pdf_path)
                return jsonify({"error": "That PDF has no pages."}), 400
            page = doc[0]
            zoom = 200 / 72  # ~200 DPI (PDF's native unit is 72 DPI)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            png_filename = os.path.splitext(filename)[0] + ".png"
            png_path = os.path.join(UPLOAD_DIR, png_filename)
            pix.save(png_path)
            doc.close()
        except Exception as exc:  # noqa: BLE001 - surface any conversion failure cleanly
            if os.path.exists(pdf_path):
                os.remove(pdf_path)
            return jsonify({"error": f"Could not read that PDF: {exc}"}), 400
        finally:
            if os.path.exists(pdf_path):
                os.remove(pdf_path)
        return jsonify({"url": f"/static/uploads/{png_filename}"}), 201

    file.save(os.path.join(UPLOAD_DIR, filename))
    return jsonify({"url": f"/static/uploads/{filename}"}), 201


# --------------------------------------------------------- offline tile cache --
def _tile_cache_path(layer, z, x, y):
    ext = config.TILE_LAYERS[layer]["ext"]
    return os.path.join(config.TILE_CACHE_DIR, layer, str(z), str(x), f"{y}.{ext}")


def _write_cache_file_atomically(cache_path, data):
    """Shared by the tile cache, the vendor CSS cache below, and the LDAP
    CA bundle upload route. Write-then-rename so a concurrent request for
    the exact same file (fairly likely for tiles - a browser fires off
    dozens of tile requests at once) can never observe a half-written
    file; os.replace is atomic on both POSIX and Windows."""
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    tmp_path = f"{cache_path}.tmp-{uuid.uuid4().hex[:8]}"
    with open(tmp_path, "wb") as f:
        f.write(data)
    os.replace(tmp_path, cache_path)


@app.route("/tile-cache/<layer>/<int:z>/<int:x>/<int:y>.png", methods=["GET", "POST"])
def get_tile(layer, z, x, y):
    """GET: proxies + caches basemap tiles on disk, shared across every
    user of this server - see the long comment on config.TILE_CACHE_DIR
    for why. The URL always ends in .png regardless of the upstream
    provider's actual format (JPEG for satellite imagery); that's just
    this server's own tile-URL scheme - the real Content-Type header on
    the response is what the browser actually goes by, not the URL's
    extension, so this is safe to keep uniform across providers.

    POST: lets a browser that fetched this exact tile itself - because
    the request to GET this same URL failed, and that browser's own
    network happens to reach the real upstream provider even though this
    server's might not - hand the bytes back so this cache still ends up
    populated for every other user. See app.js's tileerror handling.

    Neither verb is gated by @editor_required/@admin_required - any
    authenticated user (any role) can view the map, so any of them can
    trigger/contribute to/benefit from tile caching, same as the map
    itself.
    """
    layer_cfg = config.TILE_LAYERS.get(layer)
    if layer_cfg is None or not (0 <= z <= TILE_COORD_MAX_Z):
        return jsonify({"error": "Unknown tile layer or zoom level"}), 404

    cache_path = _tile_cache_path(layer, z, x, y)

    if request.method == "POST":
        data = request.get_data()
        if not data:
            return jsonify({"error": "No tile data in request body"}), 400
        # First writer wins - if another request already cached this exact
        # tile in the meantime, there's no need to overwrite it.
        if not os.path.exists(cache_path):
            _write_cache_file_atomically(cache_path, data)
        return jsonify({"ok": True}), 201

    if os.path.exists(cache_path):
        return send_file(cache_path, mimetype=layer_cfg["content_type"], max_age=31536000)

    if config.TILE_SERVER_FETCH_UPSTREAM:
        subdomains = layer_cfg["subdomains"]
        subdomain = random.choice(subdomains) if subdomains else ""
        url = layer_cfg["url"].format(s=subdomain, z=z, x=x, y=y)
        try:
            resp = requests.get(
                url,
                timeout=config.TILE_FETCH_TIMEOUT,
                headers={"User-Agent": "network-map/1.0 (+tile cache)"},
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            app.logger.info("Tile fetch failed for %s/%s/%s/%s: %s", layer, z, x, y, exc)
        else:
            _write_cache_file_atomically(cache_path, resp.content)
            return send_file(cache_path, mimetype=layer_cfg["content_type"], max_age=31536000)

    # Either this server has no internet right now (or isn't configured to
    # try - see TILE_SERVER_FETCH_UPSTREAM), or the upstream provider is
    # down, and this particular tile was never cached before - nothing to
    # serve. The browser's own tileerror fallback (app.js) takes it from
    # here if IT has internet access; otherwise Leaflet just leaves this
    # one tile blank rather than erroring the whole map out.
    return jsonify({"error": "Tile not cached and upstream unreachable"}), 404


def _vendor_cache_path(name):
    return os.path.join(config.VENDOR_CACHE_DIR, name)


def _vendor_cache_stale(cache_path):
    if not os.path.exists(cache_path):
        return True
    age_hours = (time.time() - os.path.getmtime(cache_path)) / 3600
    return age_hours >= config.VENDOR_REFRESH_INTERVAL_HOURS


def _rewrite_vendor_asset(name, data):
    """Applies config.VENDOR_ASSET_REWRITES to a vendor asset's raw bytes
    before it's ever written to the cache on disk - currently only
    leaflet-search.min.css, which references its loading-spinner/search
    icon images by a relative url() that's only correct on the real CDN,
    not once served from our own /vendor-cache/ path. No-op for every
    other asset. See the comment on VENDOR_ASSET_REWRITES in config.py."""
    rewrites = config.VENDOR_ASSET_REWRITES.get(name)
    if not rewrites:
        return data
    text = data.decode("utf-8")
    for find, replace in rewrites:
        text = text.replace(find, replace)
    return text.encode("utf-8")


@app.route("/vendor-cache/<name>", methods=["GET", "POST"])
def vendor_cache_asset(name):
    """Same shared-cache + browser-fallback pattern as the tile cache
    above, for the handful of third-party CSS files still loaded from a
    public CDN (Leaflet-Geoman, Leaflet.DistortableImage, leaflet-search,
    leaflet.zoomhome - see config.VENDOR_ASSETS). Every <link> tag for
    these points here instead of straight at the CDN.

    GET: serves the cached copy under data/vendor_cache/ if present.
    Since these five files change rarely (each CDN URL is pinned to an
    exact version), there's no need to check for updates on every single
    request - only once VENDOR_REFRESH_INTERVAL_HOURS has passed since the
    last successful fetch (or if nothing is cached yet at all) does the
    server bother trying to reach the CDN again, so most requests are an
    instant local read with no network involved.

    POST: lets a browser that fetched this exact file itself - because
    our own copy was missing/stale and either this server has no internet
    right now or isn't configured to try (VENDOR_SERVER_FETCH_UPSTREAM) -
    hand the bytes back so the shared cache picks it up too. Always
    overwrites (unlike the tile cache's POST) since the whole point here
    is staying up to date, not just filling a gap.
    """
    asset_cfg = config.VENDOR_ASSETS.get(name)
    if asset_cfg is None:
        return jsonify({"error": "Unknown vendor asset"}), 404

    cache_path = _vendor_cache_path(name)

    if request.method == "POST":
        data = request.get_data()
        if not data:
            return jsonify({"error": "No file data in request body"}), 400
        _write_cache_file_atomically(cache_path, _rewrite_vendor_asset(name, data))
        return jsonify({"ok": True}), 201

    have_cache = os.path.exists(cache_path)
    if config.VENDOR_SERVER_FETCH_UPSTREAM and (not have_cache or _vendor_cache_stale(cache_path)):
        try:
            resp = requests.get(
                asset_cfg["url"],
                timeout=config.VENDOR_FETCH_TIMEOUT,
                headers={"User-Agent": "network-map/1.0 (+vendor cache)"},
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            app.logger.info("Vendor asset refresh failed for %s: %s", name, exc)
        else:
            _write_cache_file_atomically(cache_path, _rewrite_vendor_asset(name, resp.content))
            have_cache = True

    if have_cache:
        return send_file(cache_path, mimetype=asset_cfg["content_type"], max_age=3600)

    # No cached copy at all yet, and this server either can't reach the
    # CDN right now or isn't configured to try. The browser's own
    # fallback (static/js/vendor-css-fallback.js) takes it from here if
    # THIS user's device has internet access; otherwise the page just
    # renders without this particular stylesheet's rules.
    return jsonify({"error": "Asset not cached and upstream unreachable"}), 404


if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
