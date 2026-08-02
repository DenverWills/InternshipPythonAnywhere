"""
Thin wrapper around Active Directory / LDAP login (see config.py's "LDAP
authentication" section and app.py's login_page()).

Two separate binds happen for every login attempt, and this module is
deliberately structured around that split:

  1. A *service-account* bind (config.LDAP_BIND_DN/LDAP_BIND_PASSWORD) -
     a read-only directory account, not the person logging in - used only
     to search the directory for the user typing their username, and to
     confirm (in the same search filter) that they're a member of the
     app's access-control group. This bind proves nothing about the
     person logging in; it just proves this app can read the directory.
  2. A second bind, as whatever entry the search above found, using the
     password the person actually typed - this is the one that proves
     they know their own AD password. Only if *this* bind also succeeds
     does authenticate() report success.

Nested group membership (a user who's a member of a group that is itself
a member of the configured access group) is resolved directory-side using
Active Directory's LDAP_MATCHING_RULE_IN_CHAIN extended match
(1.2.840.113556.1.4.1941 - see
https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-adts/44b30f3e-2c9b-4bb5-bff9-e1f4b4b41f2f)
rather than this code walking the group tree itself - simpler and lets AD
do the (potentially expensive) recursive lookup with its own indexes.
"""
import os
import ssl

from ldap3 import SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

import config

# AD-specific extended matching rule: "is a member of this group, at any
# nesting depth" - see the module docstring above. Appended to whichever
# access-group DN is configured, inside the combined search filter built
# by _build_search_filter().
_LDAP_MATCHING_RULE_IN_CHAIN = "1.2.840.113556.1.4.1941"


class LDAPError(Exception):
    """Raised for a connection/configuration-level failure (can't reach
    the server, service-account bind rejected, bad filter syntax, etc.) -
    as opposed to authenticate() returning None for an ordinary "wrong
    username or password" outcome, which is not an error, just a no."""


def _server(settings):
    tls = None
    if settings.get("use_ssl", True):
        ca_bundle = config.LDAP_CA_BUNDLE_FILE if os.path.exists(config.LDAP_CA_BUNDLE_FILE) else None
        validate = ssl.CERT_REQUIRED if settings.get("verify_ssl", True) else ssl.CERT_NONE
        tls = Tls(validate=validate, ca_certs_file=ca_bundle)
    return Server(
        settings.get("host") or "",
        port=int(settings.get("port") or (636 if settings.get("use_ssl", True) else 389)),
        use_ssl=bool(settings.get("use_ssl", True)),
        tls=tls,
        connect_timeout=float(settings.get("timeout") or 5),
        get_info=None,  # skip the DSE/schema info fetch - this app never needs it, so save the round-trip
    )


def _service_connection(settings):
    """Binds as the read-only service account. Raises LDAPError with a
    readable message on any failure - bad host/port, TLS/cert problem, or
    the service account's own credentials being rejected."""
    host = (settings.get("host") or "").strip()
    if not host:
        raise LDAPError("A server host is required.")
    bind_dn = (settings.get("bind_dn") or "").strip()
    if not bind_dn:
        raise LDAPError("A service account bind DN is required.")
    if not settings.get("bind_password"):
        raise LDAPError("No service account password saved yet - enter one to test.")
    try:
        return Connection(
            _server(settings),
            user=bind_dn,
            password=settings["bind_password"],
            # int, not float: on Linux, ldap3 feeds this straight into a
            # struct.pack('LL', ...) call to set SO_RCVTIMEO, which raises
            # "required argument is not an integer" for a float. Windows
            # takes a different (float-tolerant) code path for the same
            # setting, which is why this only ever surfaces on a Linux
            # deployment even with identical configured settings.
            receive_timeout=int(settings.get("timeout") or 5),
            auto_bind=True,
        )
    except LDAPException as exc:
        raise LDAPError(f"Service account bind failed: {exc}") from exc


def _build_search_filter(settings, username):
    """Combines the configured per-user search filter with the access
    group's nested-membership check into one filter, so a single search
    both finds the user *and* enforces "must be in the access group" -
    if nobody matches, the caller can't tell (and doesn't need to tell
    the person logging in) whether that's because the username doesn't
    exist, the password would've been wrong anyway, or they're just not
    in the group - same "Invalid username or password" for all three,
    exactly like a failed local-account login already behaves."""
    user_filter = (settings.get("user_filter") or "").strip()
    if not user_filter:
        raise LDAPError("A user search filter is required.")
    # escape_filter_chars neutralizes LDAP filter metacharacters
    # (parentheses, *, backslash, NUL) in the raw username someone typed
    # into the login form, the same reason SQL uses parameterized
    # queries instead of string-formatting values into a query - without
    # this, a crafted "username" could alter the filter's logic (LDAP
    # filter injection).
    safe_username = escape_filter_chars(username)
    try:
        filter_str = user_filter.format(username=safe_username)
    except (KeyError, IndexError) as exc:
        raise LDAPError(f"User search filter is missing or misusing {{username}}: {exc}") from exc
    group_dn = (settings.get("access_group_dn") or "").strip()
    if group_dn:
        safe_group = escape_filter_chars(group_dn)
        filter_str = f"(&{filter_str}(memberOf:{_LDAP_MATCHING_RULE_IN_CHAIN}:={safe_group}))"
    return filter_str


def authenticate(settings, username, password):
    """Returns {"username", "email", "name"} extracted from AD if
    username/password both match a directory entry that's also a member
    of the configured access group, or None for any kind of "no" (wrong
    password, unknown username, not in the access group, or a disabled/
    locked AD account rejecting the bind).

    Raises LDAPError only for a connection/configuration problem (can't
    reach the server, service account rejected, bad filter) - the caller
    should treat that as "LDAP is misconfigured or unreachable right
    now", distinct from an ordinary failed login."""
    if not username or not password:
        return None

    base_dn = (settings.get("base_dn") or "").strip()
    if not base_dn:
        raise LDAPError("A search base DN is required.")

    service_conn = _service_connection(settings)
    try:
        search_filter = _build_search_filter(settings, username)
        try:
            service_conn.search(
                search_base=base_dn,
                search_filter=search_filter,
                search_scope=SUBTREE,
                attributes=["mail", "displayName", "sAMAccountName"],
            )
        except LDAPException as exc:
            raise LDAPError(f"Directory search failed: {exc}") from exc
        entries = service_conn.entries
        if len(entries) != 1:
            # 0 matches: wrong username, or right username but not in the
            # access group. >1 matches would mean an ambiguous filter
            # (shouldn't happen with a well-formed sAMAccountName filter)
            # - either way, this isn't a login this app can safely allow.
            return None
        entry = entries[0]
        user_dn = str(entry.entry_dn)
        email = str(entry.mail) if "mail" in entry and entry.mail else ""
        name = str(entry.displayName) if "displayName" in entry and entry.displayName else ""
        found_username = str(entry.sAMAccountName) if "sAMAccountName" in entry and entry.sAMAccountName else username
    finally:
        service_conn.unbind()

    # The bind that actually proves they know their own password - a
    # brand-new Connection (not the service account's), authenticating as
    # the DN just found, with the password they typed.
    try:
        user_conn = Connection(
            _server(settings),
            user=user_dn,
            password=password,
            # int, not float - see the matching comment in _service_connection().
            receive_timeout=int(settings.get("timeout") or 5),
            auto_bind=True,
        )
        user_conn.unbind()
    except LDAPException:
        return None

    return {
        "username": found_username,
        "email": email.strip().lower(),
        "name": name or found_username,
    }


def test_connection(settings):
    """Verifies the *pending* form values on the config page (not
    necessarily saved yet) - binds the service account and counts members
    of the configured access group, without needing anyone's real
    password. Raises LDAPError with a readable message on any failure;
    returns {"member_count": N} on success."""
    base_dn = (settings.get("base_dn") or "").strip()
    if not base_dn:
        raise LDAPError("A search base DN is required.")
    group_dn = (settings.get("access_group_dn") or "").strip()
    if not group_dn:
        raise LDAPError("An access group DN is required.")

    conn = _service_connection(settings)
    try:
        safe_group = escape_filter_chars(group_dn)
        search_filter = f"(&(objectClass=user)(memberOf:{_LDAP_MATCHING_RULE_IN_CHAIN}:={safe_group}))"
        try:
            conn.search(
                search_base=base_dn,
                search_filter=search_filter,
                search_scope=SUBTREE,
                attributes=["sAMAccountName"],
            )
        except LDAPException as exc:
            raise LDAPError(f"Directory search failed: {exc}") from exc
        return {"member_count": len(conn.entries)}
    finally:
        conn.unbind()
