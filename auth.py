"""Shared authentication, role checks, CSRF and 30-minute inactivity expiry."""
import hmac
import secrets
import time
from functools import wraps

from flask import abort, current_app, redirect, request, session, url_for
from db import query

# ByteBites runs as a single Flask development server. This process-local
# epoch invalidates every old session on server restart; status changes revoke
# existing sessions within the running process. No schema change is needed.
_INSTANCE_ID = secrets.token_hex(16)
_REVOKED_AFTER = {}


def password_fingerprint(password_hash):
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode("utf-8")
    return hmac.new(key, password_hash.encode("utf-8"), "sha256").hexdigest()


def session_credentials(user):
    return dict(instance_id=_INSTANCE_ID, issued_at=time.time(),
                password_fingerprint=password_fingerprint(user["password_hash"]))


def revoke_user_sessions(user_id):
    _REVOKED_AFTER[user_id] = time.time()


def validate_session():
    if request.endpoint == "static" or not session.get("user_id"):
        return
    now = time.time()
    if now - session.get("last_activity", 0) >= 1800:
        session.clear()
        return
    user = query("SELECT role,status,password_hash,full_name FROM users WHERE user_id=%s",
                 (session["user_id"],), one=True)
    if (not user or user["status"] != "active" or user["role"] != session.get("role")
            or session.get("instance_id") != _INSTANCE_ID
            or session.get("issued_at", 0) <= _REVOKED_AFTER.get(session["user_id"], 0)
            or not hmac.compare_digest(password_fingerprint(user["password_hash"]), session.get("password_fingerprint", ""))):
        session.clear()
        return
    session["last_activity"] = now
    session["name"] = user["full_name"]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("auth.login"))
            if session.get("role") not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(16)
        session["_csrf_token"] = token
    return token


def check_csrf():
    expected = session.get("_csrf_token", "")
    sent = request.form.get("csrf_token", "")
    if not expected or not sent or not hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8")):
        abort(403)
