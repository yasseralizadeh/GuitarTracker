"""Sign-in: Google (the same sign-in app OwnPlate uses) or an emailed link.

The session is a signed cookie carrying only the user id, scoped to the
app's folder. The OAuth state rides in its own short signed cookie, so a
restart between leaving for Google and coming back loses nothing.
"""
from __future__ import annotations

import hashlib
import html
import logging
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.config import PREFIX, get_settings
from server.db import LoginLink, User, aware, get_db, utcnow

logger = logging.getLogger("guitartracker.auth")
router = APIRouter(prefix=PREFIX + "/api/auth")

SESSION_COOKIE = "gt_session"
STATE_COOKIE = "gt_oauth"
SESSION_MAX_AGE = 60 * 24 * 3600
LINK_MINUTES = 20
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


def _signer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt=salt)


# ---- the session --------------------------------------------------------------

def set_session(response, user: User) -> None:
    s = get_settings()
    response.set_cookie(SESSION_COOKIE, _signer("gt-session").dumps({"uid": user.id}),
                        max_age=SESSION_MAX_AGE, httponly=True, secure=s.secure_cookies,
                        samesite="lax", path=PREFIX)


def clear_session(response) -> None:
    response.delete_cookie(SESSION_COOKIE, path=PREFIX)


def user_or_none(request: Request, db: Session) -> User | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    try:
        uid = _signer("gt-session").loads(raw, max_age=SESSION_MAX_AGE).get("uid")
    except BadSignature:
        return None
    return db.get(User, uid) if uid else None


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = user_or_none(request, db)
    if user is None:
        raise HTTPException(401, "Sign in first.")
    return user


def is_owner(user: User) -> bool:
    return user.email.lower() in get_settings().owner_emails


def safe_next(value: str | None) -> str:
    """Only places inside the app; never another site."""
    if value and value.startswith(PREFIX + "/") and "//" not in value[1:] and "\\" not in value:
        return value
    return PREFIX + "/"


def find_or_create(db: Session, email: str, name: str = "", google_sub: str | None = None) -> User:
    email = email.strip().lower()
    user = None
    if google_sub:
        user = db.scalar(select(User).where(User.google_sub == google_sub))
    if user is None:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        now = utcnow()
        user = User(email=email, name=name, created_at=now,
                    trial_ends_at=now + timedelta(days=get_settings().trial_days))
        db.add(user)
        logger.info("auth: new account")
    if google_sub and not user.google_sub:
        user.google_sub = google_sub
    if name and not user.name:
        user.name = name
    user.last_login_at = utcnow()
    db.commit()
    return user


# ---- Google -------------------------------------------------------------------

def _google_redirect() -> str:
    return get_settings().base_url + "/api/auth/google/callback"


@router.get("/google")
async def google_start(next: str | None = None):
    s = get_settings()
    if not s.google_client_id:
        raise HTTPException(503, "Google sign-in is not configured yet.")
    state = secrets.token_urlsafe(24)
    url = GOOGLE_AUTH + "?" + urlencode({
        "client_id": s.google_client_id, "redirect_uri": _google_redirect(),
        "response_type": "code", "scope": "openid email profile",
        "state": state, "prompt": "select_account",
    })
    resp = RedirectResponse(url, status_code=302)
    resp.set_cookie(STATE_COOKIE, _signer("gt-oauth").dumps({"s": state, "n": safe_next(next)}),
                    max_age=600, httponly=True, secure=s.secure_cookies, samesite="lax",
                    path=PREFIX + "/api/auth")
    return resp


@router.get("/google/callback")
async def google_callback(request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    back = PREFIX + "/"
    try:
        saved = _signer("gt-oauth").loads(request.cookies.get(STATE_COOKIE, ""), max_age=600)
    except BadSignature:
        saved = None
    if request.query_params.get("error") or not saved or saved.get("s") != request.query_params.get("state"):
        return RedirectResponse(back + "?signin=failed", status_code=302)
    code = request.query_params.get("code", "")
    async with httpx.AsyncClient(timeout=20) as client:
        tok = await client.post(GOOGLE_TOKEN, data={
            "code": code, "client_id": s.google_client_id, "client_secret": s.google_client_secret,
            "redirect_uri": _google_redirect(), "grant_type": "authorization_code"})
        if tok.status_code != 200:
            logger.warning("google token exchange %s: %s", tok.status_code, tok.text[:200])
            return RedirectResponse(back + "?signin=failed", status_code=302)
        info = await client.get(GOOGLE_USERINFO, headers={
            "Authorization": "Bearer " + tok.json().get("access_token", "")})
    if info.status_code != 200:
        return RedirectResponse(back + "?signin=failed", status_code=302)
    data = info.json()
    if not data.get("email") or not data.get("email_verified", False):
        return RedirectResponse(back + "?signin=failed", status_code=302)
    user = find_or_create(db, data["email"], data.get("name", ""), data.get("sub"))
    resp = RedirectResponse(saved.get("n") or back, status_code=302)
    resp.delete_cookie(STATE_COOKIE, path=PREFIX + "/api/auth")
    set_session(resp, user)
    return resp


# ---- emailed links ------------------------------------------------------------

class EmailIn(BaseModel):
    email: str
    next: str | None = None


_ip_hits: dict[str, deque] = defaultdict(deque)


def _too_many_from(ip: str, limit: int = 20, window: int = 3600) -> bool:
    q, now = _ip_hits[ip], time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def send_mail(to: str, subject: str, text: str) -> bool:
    s = get_settings()
    if not (s.resend_api_key and s.mail_from):
        logger.error("mail not configured (RESEND_API_KEY / MAIL_FROM)")
        return False
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post("https://api.resend.com/emails",
                                  headers={"Authorization": f"Bearer {s.resend_api_key}"},
                                  json={"from": s.mail_from, "to": [to], "subject": subject, "text": text})
    except Exception as e:  # noqa: BLE001
        logger.error("mail transport failed: %s", e)
        return False
    if r.status_code >= 300:
        logger.error("mail refused %s: %s", r.status_code, r.text[:200])
        return False
    return True


@router.post("/email")
async def email_start(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    """Always answers the same way, so nobody can test which emails have accounts."""
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 320 or " " in email:
        raise HTTPException(422, "That does not look like an email address.")
    ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
          or (request.client.host if request.client else "?"))
    hour_ago = utcnow() - timedelta(hours=1)
    recent = db.scalar(select(func.count()).select_from(LoginLink).where(
        LoginLink.email == email, LoginLink.created_at > hour_ago)) or 0
    if recent >= 5 or _too_many_from(ip):
        return {"sent": True}
    token = secrets.token_urlsafe(32)
    db.add(LoginLink(token_hash=_hash(token), email=email, next=safe_next(body.next),
                     expires_at=utcnow() + timedelta(minutes=LINK_MINUTES)))
    db.commit()
    link = get_settings().base_url + "/api/auth/email/verify?" + urlencode({"token": token})
    await send_mail(email, "Your GuitarTracker sign-in link",
                    f"Open this link to sign in to GuitarTracker:\n\n{link}\n\n"
                    f"It works once, for {LINK_MINUTES} minutes. If you did not ask for it, "
                    "ignore this email.\n\nAffectionate Alien Intelligence\n")
    return {"sent": True}


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><body style='background:#0d0d0f;color:#eee;"
        "font:17px system-ui;display:grid;place-items:center;min-height:90vh;text-align:center'>"
        f"<div>{body}</div>", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.get("/email/verify")
async def email_confirm_page(token: str = ""):
    """A page with a button, not the sign-in itself: mail scanners open
    links on their own, and that must not use up the person's link."""
    t = html.escape(token, quote=True)
    return _page("Sign in to GuitarTracker",
                 "<h1 style='font-weight:500'>GuitarTracker</h1>"
                 f"<form method=post><input type=hidden name=token value='{t}'>"
                 "<button style='font:inherit;padding:12px 26px;border-radius:24px;border:0;"
                 "background:#e6c18e;color:#111;cursor:pointer'>Sign in</button></form>")


@router.post("/email/verify")
async def email_confirm(request: Request, db: Session = Depends(get_db)):
    form = (await request.body()).decode(errors="ignore")
    from urllib.parse import parse_qs
    token = (parse_qs(form).get("token") or [""])[0]
    link = db.get(LoginLink, _hash(token)) if token else None
    if link is None or link.used_at is not None or aware(link.expires_at) < utcnow():
        return _page("Link expired", "<p>This sign-in link has expired or was already used.</p>"
                     f"<p><a style='color:#e6c18e' href='{PREFIX}/'>Back to GuitarTracker</a></p>")
    link.used_at = utcnow()
    db.commit()
    user = find_or_create(db, link.email)
    resp = RedirectResponse(safe_next(link.next), status_code=303)
    set_session(resp, user)
    return resp


@router.post("/logout")
async def logout():
    from fastapi.responses import JSONResponse
    resp = JSONResponse({"ok": True})
    clear_session(resp)
    return resp
