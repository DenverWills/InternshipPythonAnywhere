"""
Configuration for the Network Map application.

All values can be overridden with environment variables so credentials
never need to be hard-coded into the source.
"""
import os

# --- App / storage settings --------------------------------------------------------
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
NODES_FILE = os.path.join(DATA_DIR, "nodes.json")
LAYERS_FILE = os.path.join(DATA_DIR, "layers.json")
NODE_TYPES_FILE = os.path.join(DATA_DIR, "node_types.json")
SHAPES_FILE = os.path.join(DATA_DIR, "shapes.json")
FLOORS_FILE = os.path.join(DATA_DIR, "floors.json")
VIEWS_FILE = os.path.join(DATA_DIR, "views.json")
PHOTOS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "photos")

# --- Node status (up/down coloring) ------------------------------------------------
# A node's status comes from a manual override an editor set on the
# node's edit form (meta.status_override = "up"/"down") - see app.py's
# _compute_node_status. A node with no override set has no status source
# and stays "unmonitored" (grey). There's no automatic checking of any
# kind - status only ever changes when someone edits the node.


# --- Offline tile caching -----------------------------------------------------------
# Every basemap tile request from the browser is routed through our own
# /tile-cache/<layer>/<z>/<x>/<y>.png proxy (see app.py) instead of hitting
# the upstream provider directly. The first time any user - specifically,
# at any moment this server itself has internet access - requests a given
# tile, it's fetched from upstream and saved to disk here; every request
# after that is served straight from this cache, including from users who
# have no internet access at all, as long as they can still reach this
# server over the local network. That's what makes tiles usable offline
# for everyone, not just whoever's own browser happened to load a given
# area before: the cache is shared server-side, not per-browser.
#
# Lives under DATA_DIR (rather than its own top-level folder) purely so it
# sits right alongside everything else in data/ - nothing extra to back
# up or manage separately.
TILE_CACHE_DIR = os.path.join(DATA_DIR, "tile_cache")

# Allowlist of proxyable tile providers - deliberately not user-configurable
# through the UI, since the URL template is trusted server-side input (an
# open proxy here would let anyone tunnel arbitrary requests through this
# server). Matches the two basemaps already offered in the map's layer
# switcher (see app.js).
TILE_LAYERS = {
    "streets": {
        "url": "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "subdomains": ("a", "b", "c"),
        "content_type": "image/png",
        "ext": "png",
    },
    "satellite": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "subdomains": (),
        "content_type": "image/jpeg",
        "ext": "jpg",
    },
}

# How long the server waits on the upstream tile provider before giving up
# and (if nothing is cached yet for that tile) returning a 404 instead of
# hanging the request - matters most when the server itself has no
# internet access right now and would otherwise stall on every uncached
# tile.
TILE_FETCH_TIMEOUT = float(os.environ.get("TILE_FETCH_TIMEOUT", "4"))

# Some deployments run this server on a network with no general internet
# route at all (only reachable itself over the LAN, e.g. an isolated
# management network) - trying and failing to fetch every single uncached
# tile server-side would just add TILE_FETCH_TIMEOUT seconds of delay per
# tile for no benefit. Set to false (env var) on those deployments so the
# server skips straight to a 404 on a cache miss instead of attempting the
# upstream request - the browser-side fallback (see app.js's tileerror
# handling) still fetches the tile directly and reports it back to be
# cached, for any user whose own device does have internet access.
TILE_SERVER_FETCH_UPSTREAM = os.environ.get("TILE_SERVER_FETCH_UPSTREAM", "true").lower() != "false"

# --- Vendor asset caching -----------------------------------------------------------
# A handful of third-party CSS *and* JS files (Leaflet-Geoman,
# Leaflet.DistortableImage, leaflet-search, leaflet.zoomhome, Turf.js) are
# still loaded from a public CDN rather than vendored outright like
# Leaflet/Font Awesome/leaflet.offline are - see "Offline / air-gapped
# use" in the README. Same shared-cache + browser-fallback pattern as
# basemap tiles (config.TILE_* / app.py's /tile-cache/ route): every
# <link>/<script> tag points at our own /vendor-cache/<name> proxy
# instead of the CDN directly, so whichever user's browser (or this
# server itself) manages to reach the CDN keeps the shared local copy
# fresh for everyone else, including users with no internet access at all
# as long as they can reach this server.
VENDOR_CACHE_DIR = os.path.join(DATA_DIR, "vendor_cache")

VENDOR_ASSETS = {
    "leaflet-geoman.css": {
        "url": "https://cdn.jsdelivr.net/npm/@geoman-io/leaflet-geoman-free@2.20.0/dist/leaflet-geoman.css",
        "content_type": "text/css",
    },
    "vendor.css": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-distortableimage@0.21.9/dist/vendor.css",
        "content_type": "text/css",
    },
    "leaflet.distortableimage.css": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-distortableimage@0.21.9/dist/leaflet.distortableimage.css",
        "content_type": "text/css",
    },
    "leaflet-search.min.css": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-search@4.0.0/dist/leaflet-search.min.css",
        "content_type": "text/css",
    },
    "leaflet.zoomhome.css": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet.zoomhome@1.0.0/src/css/leaflet.zoomhome.css",
        "content_type": "text/css",
    },
    "leaflet-geoman.min.js": {
        "url": "https://cdn.jsdelivr.net/npm/@geoman-io/leaflet-geoman-free@2.20.0/dist/leaflet-geoman.min.js",
        "content_type": "text/javascript",
    },
    "turf.min.js": {
        "url": "https://cdnjs.cloudflare.com/ajax/libs/Turf.js/6.5.0/turf.min.js",
        "content_type": "text/javascript",
    },
    "vendor.js": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-distortableimage@0.21.9/dist/vendor.js",
        "content_type": "text/javascript",
    },
    "leaflet.distortableimage.js": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-distortableimage@0.21.9/dist/leaflet.distortableimage.js",
        "content_type": "text/javascript",
    },
    "leaflet-search.min.js": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-search@4.0.0/dist/leaflet-search.min.js",
        "content_type": "text/javascript",
    },
    "leaflet.zoomhome.js": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet.zoomhome@1.0.0/dist/leaflet.zoomhome.js",
        "content_type": "text/javascript",
    },
    # leaflet-search.min.css references these two by relative url() (see
    # VENDOR_ASSET_REWRITES below) rather than embedding them as data: URIs
    # like every other cached CSS file's icons - so they need to be cached
    # as their own standalone assets, fetched via the same generic
    # /vendor-cache/<name> mechanism as everything else here.
    "leaflet-search-loader.gif": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-search@4.0.0/images/loader.gif",
        "content_type": "image/gif",
    },
    "leaflet-search-icon.png": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-search@4.0.0/images/search-icon.png",
        "content_type": "image/png",
    },
    # Map rotation (bearing) - Raruto's actively-maintained fork
    # (github.com/Raruto/leaflet-rotate), NOT the similarly-named
    # "leaflet-rotate-map" package (a stale, unmaintained full fork of
    # Leaflet core that would have replaced leaflet.js itself). This one
    # is a true additive plugin on top of stock Leaflet 1.9.x - loads
    # after leaflet.js (see index.html) and patches it via L.Class.include
    # rather than requiring a different core build. No separate CSS file -
    # its rotate control is styled inline via existing leaflet-bar classes.
    "leaflet-rotate.js": {
        "url": "https://cdn.jsdelivr.net/npm/leaflet-rotate@0.2.8/dist/leaflet-rotate.js",
        "content_type": "text/javascript",
    },
}

# leaflet-search.min.css is the one cached CSS file that references actual
# separate image files by a *relative* url() (`../images/loader.gif`,
# `../images/search-icon.png`) instead of inlining them as data: URIs the
# way every other cached stylesheet's icons are - confirmed by fetching the
# real file: every other entry in VENDOR_ASSETS above needs no such
# rewriting. That relative path is correct only when the CSS is served from
# its real location on the CDN (.../leaflet-search@4.0.0/dist/...); once
# served from our own /vendor-cache/leaflet-search.min.css (or, in the
# browser-side fallback, from a blob: URL), the same relative path resolves
# to nowhere and the loading spinner / search icon silently fail to load.
#
# So whenever leaflet-search.min.css's bytes are (re)written to the cache -
# whether fetched by this server or handed back by a browser - these byte
# replacements are applied first, pointing the CSS at the two image assets'
# own /vendor-cache/ entries above instead. See app.py's
# _rewrite_vendor_asset() and static/js/vendor-css-fallback.js (which
# applies the same replacements client-side before using the CSS directly).
VENDOR_ASSET_REWRITES = {
    "leaflet-search.min.css": [
        ("../images/loader.gif", "/vendor-cache/leaflet-search-loader.gif"),
        ("../images/search-icon.png", "/vendor-cache/leaflet-search-icon.png"),
    ],
}

# Same idea as TILE_FETCH_TIMEOUT/TILE_SERVER_FETCH_UPSTREAM, kept as
# separate knobs since a deployment might reasonably want different
# behavior for basemap tiles (many, large, requested constantly) versus
# these small, rarely-changing files (thirteen of them, above).
VENDOR_FETCH_TIMEOUT = float(os.environ.get("VENDOR_FETCH_TIMEOUT", "4"))
VENDOR_SERVER_FETCH_UPSTREAM = os.environ.get("VENDOR_SERVER_FETCH_UPSTREAM", "true").lower() != "false"

# How long a cached copy is trusted before the server bothers attempting a
# fresh re-fetch on the next request - these files change rarely (pinned
# CDN versions), so there's no need to check on literally every page load.
VENDOR_REFRESH_INTERVAL_HOURS = float(os.environ.get("VENDOR_REFRESH_INTERVAL_HOURS", "24"))

# Default map center/zoom - Jacksonville State University's main campus
# (Jacksonville, AL). Change this if re-purposing the map for a different
# site; also update the "Jacksonville State University" saved view below
# and the guest-mode initial-view lookup in static/js/app.js
# (applyDefaultMapPositionFromFirstView), which looks up a saved view by
# this exact name for every logged-out visitor.
DEFAULT_MAP_CENTER = [33.8203, -85.7679]
DEFAULT_MAP_ZOOM = 17

# Seed values written to data/node_types.json the first time the app runs.
# After that, node types are fully managed through the UI / node_types API
# and this dict is no longer consulted. Each type has a shape used to
# render its marker and an "icon" - a Font Awesome (Free, Solid style)
# icon name, rendered via a self-hosted <i class="fa-solid fa-..."> tag
# (see static/vendor/fontawesome/) shown in the center of the shape.
# Node color is NOT part of a type - every node's color is driven by its
# up/down status instead (see STATUS_COLORS below), so the same marker
# shape/icon can still be told apart by health at a glance.
DEFAULT_NODE_TYPES = {
    "switch": {"label": "Switch", "shape": "square", "icon": "network-wired"},
    "ap": {"label": "Wireless AP", "shape": "circle", "icon": "wifi"},
    "camera": {"label": "IP Camera", "shape": "diamond", "icon": "video"},
    "idf": {"label": "IDF", "shape": "hexagon", "icon": "server"},
}
NODE_SHAPES = ["circle", "square", "diamond", "hexagon", "triangle"]

# Seed values written to data/floors.json the first time the app runs.
DEFAULT_FLOORS = ["First", "Second", "Third"]

# Status colors used for every node marker - see app.py's
# _compute_node_status: "up"/"down" come from either a manual
# meta.status_override or an automatic YouTube-feed check;
# "unmonitored" is used for any node with neither configured.
STATUS_COLORS = {"up": "#20BF6B", "down": "#EB3B5A", "unmonitored": "#4F8EF7"}

# Seed values written to data/views.json the first time the app runs - the
# "saved views" feature backing the multi-location zoomhome control. This
# specific name ("Jacksonville State University") is also hardcoded into
# static/js/app.js's guest-mode initial view lookup (see
# applyDefaultMapPositionFromFirstView) - every logged-out visitor always
# starts here by name, regardless of how this list gets reordered, so an
# editor reordering/renaming other saved views can't accidentally change
# where a fresh guest lands. Rename this view (or edit its position) only
# if you deliberately want to move where guests start.
DEFAULT_VIEWS = [
    {"id": "view-default", "name": "Jacksonville State University", "lat": DEFAULT_MAP_CENTER[0], "lng": DEFAULT_MAP_CENTER[1], "zoom": DEFAULT_MAP_ZOOM, "parent_id": None}
]

HOST = os.environ.get("MAP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MAP_PORT", "5000"))
# Only relevant when running `python app.py` directly (e.g. local dev) -
# production deployment runs via gunicorn instead, which never calls
# app.run() or reads this flag. Defaults to off since debug mode exposes
# the Werkzeug interactive debugger/reloader, which must never be enabled
# against a production deployment.
DEBUG = os.environ.get("MAP_DEBUG", "false").lower() == "true"

# --- Uploads ---------------------------------------------------------------
# Applies to every upload (node photos, image layers, etc) - Flask rejects
# anything larger with a 413 before it ever reaches our own code. Change
# this (or set MAX_UPLOAD_SIZE_MB in the environment) to raise/lower the
# limit without touching app.py.
MAX_UPLOAD_SIZE_MB = float(os.environ.get("MAX_UPLOAD_SIZE_MB", "5"))

# --- Authentication / access control -----------------------------------------------
# The whole app requires login. Accounts are either created locally (by an
# admin, through the Users panel) or auto-provisioned the first time
# someone signs in via OIDC (see below) - see app.py's login_oidc_callback.
USERS_FILE = os.path.join(DATA_DIR, "users.json")

# Session cookie signing key. If left unset, app.py generates a random one
# on first run and persists it to SECRET_KEY_FILE (alongside the rest of
# data/), so logins survive a process restart. Set this explicitly
# yourself only if you run multiple app instances that need to share
# sessions.
SECRET_KEY = os.environ.get("SECRET_KEY", "")
SECRET_KEY_FILE = os.path.join(DATA_DIR, "secret_key.txt")

# Bootstrap admin account - created automatically the first time the app
# runs (i.e. data/users.json doesn't exist yet), so there's always a way to
# log in and start adding other users/configuring OIDC. If
# INITIAL_ADMIN_PASSWORD is left blank, a random password is generated and
# printed to the server log ONCE on that first run - change it after
# logging in.
INITIAL_ADMIN_USERNAME = os.environ.get("INITIAL_ADMIN_USERNAME", "admin")
INITIAL_ADMIN_EMAIL = os.environ.get("INITIAL_ADMIN_EMAIL", "")
INITIAL_ADMIN_PASSWORD = os.environ.get("INITIAL_ADMIN_PASSWORD", "")

# --- OIDC single sign-on (Keycloak) - optional, leave OIDC_ISSUER blank to
# disable and use local accounts only. ---
# All of these env vars only ever *seed* data/oidc_settings.json the very
# first time the app runs (same convention as the LDAP service account
# credentials below) - after that, an admin manages every one of them from
# the configuration page's Users tab instead, and changes there take
# effect immediately (no restart needed): saving re-registers the Authlib
# OAuth client against whatever's now saved. Editing these env vars after
# data/oidc_settings.json already exists has no effect.
#
# OIDC_ISSUER is your Keycloak realm's base URL, e.g.
#   https://keycloak.example.com/realms/network-map
# Keycloak publishes discovery metadata at
#   {OIDC_ISSUER}/.well-known/openid-configuration
# Register a confidential OIDC client in that realm with a valid redirect
# URI of:
#   https://<this app's public host>/login/oidc/callback
OIDC_ISSUER = os.environ.get("OIDC_ISSUER", "").rstrip("/")
OIDC_CLIENT_ID = os.environ.get("OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")
OIDC_ENABLED = bool(OIDC_ISSUER and OIDC_CLIENT_ID and OIDC_CLIENT_SECRET)
OIDC_BUTTON_LABEL = os.environ.get("OIDC_BUTTON_LABEL", "Sign in with SSO")

# Many internal Keycloak deployments present a certificate issued by a
# private/internal CA (or a self-signed one) that Python's default trust
# store doesn't know about - every request the app makes to Keycloak
# (discovery, token exchange, userinfo) will fail with SSLCertVerificationError
# until one of these is set:
#   - OIDC_CA_BUNDLE (preferred): path to a PEM file containing your
#     internal CA's certificate (or the full chain) - mount it into the
#     container and point this at it. Verification still happens, just
#     against your own CA instead of only the public trust store.
#   - OIDC_VERIFY_SSL=false (last resort, same convention as
#     LDAP_VERIFY_SSL below): disables certificate verification
#     entirely for OIDC requests. This is insecure - only ever use it on a
#     trusted internal network as a stopgap - prefer OIDC_CA_BUNDLE.
OIDC_CA_BUNDLE = os.environ.get("OIDC_CA_BUNDLE", "")
OIDC_VERIFY_SSL = os.environ.get("OIDC_VERIFY_SSL", "true").lower() != "false"

# Any user authenticating via OIDC with one of these emails is (re-)granted
# the admin role on every login - lets you designate admins straight from
# Keycloak without first touching the local user store. Comma-separated,
# case-insensitive. Kept as a plain comma-separated string in
# DEFAULT_OIDC_SETTINGS/data/oidc_settings.json (easier to show/edit as a
# single text field on the config page); app.py's _apply_oidc_settings()
# is what actually parses it into the set OIDC_ADMIN_EMAILS below.
OIDC_ADMIN_EMAILS_RAW = os.environ.get("OIDC_ADMIN_EMAILS", "")
OIDC_ADMIN_EMAILS = {e.strip().lower() for e in OIDC_ADMIN_EMAILS_RAW.split(",") if e.strip()}

OIDC_SETTINGS_FILE = os.path.join(DATA_DIR, "oidc_settings.json")

# First-run seed for data/oidc_settings.json - see the "OIDC single
# sign-on" comment above. Holds the client secret in the clear, so
# app.py excludes it from git snapshot history.
DEFAULT_OIDC_SETTINGS = {
    "issuer": OIDC_ISSUER,
    "client_id": OIDC_CLIENT_ID,
    "client_secret": OIDC_CLIENT_SECRET,
    "button_label": OIDC_BUTTON_LABEL,
    "ca_bundle": OIDC_CA_BUNDLE,
    "verify_ssl": OIDC_VERIFY_SSL,
    "admin_emails": OIDC_ADMIN_EMAILS_RAW,
}

# --- LDAP / Active Directory login - optional, leave LDAP_HOST blank to
# disable and use local accounts (and/or OIDC above) only. ---
# All of these env vars only ever *seed* data/ldap_settings.json the very
# first time the app runs (same convention as OIDC_* above) - after that,
# an admin manages every one of them from the configuration page's Users
# tab instead, and changes there take effect immediately (no restart
# needed). Editing these env vars after data/ldap_settings.json already
# exists has no effect.
#
# Unlike OIDC (a redirect to a separate login page), LDAP auth reuses the
# existing username/password form on /login: app.py's login_page() tries
# a matching *local* account first, and only falls back to an LDAP bind
# for a username that has no local account (or whose account isn't
# auth_source "local") - see ldap_client.py and login_page() for the
# full flow.
#
# Two binds happen per login attempt: first a read-only *service
# account* (LDAP_BIND_DN/LDAP_BIND_PASSWORD) searches the directory
# (LDAP_BASE_DN, filtered by LDAP_USER_FILTER) to find the person
# logging in and confirm - in the same search - that they belong to
# LDAP_ACCESS_GROUP_DN (nested membership included, via Active
# Directory's own recursive group-membership matching rule); then a
# second bind, as whatever entry that search found, using the password
# actually typed, is what verifies the password itself. Anyone not a
# member of LDAP_ACCESS_GROUP_DN is denied regardless of whether their
# AD password is correct - this is how access to this app is restricted
# to a subset of your Active Directory, rather than every AD account
# being able to sign in.
LDAP_HOST = os.environ.get("LDAP_HOST", "")
LDAP_PORT = int(os.environ.get("LDAP_PORT", "636"))
# LDAPS (encrypted from the start of the connection) vs. plain LDAP.
# StartTLS isn't offered as a separate option here - LDAPS on 636 is the
# standard, simpler-to-reason-about choice for a service that only ever
# talks to a single, already-known Active Directory host, and every
# domain controller that supports StartTLS also supports LDAPS.
LDAP_USE_SSL = os.environ.get("LDAP_USE_SSL", "true").lower() != "false"
LDAP_VERIFY_SSL = os.environ.get("LDAP_VERIFY_SSL", "true").lower() != "false"
# Service account used only to search the directory - needs no special
# AD privileges beyond ordinary read access to LDAP_BASE_DN. Accepts
# either a full distinguished name (CN=svc-networkmap,OU=...,DC=...) or
# (since this is Active Directory) a UPN like svc-networkmap@example.com -
# both work as the `user=` bind identity.
LDAP_BIND_DN = os.environ.get("LDAP_BIND_DN", "")
LDAP_BIND_PASSWORD = os.environ.get("LDAP_BIND_PASSWORD", "")
# Where in the directory to search for users - typically your domain's
# base DN (DC=example,DC=com) or a specific OU underneath it.
LDAP_BASE_DN = os.environ.get("LDAP_BASE_DN", "")
# {username} is replaced (after escaping any LDAP filter metacharacters -
# see ldap_client.py's escape_filter_chars use) with whatever was typed
# into the login form's username field. Must be a single well-formed,
# self-contained filter term (it gets wrapped in its own "(&...)" together
# with the access-group check below) - the default matches Active
# Directory's usual Windows-logon username (sAMAccountName). Change the
# attribute here if your users log in some other way, e.g.
# "(&(objectClass=user)(userPrincipalName={username}))" for a full
# user@domain login instead.
LDAP_USER_FILTER = os.environ.get("LDAP_USER_FILTER", "(&(objectClass=user)(sAMAccountName={username}))")
# Distinguished name of the AD group that gates access to this app -
# every member (including nested/indirect members of that group) can log
# in; everyone else is denied, regardless of whether their AD password is
# correct. Required - LDAP login stays disabled without one, since
# skipping this check would mean "every account in the whole directory
# can log into this app" the moment a host/bind DN/base DN are filled in,
# which is never what you want for a group-gated app like this one.
LDAP_ACCESS_GROUP_DN = os.environ.get("LDAP_ACCESS_GROUP_DN", "")
# Seconds to wait on the domain controller before giving up - covers both
# the initial connection and each individual bind/search.
LDAP_TIMEOUT = float(os.environ.get("LDAP_TIMEOUT", "5"))

LDAP_ENABLED = bool(LDAP_HOST and LDAP_BIND_DN and LDAP_BIND_PASSWORD and LDAP_BASE_DN and LDAP_ACCESS_GROUP_DN)

LDAP_SETTINGS_FILE = os.path.join(DATA_DIR, "ldap_settings.json")

# Uploaded via the config page's Users tab (see app.py's
# POST/DELETE /api/settings/ldap/ca_bundle) rather than set as a file-path
# env var like OIDC_CA_BUNDLE - Active Directory's LDAPS certificate is
# typically issued by an internal CA that's often easier for an admin to
# have on hand as a file to upload through the browser than to get onto
# the server's filesystem by hand. Fixed filename (not
# user-chosen) since only one CA bundle is ever active at a time; simply
# overwritten by a new upload. Not a secret (a CA certificate is public by
# definition), so - unlike ldap_settings.json below - it doesn't strictly
# need git-snapshot exclusion, but is excluded anyway since a binary/PEM
# blob isn't meaningful to diff or restore through that feature and the
# admin who uploaded it still has the original file to re-upload if ever
# needed.
LDAP_CA_BUNDLE_FILE = os.path.join(DATA_DIR, "ldap_ca_bundle.pem")

# First-run seed for data/ldap_settings.json - see the "LDAP /
# Active Directory login" comment above. Holds the service account's
# password in the clear (same trust model as data/oidc_settings.json),
# so app.py excludes it from git snapshot history the same way.
DEFAULT_LDAP_SETTINGS = {
    "host": LDAP_HOST,
    "port": LDAP_PORT,
    "use_ssl": LDAP_USE_SSL,
    "verify_ssl": LDAP_VERIFY_SSL,
    "bind_dn": LDAP_BIND_DN,
    "bind_password": LDAP_BIND_PASSWORD,
    "base_dn": LDAP_BASE_DN,
    "user_filter": LDAP_USER_FILTER,
    "access_group_dn": LDAP_ACCESS_GROUP_DN,
    "timeout": LDAP_TIMEOUT,
}

# --- Data safety -------------------------------------------------------------------
# Protects against accidental data loss when multiple people edit map data
# at once: crash-safe writes, soft-delete with a restorable trash, a
# who/what/when audit log, warning on (rather than silently allowing) a
# stale overwrite, and automatic versioned snapshots of data/. See
# app.py's "data safety" section and the configuration page's "Data
# Safety" tab.
#
# Same convention as DEFAULT_NODE_TYPES/DEFAULT_FLOORS/DEFAULT_VIEWS
# above: these are only the values data/settings.json is seeded with the
# very first time the app runs - after that, admins manage them from the
# config page (or the /api/settings route directly) and this dict is
# never consulted again. The env vars below just let a fresh deployment
# start with different defaults without an admin having to click through
# the UI first.
DEFAULT_DATA_SAFETY_SETTINGS = {
    # Deleting a node/shape/image layer/saved view marks it deleted
    # instead of removing it outright - it disappears from normal use
    # exactly as before, but can be restored from the config page's Trash
    # tab (or permanently purged from there by hand - there's no automatic
    # background purge). Users, floors, and node types are unaffected by
    # this setting - see the README for why those specifically remain
    # plain hard deletes.
    "soft_delete_enabled": os.environ.get("SOFT_DELETE_ENABLED", "true").lower() != "false",
    # Records a {who, when, what, on which record, summary of what changed}
    # entry for every create/update/delete/restore across map data - see
    # the config page's Audit Log tab.
    "audit_log_enabled": os.environ.get("AUDIT_LOG_ENABLED", "true").lower() != "false",
    # Oldest entries are trimmed once the log passes this size, so
    # data/audit_log.json can't grow without bound on a long-lived
    # deployment.
    "audit_log_max_entries": int(os.environ.get("AUDIT_LOG_MAX_ENTRIES", "5000")),
    # If someone else saved a change to a node/shape/layer/view
    # after you loaded it but before you saved your own edit, reject the
    # save with a clear conflict warning instead of silently overwriting
    # their change (last-write-wins). Only takes effect for a request
    # that actually reports which version it started from - see
    # app.py's _check_stale().
    "stale_write_protection_enabled": os.environ.get("STALE_WRITE_PROTECTION_ENABLED", "true").lower() != "false",
    # Commits data/*.json to a local git repository (data/.git) after
    # every save, so any past version can be listed, diffed, or restored
    # from the config page's Data Safety tab - see app.py's _snapshot_*
    # functions. Requires `git` to be installed and on PATH.
    "data_snapshots_enabled": os.environ.get("DATA_SNAPSHOTS_ENABLED", "true").lower() != "false",
}

SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
AUDIT_LOG_FILE = os.path.join(DATA_DIR, "audit_log.json")

# Set to true only if this app sits behind a reverse proxy that terminates
# TLS and forwards X-Forwarded-* headers - needed so redirect URIs built
# for OIDC (and secure cookies) use https instead of http.
TRUST_PROXY = os.environ.get("TRUST_PROXY", "false").lower() == "true"

# Marks the session cookie Secure (browsers will never send it over plain
# HTTP) - defaults to matching TRUST_PROXY, since that's the same signal
# ("a proxy in front of this app terminates TLS") this decision should
# follow. Only set this env var explicitly if that default is wrong for
# your setup, e.g. TLS is terminated by something that doesn't forward
# X-Forwarded-* headers, so TRUST_PROXY has to stay false but the cookie
# should still be marked Secure. Leaving this true with no HTTPS anywhere
# in front of the app will silently break login (the browser drops the
# cookie), so only override it if you're sure.
#
# Blank/unset falls through to the TRUST_PROXY-based default below - not
# just `os.environ.get("SESSION_COOKIE_SECURE", ...)`, because some
# process managers/shells always set a variable that's merely blank in
# .env to an empty string rather than leaving it unset entirely, which
# would otherwise defeat the fallback below.
_session_cookie_secure_env = os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower()
if _session_cookie_secure_env in ("true", "false"):
    SESSION_COOKIE_SECURE = _session_cookie_secure_env == "true"
else:
    SESSION_COOKIE_SECURE = TRUST_PROXY

# Slows down online password guessing against /login: after this many
# failed attempts for a given username within the window, further
# attempts for that username are rejected (without even checking the
# password) until the window has passed since the last failed attempt.
# Tracked in memory only (see app.py's _login_failures) - this is a
# single-process app by design (see gunicorn.conf.py), so that's safe and
# needs no extra file/lock plumbing, and resetting on restart is fine
# since the goal is throttling, not a permanent record (that's the audit
# log's job). Not exposed on the config page - by the time someone with
# admin access wants to change this, they can already do more damage
# other ways, so there's little value in a UI for it, just an env var for
# the rare case the defaults don't fit.
LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_LOCKOUT_SECONDS = int(os.environ.get("LOGIN_LOCKOUT_SECONDS", "300"))

# --- IP camera live view (YouTube livestream) --------------------------------------
# Camera-type nodes show a live "Live View" popup on the map backed by a
# YouTube livestream - see app.py's get_node_stream and the node edit
# form's "YouTube livestream" field (meta.camera_youtube_id). This is a
# plain client-side <iframe> embed with no server-side proxying,
# credentials, or config needed at all - see the README's "IP camera live
# view" section.
