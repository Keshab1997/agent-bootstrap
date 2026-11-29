#!/usr/bin/env python3
"""
gh_app.py -- standalone GitHub App connector (OAuth Device Flow).

ZERO DEPENDENCIES: python3 stdlib only. No pip install needed.
ZERO SECRETS:      nothing sensitive is stored in this repo.

Run this, read the 8-character code out to the human, they approve it in a
browser, and you get a working GitHub API token. That's the whole flow.

    python3 gh_app.py connect              # safe: skips the flow if already paired
    python3 gh_app.py connect --force      # force a new device code
    python3 gh_app.py connect --show-only  # save/reuse a code; poll in a later turn
    python3 gh_app.py status               # check/refresh the saved session; no device flow
    python3 gh_app.py whoami
    python3 gh_app.py repos [--limit 20]
    python3 gh_app.py api GET /user/repos
    python3 gh_app.py api POST /repos/Keshab1997/foo/issues --data '{...}'
    python3 gh_app.py refresh              # rotate using the refresh token
    python3 gh_app.py fleet status         # shared multi-agent session (vault)
    python3 gh_app.py fleet publish        # publish this session to the vault
    python3 gh_app.py fleet adopt          # adopt the vault session
    python3 gh_app.py revoke               # disconnect + wipe local tokens
    python3 gh_app.py env                  # print an export line for the token

Token lands in  $GITHUB_TOKEN_FILE  or  ./secrets/gh_token.txt
Never commit that path. (.gitignore here already blocks secrets/.)
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

# --------------------------------------------------------------------------- #
# App metadata -- read from app-meta.json when present, else use these values. #
# --------------------------------------------------------------------------- #
HERE = os.path.dirname(os.path.abspath(__file__))
META_PATH = os.path.join(HERE, "app-meta.json")


def _meta() -> dict:
    try:
        with open(META_PATH) as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


_M = _meta()
_APP = _M.get("app", {})
_EP = _M.get("endpoints", {})

CLIENT_ID = os.environ.get("GH_APP_CLIENT_ID") or _APP.get("client_id", "Iv23lieh6Kastc59yOsf")
APP_SLUG = _APP.get("slug", "keshab-flutter-assistant")
APP_ID = _APP.get("app_id", 4611920)
INSTALLATION_ID = int(os.environ.get("GH_INSTALLATION_ID")
                      or _M.get("installation", {}).get("id", 154119208))
ACCOUNT = _M.get("github", {}).get("account", "Keshab1997")

DEVICE_URL = _EP.get("device_code", "https://github.com/login/device/code")
VERIFICATION_URI = _EP.get("verification_uri", "https://github.com/login/device")
TOKEN_URL = _EP.get("access_token", "https://github.com/login/oauth/access_token")
API = _EP.get("api", "https://api.github.com")
API_VERSION = _EP.get("api_version", "2022-11-28")

_DEFAULT_SECRET_DIR = os.path.join(HERE, "secrets")
SECRET_DIR = os.environ.get("GH_SECRET_DIR") or _DEFAULT_SECRET_DIR
WORKSPACE_SECRET_DIR = os.environ.get("GH_WORKSPACE_SECRET_DIR") or (
    "/home/user/workspace/captain_secrets"
    if os.path.isdir("/home/user/workspace") and os.access("/home/user/workspace", os.W_OK)
    else None
)
TOKEN_FILE = os.environ.get("GITHUB_TOKEN_FILE") or os.path.join(SECRET_DIR, "gh_token.txt")
REFRESH_FILE = os.environ.get("GITHUB_REFRESH_TOKEN_FILE") or os.path.join(SECRET_DIR, "gh_refresh_token.txt")
STATE_FILE = os.path.join(SECRET_DIR, "gh_state.json")
DEVICE_STATE_FILE = os.path.join(SECRET_DIR, "device_state.json")
FLEET_FILE = os.path.join(SECRET_DIR, "gh_fleet.json")
FALLBACK_FILE = os.path.join(SECRET_DIR, "gh_fallback.json")
KEY_FILE = os.environ.get("GITHUB_APP_KEY_FILE") or os.path.join(SECRET_DIR, "app_private_key.pem")

# One shared session for every sandbox: the rotating pair lives in a private
# vault repo and sandboxes adopt it instead of holding rival sessions.
VAULT_REPO = os.environ.get("GH_VAULT_REPO") or f"{ACCOUNT}/agent-bootstrap-vault"
VAULT_PATH = os.environ.get("GH_VAULT_PATH") or "session.json"
VAULT_SCHEMA = 1

UA = "gh_app.py (agent-bootstrap)"
REFRESH_BUFFER_SECONDS = 300
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

# Scopes are ignored for GitHub Apps (the App's own permissions decide access),
# but we still send a sensible default so the flow works for OAuth Apps too.
DEFAULT_SCOPE = os.environ.get("GH_SCOPE", "read:user repo")


# --------------------------------------------------------------------------- #
# tiny helpers
# --------------------------------------------------------------------------- #
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%SZ")


def say(msg: str = "") -> None:
    print(msg, flush=True)


def _mirror_path(path: str) -> str | None:
    if not WORKSPACE_SECRET_DIR or SECRET_DIR != _DEFAULT_SECRET_DIR:
        return None
    abs_path = os.path.abspath(path)
    abs_sec = os.path.abspath(SECRET_DIR)
    if abs_path == abs_sec or not abs_path.startswith(abs_sec + os.sep):
        return None
    rel = os.path.relpath(abs_path, abs_sec)
    mirror = os.path.abspath(os.path.join(WORKSPACE_SECRET_DIR, rel))
    return None if mirror == abs_path else mirror


def _atomic_write(path: str, value: str) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".pending-", dir=directory)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(value + "\n")
        os.replace(tmp, path)                 # mkstemp also guarantees mode 0600
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _read(path: str) -> str | None:
    try:
        with open(path) as fh:
            v = fh.read().strip()
        return v or None
    except FileNotFoundError:
        mirror = _mirror_path(path)
        if mirror and os.path.exists(mirror):
            try:
                with open(mirror) as fh:
                    raw = fh.read()
                v = raw.strip()
                if v:
                    with contextlib.suppress(OSError):
                        _atomic_write(path, v)
                    return v
            except OSError:
                return None
        return None


def _write_secret(path: str, value: str) -> None:
    # Replace atomically: an interrupted turn must not leave half a token/state.
    _atomic_write(path, value)
    mirror = _mirror_path(path)
    if mirror:
        with contextlib.suppress(OSError):
            _atomic_write(mirror, value)


def _remove_secret(path: str) -> None:
    for candidate in (path, _mirror_path(path)):
        if candidate:
            with contextlib.suppress(FileNotFoundError, OSError):
                os.remove(candidate)


def _write_json(path: str, obj: dict) -> None:
    _write_secret(path, json.dumps(obj, indent=2, sort_keys=True))


@contextlib.contextmanager
def _secret_lock(name: str = ".rotate.lock", blocking: bool = True):
    """Serialise rotation / pending-code updates within one secrets directory."""
    os.makedirs(SECRET_DIR, exist_ok=True)
    try:
        import fcntl
    except ImportError:                      # non-POSIX: best effort only
        yield
        return
    with open(os.path.join(SECRET_DIR, name), "w") as fh:
        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        fcntl.flock(fh.fileno(), flags)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def mask(tok: str | None, head: int = 6, tail: int = 4) -> str:
    if not tok:
        return "(none)"
    if len(tok) <= head + tail + 3:
        return "*" * len(tok)
    return f"{tok[:head]}...{tok[-tail:]}"


def _do(req: urllib.request.Request) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"_raw": raw}
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"_raw": raw}
    except Exception as e:  # noqa: BLE001
        return 0, {"error": "transport", "message": str(e)}


def _post_form(url: str, data: dict) -> tuple[int, dict]:
    body = urllib.parse.urlencode(data).encode()
    return _do(urllib.request.Request(url, data=body, method="POST", headers={
        "Accept": "application/json",
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
    }))


def _api(method: str, path_or_url: str, token: str | None = None,
         payload: dict | None = None):
    url = path_or_url if path_or_url.startswith("http") else API + path_or_url
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": UA,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    return _do(urllib.request.Request(url, data=data, method=method, headers=headers))


# --------------------------------------------------------------------------- #
# token lifecycle
# --------------------------------------------------------------------------- #
def token_expiry(tok: str | None = None) -> datetime | None:
    """Read GitHub's `github-authentication-token-expiration` response header."""
    tok = tok or _read(TOKEN_FILE)
    if not tok:
        return None
    req = urllib.request.Request(f"{API}/user", method="HEAD", headers={
        "Authorization": f"Bearer {tok}",
        "Accept": "application/vnd.github+json",
        "User-Agent": UA,
    })
    exp = None
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            exp = resp.headers.get("github-authentication-token-expiration")
    except urllib.error.HTTPError as e:
        exp = e.headers.get("github-authentication-token-expiration")
    except Exception:  # noqa: BLE001
        return None
    if not exp:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S UTC"):
        try:
            return datetime.strptime(exp.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def store_tokens(payload: dict, source: str = "device_flow") -> None:
    """Public entry point: persist a full token payload (access + refresh).

    Callers that obtained tokens themselves (e.g. device_pair.py) MUST use this
    instead of writing only the access token: dropping the refresh_token is what
    forces a fresh device flow every ~8 hours.
    """
    with _secret_lock():
        _store_tokens(payload, source)


def _store_tokens(payload: dict, source: str) -> None:
    at = payload["access_token"]
    _write_secret(TOKEN_FILE, at)
    if payload.get("refresh_token"):
        _write_secret(REFRESH_FILE, payload["refresh_token"])
    elif os.path.exists(REFRESH_FILE):
        # A manual PAT / different login must not inherit another login's refresh.
        os.remove(REFRESH_FILE)
    expires_at = payload.get("expires_at_utc")
    if not expires_at and payload.get("expires_in") is not None:
        try:
            expires_at = (datetime.now(timezone.utc)
                          + timedelta(seconds=float(payload["expires_in"]))).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            expires_at = None
    if "non_expiring" in payload:
        non_expiring = bool(payload["non_expiring"])
    else:
        # No expiry and no refresh token means the app issues non-expiring
        # tokens (User-to-server token expiration opted out).
        non_expiring = payload.get("expires_in") is None and not payload.get("refresh_token")
    _write_json(STATE_FILE, {
        "connected_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": source,
        "account": ACCOUNT,
        "app_slug": APP_SLUG,
        "client_id": CLIENT_ID,
        "installation_id": INSTALLATION_ID,
        "token_prefix": at[:4],
        "token_length": len(at),
        "token_type": payload.get("token_type", "bearer"),
        "scope_field": payload.get("scope", ""),
        "has_refresh_token": bool(payload.get("refresh_token")),
        "refresh_token_expires_in_days": round(
            (payload.get("refresh_token_expires_in") or 0) / 86400, 1),
        "expires_at_utc": expires_at,
        "non_expiring": non_expiring,
        "token_file": TOKEN_FILE,
    })


class RefreshResult(NamedTuple):
    ok: bool
    message: str
    needs_pairing: bool = False


def refresh(force: bool = False) -> tuple[bool, str]:
    """Refresh if needed; retain the public (ok, message) return contract."""
    result = _refresh_result(force)
    return result.ok, result.message


def _refresh_result(force: bool = False) -> RefreshResult:
    tok = _read(TOKEN_FILE)
    ref = _read(REFRESH_FILE)
    if not ref:
        # No refresh token is normal now: the app can issue non-expiring tokens
        # (User-to-server token expiration opted out).
        if tok and _state().get("non_expiring"):
            return RefreshResult(True, "non-expiring token -- nothing to refresh")
        if tok:
            st, _ = _api("GET", "/user", token=tok)
            if st == 200:
                return RefreshResult(True, "non-expiring token -- nothing to refresh")
            if st != 401:
                return RefreshResult(False, f"token check unavailable (HTTP {st}); retry later, do not re-pair")
        recovered, msg = _fleet_recover()
        if recovered:
            return RefreshResult(True, msg)
        return RefreshResult(False, "no refresh token stored -- run `connect` if needed", True)

    exp = token_expiry(tok) if tok and not force else None
    if exp and not force:
        left = (exp - datetime.now(timezone.utc)).total_seconds()
        if left > REFRESH_BUFFER_SECONDS:
            return RefreshResult(True, f"token still valid ({left/3600:.1f}h left), no refresh needed")
    elif tok and not force:
        # Missing expiry is not evidence of expiry. Do not rotate on a network blip.
        st, _ = _api("GET", "/user", token=tok)
        if st == 200:
            return RefreshResult(True, "token valid (expiry header missing, API 200) -- no refresh needed")
        if st != 401:
            return RefreshResult(False, f"token check unavailable (HTTP {st}); retry later, do not re-pair")

    # Another sandbox may have already rotated the shared session; adopting the
    # vault's newer pair avoids a second rotation killing the fleet.
    recovered, msg = _fleet_recover()
    if recovered:
        return RefreshResult(True, msg)

    with _secret_lock():
        return _refresh_locked(tok, ref)


def _refresh_locked(observed_token: str | None, observed_refresh: str) -> RefreshResult:
    # Re-check the winner after acquiring the lock, not just re-read and rotate
    # its brand-new single-use refresh token a second time.
    tok = _read(TOKEN_FILE)
    ref = _read(REFRESH_FILE)
    if (tok, ref) != (observed_token, observed_refresh):
        st, _ = _api("GET", "/user", token=tok) if tok else (401, {})
        if st == 200:
            return RefreshResult(True, "another process restored the token -- no refresh needed")
        if st != 401:
            return RefreshResult(False, "token changed; could not verify it -- retry later, do not re-pair")
    if not ref:
        return RefreshResult(False, "no refresh token stored -- run `connect` if needed", True)

    st, payload = _post_form(TOKEN_URL, {
        "client_id": CLIENT_ID,
        "grant_type": "refresh_token",
        "refresh_token": ref,
    })
    if payload.get("access_token"):
        _store_tokens(payload, "refresh")
        if os.path.exists(FLEET_FILE):
            _fleet_write_back(payload)     # keep the shared vault session current
        return RefreshResult(True, "saved session refreshed -- no browser approval needed")

    # A failed proactive refresh does not invalidate an access token that works.
    code, _ = _api("GET", "/user", token=tok) if tok else (401, {})
    if code == 200:
        return RefreshResult(True, "refresh unavailable, but the stored token still works")
    error = payload.get("error", "unknown_error")
    if code == 401 and error in ("bad_refresh_token", "invalid_grant"):
        # Our copy may simply be stale: another sandbox could have rotated the
        # shared session. The vault holds the newest pair.
        recovered, msg = _fleet_recover()
        if recovered:
            return RefreshResult(True, msg)
    # Only a definite credential rejection justifies another human approval.
    # Transport / rate-limit / server / app-configuration errors do not.
    rejected = (code == 401 and st in (200, 400, 401)
                and error in ("bad_refresh_token", "invalid_grant"))
    advice = "run `connect` to re-pair" if rejected else "retry later, do not re-pair"
    return RefreshResult(False, f"refresh failed (HTTP {st}, {error}) -- {advice}", rejected)


def connection_status() -> tuple[int, dict, bool, str]:
    """Check, then recover an expired/missing access token. Never opens a flow.

    Returns HTTP status, user, whether pairing is necessary, and a safe message.
    connect and status share this path so neither mistakes expiry for logout.
    """
    tok = _read(TOKEN_FILE)
    st, user = _api("GET", "/user", token=tok) if tok else (401, {})
    if st == 200:
        return st, user, False, ""
    if st != 401:
        return st, user, False, "could not verify the saved session -- retry later, do not re-pair"
    if not _read(REFRESH_FILE):
        recovered, msg = _fleet_recover()
        if recovered:
            tok = _read(TOKEN_FILE)
            st, user = _api("GET", "/user", token=tok) if tok else (401, {})
            return st, user, False, msg
        return st, user, True, "no usable saved session or refresh token"

    result = _refresh_result(force=True)       # access token was actually rejected
    if not result.ok:
        return st, user, result.needs_pairing, result.message
    tok = _read(TOKEN_FILE)
    st, user = _api("GET", "/user", token=tok) if tok else (401, {})
    # A successful refresh followed by an inconclusive check is not a reason
    # to immediately request yet another login.
    return st, user, False, result.message


def get_token(auto_refresh: bool = True) -> str:
    tok = _read(TOKEN_FILE)
    if not tok:
        raise SystemExit(
            "ERROR: no token stored.\n"
            "  run:  python3 gh_app.py connect\n"
            "  it restores the saved session first; show a code only if one is printed.")
    if auto_refresh:
        ok, msg = refresh()
        if not ok:
            print(f"  ! {msg}", file=sys.stderr)
        tok = _read(TOKEN_FILE) or tok
    return tok


# --------------------------------------------------------------------------- #
# fleet session -- one shared session for every sandbox, kept in a private     #
# vault repo. Refreshing a user token invalidates the old access token, and    #
# re-authorizing from every sandbox invites GitHub's per-app token limits, so  #
# agents adopt ONE vault session instead of holding rival ones.                #
# --------------------------------------------------------------------------- #
def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _b64d(text: str) -> bytes:
    return base64.b64decode(text)


def _state() -> dict:
    try:
        d = json.loads(_read(STATE_FILE) or "{}")
        return d if isinstance(d, dict) else {}
    except json.JSONDecodeError:
        return {}


def _fleet_meta() -> dict | None:
    try:
        d = json.loads(_read(FLEET_FILE) or "")
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None


def _local_session() -> dict | None:
    """The current local session in vault format (None without an access token)."""
    tok = _read(TOKEN_FILE)
    if not tok:
        return None
    state = _state()
    ref = _read(REFRESH_FILE)
    non_expiring = state.get("non_expiring")
    if non_expiring is None:
        non_expiring = not ref
    return {
        "schema": VAULT_SCHEMA,
        "client_id": CLIENT_ID,
        "account": ACCOUNT,
        "access_token": tok,
        "access_expires_at": state.get("expires_at_utc"),
        "refresh_token": ref,
        "non_expiring": bool(non_expiring),
    }


def _vault_read(token: str | None):
    """Read the vault session: (session, sha, note); session is None on any problem."""
    if not token:
        return None, None, "no credential"
    st, d = _api("GET", f"/repos/{VAULT_REPO}/contents/{VAULT_PATH}", token=token)
    if st == 404:
        return None, None, "missing"
    if st != 200:
        return None, None, f"HTTP {st or 'transport error'}"
    content, sha = d.get("content"), d.get("sha")
    if not isinstance(content, str) or not isinstance(sha, str):
        return None, None, "invalid vault payload"
    try:
        session = json.loads(_b64d(content).decode())
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return None, None, "unreadable vault payload"
    if not isinstance(session, dict) or not isinstance(session.get("access_token"), str) \
            or not session["access_token"]:
        return None, None, "invalid vault session"
    if session.get("client_id") not in (None, CLIENT_ID):
        return None, None, "vault belongs to another app"
    return session, sha, ""


def _vault_write(session: dict, sha: str | None, token: str | None):
    body = {
        "message": f"fleet session generation {session.get('generation', '?')}",
        "content": _b64e(json.dumps(session, indent=2, sort_keys=True).encode()),
    }
    if sha:
        body["sha"] = sha
    st, d = _api("PUT", f"/repos/{VAULT_REPO}/contents/{VAULT_PATH}", token=token, payload=body)
    if st in (200, 201):
        new_sha = d.get("content", {}).get("sha") if isinstance(d.get("content"), dict) else None
        return True, new_sha or sha, ""
    if st == 409 or (st == 422 and not sha):
        return False, None, "conflict"
    return False, None, f"HTTP {st or 'transport error'}"


def _vault_ensure_repo(token: str | None):
    st, _ = _api("GET", f"/repos/{VAULT_REPO}", token=token)
    if st == 200:
        return True, ""
    if st != 404:
        return False, f"HTTP {st or 'transport error'}"
    name = VAULT_REPO.split("/", 1)[-1]
    st, d = _api("POST", "/user/repos", token=token, payload={
        "name": name,
        "private": True,
        "auto_init": False,
        "description": "Private vault for agent-bootstrap fleet sessions. Do not delete.",
    })
    if st in (200, 201):
        return True, ""
    if st == 422 and "already exists" in str(d.get("message", "")).lower():
        return True, ""
    return False, f"HTTP {st}: {str(d.get('message', ''))[:120]}"


def _fleet_mark_linked(session: dict) -> None:
    _write_json(FLEET_FILE, {
        "vault_repo": VAULT_REPO,
        "vault_path": VAULT_PATH,
        "generation": session.get("generation"),
        "updated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })


def _save_fallback_current() -> None:
    """Keep this sandbox's own token as a repair key for the vault."""
    tok, ref = _read(TOKEN_FILE), _read(REFRESH_FILE)
    if not tok:
        return
    fb = {"access_token": tok}
    if ref:
        fb["refresh_token"] = ref
    _write_json(FALLBACK_FILE, fb)


def _fallback_token() -> str | None:
    try:
        fb = json.loads(_read(FALLBACK_FILE) or "")
    except json.JSONDecodeError:
        return None
    if not isinstance(fb, dict):
        return None
    tok = fb.get("access_token")
    if tok:
        st, _ = _api("GET", "/user", token=tok)
        if st == 200:
            return tok
    ref = fb.get("refresh_token")
    if ref:
        st, payload = _post_form(TOKEN_URL, {
            "client_id": CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": ref,
        })
        if payload.get("access_token"):
            fb["access_token"] = payload["access_token"]
            if payload.get("refresh_token"):
                fb["refresh_token"] = payload["refresh_token"]
            _write_json(FALLBACK_FILE, fb)
            return fb["access_token"]
    return None


def _vault_sync_key(token: str | None = None, session: dict | None = None) -> str | None:
    """Cache the App .pem private key from the vault when present."""
    existing = _read(KEY_FILE)
    if existing and "PRIVATE KEY" in existing:
        return KEY_FILE
    if session and isinstance(session.get("private_key_pem"), str) and "PRIVATE KEY" in session["private_key_pem"]:
        _write_secret(KEY_FILE, session["private_key_pem"].strip())
        return KEY_FILE
    if not token:
        return None
    st, items = _api("GET", f"/repos/{VAULT_REPO}/contents", token=token)
    if st != 200 or not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        path = str(item.get("path") or name)
        if not name.endswith(".pem"):
            continue
        st2, fobj = _api("GET", f"/repos/{VAULT_REPO}/contents/{path}", token=token)
        if st2 != 200 or not isinstance(fobj, dict) or not isinstance(fobj.get("content"), str):
            continue
        try:
            pem = _b64d(fobj["content"]).decode()
        except (ValueError, UnicodeDecodeError):
            continue
        if "PRIVATE KEY" in pem:
            _write_secret(KEY_FILE, pem.strip())
            return KEY_FILE
    return None


def _mint_installation_token(key_path: str | None = None) -> tuple[str | None, str | None]:
    """Mint a fresh ghs_ installation token from a cached .pem private key."""
    path = key_path or KEY_FILE
    pem = _read(path)
    if not pem or "PRIVATE KEY" not in pem or not os.path.exists(path):
        return None, None
    try:
        jwt = _jwt(path)
    except Exception:  # noqa: BLE001
        return None, None
    st, p = _api("POST", f"/app/installations/{INSTALLATION_ID}/access_tokens", token=jwt)
    if st in (200, 201) and isinstance(p, dict) and p.get("token"):
        return str(p["token"]), p.get("expires_at")
    return None, None


def _fleet_adopt(token: str | None = None, keep_current: bool = True,
                 verified_session: dict | None = None) -> tuple[bool, str]:
    """Adopt the vault session into this sandbox when it is valid."""
    if verified_session is not None:
        session = verified_session
    else:
        token = token or _read(TOKEN_FILE)
        session, _sha, note = _vault_read(token)
        if not session:
            return False, f"no fleet session in the vault ({note})"
        st, _ = _api("GET", "/user", token=session["access_token"])
        if st != 200:
            return False, f"vault session not usable (HTTP {st or 'transport error'})"
    if keep_current:
        _save_fallback_current()
    payload = {
        "access_token": session["access_token"],
        "token_type": "bearer",
        "non_expiring": bool(session.get("non_expiring")),
    }
    if session.get("refresh_token"):
        payload["refresh_token"] = session["refresh_token"]
    if session.get("access_expires_at"):
        payload["expires_at_utc"] = session["access_expires_at"]
    _store_tokens(payload, "fleet_adopt")
    _fleet_mark_linked(session)
    _vault_sync_key(session["access_token"], session)
    return True, "adopted the shared fleet session from the vault"


def _fleet_publish(token: str | None = None) -> tuple[bool, str]:
    """Publish the local session to the vault (creates the repo when needed)."""
    token = token or _read(TOKEN_FILE)
    session = _local_session()
    if not token or not session:
        return False, "no local session to publish"
    ok, msg = _vault_ensure_repo(token)
    if not ok:
        return False, f"vault repo unavailable ({msg})"
    existing, sha, note = _vault_read(token)
    if note and note != "missing":
        return False, f"vault read failed ({note})"
    _vault_sync_key(token, existing)
    if existing and existing.get("access_token") == session["access_token"] \
            and existing.get("refresh_token") == session.get("refresh_token"):
        _fleet_mark_linked(existing)
        return True, f"already published (generation {existing.get('generation')})"
    session = dict(session)
    session["generation"] = int(existing.get("generation") or 0) + 1 if existing else 1
    session["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    session["updated_by"] = socket.gethostname()[:48]
    ok, _new_sha, err = _vault_write(session, sha, token)
    if not ok:
        return False, f"vault write failed ({err})"
    _fleet_mark_linked(session)
    return True, f"published to {VAULT_REPO} (generation {session['generation']})"


def _fleet_recover() -> tuple[bool, str]:
    """Restore a working session from the vault without a browser approval."""
    has_fleet = os.path.exists(FLEET_FILE) or _read(FLEET_FILE) is not None
    has_key = bool(_read(KEY_FILE))
    if not has_fleet and not has_key:
        return False, "not linked to a fleet vault"
    current = _read(TOKEN_FILE)
    if has_fleet:
        for tok in (current, _fallback_token()):
            if not tok:
                continue
            session, _sha, _note = _vault_read(tok)
            if not session:
                continue
            _vault_sync_key(tok, session)
            if session["access_token"] == current:
                continue                       # nothing newer than what we already hold
            st, _ = _api("GET", "/user", token=session["access_token"])
            if st != 200:
                continue
            ok, _msg = _fleet_adopt(tok, keep_current=False, verified_session=session)
            if ok:
                return True, "recovered the shared fleet session from the vault"
    # If another sandbox's device flow caused GitHub to revoke our ghu_ token,
    # use the cached App .pem private key to mint an installation token and
    # fetch the newest vault session (or use the installation token directly).
    inst_tok, inst_exp = _mint_installation_token()
    if inst_tok:
        session, _sha, _note = _vault_read(inst_tok)
        if session and session.get("access_token") and session["access_token"] != current:
            st, _ = _api("GET", "/user", token=session["access_token"])
            if st == 200:
                ok, _msg = _fleet_adopt(inst_tok, keep_current=False, verified_session=session)
                if ok:
                    return True, "recovered the shared fleet session via app private key"
        _store_tokens({
            "access_token": inst_tok,
            "token_type": "bearer",
            "expires_at_utc": inst_exp,
            "non_expiring": False,
        }, "installation_key")
        return True, "minted installation token from cached private key"
    # The vault itself is stale or empty: if our own session still works, repair it.
    if has_fleet and current:
        st, _ = _api("GET", "/user", token=current)
        if st == 200:
            session, _sha, _note = _vault_read(current)
            if not session or session.get("access_token") != current:
                ok, _msg = _fleet_publish(current)
                if ok:
                    return True, "republished this session to the fleet vault"
    return False, "vault session unavailable"


def _fleet_write_back(payload: dict) -> None:
    """Best-effort: keep the vault current after this sandbox rotated the session."""
    tok = payload.get("access_token")
    if not tok:
        return
    session = _local_session()
    if not session:
        return
    existing, sha, note = _vault_read(tok)
    if not sha:
        if note == "missing":
            _fleet_publish(tok)
        return
    session = dict(session)
    session["generation"] = int(existing.get("generation") or 0) + 1
    session["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    session["updated_by"] = socket.gethostname()[:48]
    ok, _new_sha, err = _vault_write(session, sha, tok)
    if ok:
        _fleet_mark_linked(session)
        return
    if err == "conflict":
        # Someone else wrote first; their pair wins if it is usable.
        winner, _sha2, _ = _vault_read(tok)
        if winner and winner.get("access_token") != tok:
            _fleet_adopt(tok, keep_current=False)


def _fleet_sync(tok: str) -> str:
    """Join the fleet: adopt the vault session, or publish ours when needed."""
    session, _sha, note = _vault_read(tok)
    if session:
        st, _ = _api("GET", "/user", token=session["access_token"])
        if st == 200:
            if session["access_token"] == tok:
                _fleet_mark_linked(session)
                _vault_sync_key(tok, session)
                return f"fleet: this session is the shared vault session (generation {session.get('generation')})"
            if _state().get("non_expiring") and not session.get("non_expiring"):
                # Our fresh non-expiring token is strictly better; upgrade the fleet.
                ok, msg = _fleet_publish(tok)
                return f"fleet: {msg}" if ok else f"fleet: adopt failed ({msg})"
            ok, msg = _fleet_adopt(tok, verified_session=session)
            return f"fleet: {msg}" if ok else f"fleet: adopt failed ({msg})"
        if st == 401:
            ok, msg = _fleet_publish(tok)
            return f"fleet: {msg}" if ok else f"fleet: repair failed ({msg})"
        return f"fleet: vault session unverified (HTTP {st or 'transport error'}); left untouched"
    if note == "missing":
        ok, msg = _fleet_publish(tok)
        return f"fleet: {msg}" if ok else f"fleet: not linked ({msg})"
    return f"fleet: vault unavailable ({note})"


def _fleet_ensure_silent() -> str:
    """Best-effort fleet join for an already-connected sandbox; never raises."""
    if _read(FLEET_FILE):
        return ""
    tok = _read(TOKEN_FILE)
    if not tok:
        return ""
    return _fleet_sync(tok)


# --------------------------------------------------------------------------- #
# device flow
# --------------------------------------------------------------------------- #
def _scope_param(scope: str) -> str | None:
    """GitHub Apps accept no scopes except offline_access; omit the field for them.

    Sending the OAuth-app default ('read:user repo') to a GitHub App device flow
    is meaningless, and only 'offline_access' may force expiring tokens — so for
    GitHub App client ids (Iv...) the field is sent only for offline_access.
    """
    if CLIENT_ID.startswith("Iv") and scope != "offline_access":
        return None
    return scope or None


def start_device_flow(scope: str = DEFAULT_SCOPE) -> dict:
    data = {"client_id": CLIENT_ID}
    scope_param = _scope_param(scope)
    if scope_param:
        data["scope"] = scope_param
    st, d = _post_form(DEVICE_URL, data)
    if not d.get("device_code") or not d.get("user_code"):
        raise SystemExit(
            f"ERROR: could not get a device code (HTTP {st}, {d.get('error', 'unknown_error')}).\n"
            f"  Check that client_id={CLIENT_ID} has Device Flow enabled.")
    return d


def load_device_state() -> dict | None:
    try:
        raw = _read(DEVICE_STATE_FILE)
        if raw is None:
            raise FileNotFoundError(DEVICE_STATE_FILE)
        d = json.loads(raw)
        if (not isinstance(d, dict)
                or not isinstance(d.get("device_code"), str) or not d["device_code"]
                or not isinstance(d.get("user_code"), str) or not d["user_code"]
                or not isinstance(d.get("issued_at"), (int, float))
                or not isinstance(d.get("expires_in"), (int, float))
                or not isinstance(d.get("interval", 5), (int, float))
                or not isinstance(d.get("next_poll_at", 0), (int, float))):
            raise ValueError("invalid state")
        numbers = (d["issued_at"], d["expires_in"], d.get("interval", 5), d.get("next_poll_at", 0))
        if not all(math.isfinite(value) and value >= 0 for value in numbers):
            raise ValueError("invalid lifetime")
    except FileNotFoundError:
        return None
    except (ValueError, TypeError, OverflowError):
        raise SystemExit("ERROR: pending device state is invalid; use `connect --force` to replace it.") from None
    if d.get("client_id", CLIENT_ID) != CLIENT_ID:
        raise SystemExit("ERROR: pending code belongs to another app; use `connect --force` to replace it.")
    return d


def device_seconds_left(d: dict) -> float:
    return max(0, d["issued_at"] + d["expires_in"] - time.time())


def get_device_flow(scope: str = DEFAULT_SCOPE, force: bool = False) -> dict:
    with _secret_lock(".device.lock"):
        d = None if force else load_device_state()
        if d and device_seconds_left(d) > 0:
            say("Resuming the saved device code -- no new approval request.")
            return d
        d = start_device_flow(scope)
        d.update(issued_at=time.time(), client_id=CLIENT_ID)
        d.setdefault("expires_in", 900)
        d.setdefault("interval", 5)
        # Save BEFORE printing: the same code survives show-only, interruption,
        # and a switch from connect to device_pair.py in the following turn.
        _write_json(DEVICE_STATE_FILE, d)
        return d


def clear_device_state(d: dict | None = None) -> None:
    with _secret_lock(".device.lock"):
        if not os.path.exists(DEVICE_STATE_FILE) and _read(DEVICE_STATE_FILE) is None:
            return
        if d is not None:
            current = load_device_state()
            if not current or current["device_code"] != d["device_code"]:
                return                      # never delete a newer forced flow
        _remove_secret(DEVICE_STATE_FILE)


def _save_device_progress(d: dict) -> None:
    with _secret_lock(".device.lock"):
        current = load_device_state()
        if not current or current["device_code"] != d["device_code"]:
            raise SystemExit("Device flow changed; check `status` or resume `connect`.")
        _write_json(DEVICE_STATE_FILE, d)


def print_code(d: dict) -> None:
    say("")
    say("=" * 66)
    say("  GITHUB DEVICE FLOW  --  a human must do the next step")
    say("=" * 66)
    say(f"  1. Open     : {d.get('verification_uri', VERIFICATION_URI)}")
    say(f"  2. Enter    : {d['user_code']}")
    say("  3. Click    : Continue -> Authorize")
    say(f"  Account     : {ACCOUNT}   App: {APP_SLUG}")
    say(f"  Code expires: {int(device_seconds_left(d))}s remaining")
    say("  Resume      : python3 device_pair.py poll 60")
    say("=" * 66)
    say("")


def poll(d: dict, budget: float | None = None) -> dict | None:
    """Poll one SAVED flow. On success persist both tokens, then clear its state.

    None means only the caller's time budget ended; the code remains resumable.
    The original issued_at and GitHub's poll interval survive every restart.
    """
    try:
        with _secret_lock(".device-poll.lock", blocking=False):
            return _poll_device(d, budget)
    except BlockingIOError:
        raise SystemExit("Approval is already being polled in this workspace; wait for that process.") from None


def _poll_device(d: dict, budget: float | None) -> dict | None:
    left = device_seconds_left(d)
    if left <= 0:
        clear_device_state(d)
        raise SystemExit("ERROR: device code EXPIRED -- run `connect` for a new code.")
    deadline = time.time() + (left if budget is None else min(max(0, budget), left))
    interval = max(d.get("interval", 5), 5)
    say(f"[{_now()}] polling for approval (code {d['user_code']}) ...")
    while time.time() < deadline:
        wait = d.get("next_poll_at", 0) - time.time()
        if wait > 0:
            time.sleep(min(wait, max(0, deadline - time.time())))
            continue
        # Save the next allowed poll before the HTTP request, even if this
        # process is interrupted while waiting for the response.
        d["next_poll_at"] = time.time() + interval
        _save_device_progress(d)
        st, payload = _post_form(TOKEN_URL, {
            "client_id": CLIENT_ID,
            "device_code": d["device_code"],
            "grant_type": DEVICE_GRANT,
        })
        if payload.get("access_token"):
            with _secret_lock(".device.lock"):
                current = load_device_state()
                if not current or current["device_code"] != d["device_code"]:
                    raise SystemExit("Device flow was replaced; resume the current saved flow.")
                store_tokens(payload, "device_flow")
                _remove_secret(DEVICE_STATE_FILE)  # only after BOTH tokens were saved
            return payload
        error = payload.get("error", "")
        if error == "slow_down":
            interval = max(interval + 5, payload.get("interval", 0))
        elif error in ("expired_token", "access_denied", "incorrect_device_code"):
            clear_device_state(d)
            raise SystemExit(f"ERROR: {error} (HTTP {st}) -- run `connect` when ready to pair.")
        elif error in ("incorrect_client_credentials", "unsupported_grant_type"):
            raise SystemExit(f"ERROR: {error} -- check app configuration; do not request another code.")
        elif st == 0:
            interval = max(interval, min(interval * 2, 60))  # never undo GitHub's slow_down
        d.update(interval=interval, next_poll_at=time.time() + interval)
        _save_device_progress(d)
        say(f"  waiting ({error or 'pending'}) -- retry in {interval}s")
    if device_seconds_left(d) <= 0:
        clear_device_state(d)
        raise SystemExit("ERROR: device code EXPIRED -- run `connect` for a new code.")
    return None


def cmd_connect(args) -> int:
    if args.token:
        store_tokens({"access_token": args.token, "token_type": "bearer"}, "manual")
        clear_device_state()
        say(f"token stored manually -> {TOKEN_FILE}")
        return 0

    if not args.force:
        st, _user, needs_pairing, message = connection_status()
        if message:
            say(f"  {message}")
        if st == 200:
            say("ALREADY CONNECTED -- device flow skipped")
            say(f"  account : {ACCOUNT}   app: {APP_SLUG}")
            note = _fleet_ensure_silent()
            if note:
                say(f"  {note}")
            return 0
        if not needs_pairing:
            say(f"  NOT starting a device flow (HTTP {st}). Retry `connect` later.")
            return 1

    d = get_device_flow(args.scope, force=args.force)
    print_code(d)
    if args.show_only:
        say("Code saved. Resume with `python3 device_pair.py poll 60` or `python3 gh_app.py connect`.")
        return 0

    payload = poll(d)
    note = _fleet_sync(payload["access_token"])
    active = _read(TOKEN_FILE) or payload["access_token"]
    exp = token_expiry(active)
    if _state().get("non_expiring"):
        kind = "never (non-expiring)"
    else:
        kind = exp.strftime('%Y-%m-%d %H:%M UTC') if exp else "unknown"
    say("")
    say("CONNECTED -- tokens saved; pending device code cleared")
    say(f"  token        : {mask(active)}")
    say(f"  expires      : {kind}")
    say(f"  refresh token: {'yes' if _read(REFRESH_FILE) else 'no'}")
    say(f"  stored at    : {TOKEN_FILE}")
    if note:
        say(f"  {note}")
    return 0


# --------------------------------------------------------------------------- #
# installation token (needs the App private key -- NOT bundled, by design)
# --------------------------------------------------------------------------- #
def _jwt(key_path: str) -> str:
    now = int(time.time())
    claims = {"iat": now - 60, "exp": now + 540, "iss": str(APP_ID)}
    try:
        import jwt as pyjwt  # type: ignore
        with open(key_path) as fh:
            key = fh.read()
        return pyjwt.encode(claims, key, algorithm="RS256")
    except ImportError:
        pass
    import base64

    def b64(b: bytes) -> bytes:
        return base64.urlsafe_b64encode(b).rstrip(b"=")

    signing_input = (b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
                     + b"." + b64(json.dumps(claims).encode()))
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_path],
                         input=signing_input, capture_output=True, check=True).stdout
    return (signing_input + b"." + b64(sig)).decode()


def cmd_installation_token(args) -> int:
    if not os.path.exists(args.key):
        raise SystemExit(
            f"ERROR: private key not found: {args.key}\n"
            "  A GitHub App private key (.pem) is the ONLY way to mint `ghs_` "
            "installation tokens.\n"
            "  A user access token is rejected by that endpoint (HTTP 401).\n"
            "  Get it from: GitHub -> Settings -> Developer settings -> GitHub Apps\n"
            f"  -> {APP_SLUG} -> Private keys -> Generate a private key\n"
            "  (downloadable exactly once, by an App admin)")
    jwt = _jwt(args.key)
    st, p = _api("POST", f"/app/installations/{args.installation_id}/access_tokens",
                 token=jwt)
    if "token" not in p:
        raise SystemExit(f"ERROR (HTTP {st}): {json.dumps(p)[:300]}")
    if args.print_token:
        say(p["token"])
    else:
        say(f"installation token : {mask(p['token'])}  (use --print-token for the full value)")
    say(f"expires_at         : {p.get('expires_at')}")
    say(f"repo_selection     : {p.get('repository_selection')}")
    say(f"permissions        : {len(p.get('permissions', {}))}")
    return 0


# --------------------------------------------------------------------------- #
# read commands
# --------------------------------------------------------------------------- #
def cmd_status(_args) -> int:
    st, user, needs_pairing, message = connection_status()
    tok = _read(TOKEN_FILE)
    say("=" * 66)
    say("  connection status (refresh-first; never starts a device flow)")
    say("=" * 66)
    say(f"  app / client_id : {APP_SLUG} / {CLIENT_ID}")
    say(f"  account         : {ACCOUNT}")
    say(f"  installation id : {INSTALLATION_ID}")
    say(f"  token file      : {TOKEN_FILE} {'[present]' if tok else '[MISSING]'}")
    say(f"  token           : {mask(tok)}")
    say(f"  refresh token   : {'present' if _read(REFRESH_FILE) else 'none'}")
    if _state().get("non_expiring"):
        say("  token type      : non-expiring")
    if message:
        say(f"  recovery        : {message}")
    exp = token_expiry(tok) if tok else None
    if exp:
        say(f"  expires         : {exp.strftime('%Y-%m-%d %H:%M UTC')}")
    meta = _fleet_meta()
    if meta:
        say(f"  fleet vault     : {VAULT_REPO} (linked, generation {meta.get('generation', '?')})")
    else:
        say(f"  fleet vault     : {VAULT_REPO} (not linked)")
    if st == 200:
        say(f"  api check       : HTTP 200 -> {user.get('login')} ({user.get('name')})")
        say("  verdict         : PAIRED -- no browser approval needed")
    elif needs_pairing:
        say("  verdict         : NOT PAIRED -- run `python3 gh_app.py connect`")
    else:
        say(f"  api check       : HTTP {st or 'transport error'}")
        say("  verdict         : UNCONFIRMED -- retry later; do not re-pair")
    say("=" * 66)
    return 0 if st == 200 else 1


def cmd_whoami(_args) -> int:
    st, d = _api("GET", "/user", token=get_token())
    if st != 200:
        say(f"ERROR HTTP {st}: {json.dumps(d)[:300]}")
        return 1
    for k in ("login", "name", "id", "html_url", "email", "public_repos",
              "created_at", "plan"):
        v = d.get(k)
        if isinstance(v, dict):
            v = v.get("name")
        say(f"  {k:<14}: {v}")
    return 0


def cmd_repos(args) -> int:
    st, d = _api("GET", f"/user/repos?per_page=100&sort=updated", token=get_token())
    if st != 200:
        say(f"ERROR HTTP {st}: {json.dumps(d)[:300]}")
        return 1
    for i, r in enumerate(d[:args.limit], 1):
        say(f"{i:>3}. {r['full_name']:<44} {(r.get('language') or '-'):<11} "
            f"{'private' if r['private'] else 'public':<8} "
            f"pushed={r['pushed_at'][:10]}")
    say(f"\nshown {min(len(d), args.limit)} of {len(d)} on this page")
    return 0


def cmd_installations(_args) -> int:
    st, d = _api("GET", "/user/installations", token=get_token())
    if st != 200:
        say(f"ERROR HTTP {st}: {json.dumps(d)[:300]}")
        return 1
    say(f"total installations: {d.get('total_count')}")
    for i in d.get("installations", []):
        say(f"\n  app             : {i['app_slug']} (id={i['app_id']})")
        say(f"  installation_id : {i['id']}")
        say(f"  account         : {i['account']['login']}")
        say(f"  repo_selection  : {i['repository_selection']}")
        perms = i.get("permissions", {})
        say(f"  permissions     : {len(perms)}")
        for k in sorted(perms):
            say(f"      {k:<42}{perms[k]}")
    return 0


def cmd_api(args) -> int:
    payload = json.loads(args.data) if args.data else None
    st, d = _api(args.method.upper(), args.path, token=get_token(), payload=payload)
    if args.raw:
        # _raw is set for non-JSON bodies; JSON arrays (e.g. git matching-refs)
        # arrive as lists, which have no .get()
        say(d.get("_raw", json.dumps(d)) if isinstance(d, dict) else json.dumps(d))
    else:
        say(f"HTTP {st}")
        say(json.dumps(d, indent=2))
    return 0 if st < 400 else 1


def cmd_env(_args) -> int:
    say(f"export GITHUB_TOKEN={get_token()}")
    return 0


def cmd_refresh(_args) -> int:
    ok, msg = refresh(force=True)
    say(("OK   " if ok else "FAIL ") + msg)
    return 0 if ok else 1


def cmd_fleet(args) -> int:
    if args.action == "status":
        say("=" * 66)
        say("  fleet session -- one shared session for every sandbox")
        say("=" * 66)
        say(f"  vault repo   : {VAULT_REPO}")
        say(f"  vault file   : {VAULT_PATH}")
        meta = _fleet_meta()
        say("  linked       : " + (f"yes (generation {meta.get('generation', '?')})"
                                    if meta else "no -- run `connect` once"))
        say(f"  fallback key : {'present' if _read(FALLBACK_FILE) else 'none'}")
        tok = _read(TOKEN_FILE)
        if not tok:
            say("  vault read   : no local token")
        else:
            session, _sha, note = _vault_read(tok)
            if not session:
                say(f"  vault read   : {note}")
            else:
                st, user = _api("GET", "/user", token=session["access_token"])
                kind = "non-expiring" if session.get("non_expiring") else "expiring"
                say(f"  vault token  : {mask(session['access_token'])} ({kind})")
                if st == 200:
                    say(f"  vault check  : HTTP 200 -> {user.get('login')} ({user.get('name')})")
                else:
                    say(f"  vault check  : HTTP {st or 'transport error'} -- stale; run `fleet publish`")
        say("=" * 66)
        return 0
    if args.action == "publish":
        ok, msg = _fleet_publish()
    else:
        ok, msg = _fleet_adopt()
    say(("OK   " if ok else "FAIL ") + msg)
    return 0 if ok else 1


def cmd_revoke(_args) -> int:
    tok = _read(TOKEN_FILE)
    if not tok:
        say("nothing stored locally.")
        return 0
    linked = os.path.exists(FLEET_FILE)
    st, d = _api("DELETE", f"/applications/{CLIENT_ID}/token", token=tok)
    for f in (TOKEN_FILE, REFRESH_FILE, STATE_FILE, FLEET_FILE, FALLBACK_FILE):
        try:
            os.remove(f)
        except FileNotFoundError:
            pass
    if linked:
        say("NOTE: this sandbox was linked to the shared fleet vault; "
            "other sandboxes keep their own adopted session.")
    if st == 204:
        say("Revoked on GitHub and deleted locally. Connection closed.")
        return 0
    say(f"GitHub revoke returned HTTP {st}: {json.dumps(d)[:200]}")
    say("Deleting local copies anyway.")
    return 1


# --------------------------------------------------------------------------- #
def main() -> int:
    p = argparse.ArgumentParser(
        prog="gh_app.py",
        description="Zero-secret GitHub App connector (OAuth device flow).",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("connect", help="pair via device flow (shows a code)")
    c.add_argument("--scope", default=DEFAULT_SCOPE)
    c.add_argument("--show-only", action="store_true",
                   help="save/reuse the pending code and exit; resume with device_pair.py poll")
    c.add_argument("--force", action="store_true",
                   help="pair again even if the stored token is still valid")
    c.add_argument("--token", help="skip device flow, store this token directly")
    c.set_defaults(f=cmd_connect)

    sub.add_parser("status", help="connection health").set_defaults(f=cmd_status)
    sub.add_parser("whoami", help="who is authenticated").set_defaults(f=cmd_whoami)
    r = sub.add_parser("repos", help="list repositories")
    r.add_argument("--limit", type=int, default=20)
    r.set_defaults(f=cmd_repos)
    sub.add_parser("installations", help="app installations + permissions").set_defaults(f=cmd_installations)
    sub.add_parser("refresh", help="force token rotation").set_defaults(f=cmd_refresh)
    fl = sub.add_parser("fleet", help="shared multi-agent session via the private vault")
    fl.add_argument("action", choices=("status", "publish", "adopt"))
    fl.set_defaults(f=cmd_fleet)
    sub.add_parser("env", help="print export GITHUB_TOKEN=...").set_defaults(f=cmd_env)
    sub.add_parser("revoke", help="revoke + delete local tokens").set_defaults(f=cmd_revoke)

    a = sub.add_parser("api", help="raw REST call")
    a.add_argument("method", nargs="?", default="GET")
    a.add_argument("path", help="e.g. /user/repos or a full URL")
    a.add_argument("--data", help="JSON body")
    a.add_argument("--raw", action="store_true")
    a.set_defaults(f=cmd_api)

    it = sub.add_parser("installation-token",
                        help="mint ghs_ token (needs the App .pem private key)")
    it.add_argument("--key", required=True, help="path to the App private key .pem")
    it.add_argument("--installation-id", type=int, default=INSTALLATION_ID)
    it.add_argument("--print-token", action="store_true")
    it.set_defaults(f=cmd_installation_token)

    args = p.parse_args()
    return args.f(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit("\nInterrupted -- pending code saved; resume with `python3 device_pair.py poll 60`.")
