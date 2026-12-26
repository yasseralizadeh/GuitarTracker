"""Each person's practice data: entries, settings, sheets.

Built for an app that works offline and syncs later:
- the app makes each item's id (client_id), so a queued write can be
  sent twice and lands once;
- each write carries the time the app made the change (updated_at), and
  an older change never overwrites a newer one (the reply says stale);
- deletions are kept as tombstones, so other devices learn of them;
- GET ...?since=<server time> returns only what changed since then.

Every query is filtered by the signed-in person's id.
"""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from server.auth import clear_session, current_user, is_owner
from server.billing import StripeError, access, cancel_subscription_now, paying_user
from server.config import PREFIX, get_settings
from server.db import Entry, Setting, Sheet, SheetFile, User, aware, get_db, utcnow

router = APIRouter(prefix=PREFIX + "/api")
MAX_JSON = 512 * 1024
ID = r"^[A-Za-z0-9._:-]{1,64}$"


def _size_ok(value) -> None:
    if len(json.dumps(value, separators=(",", ":"))) > MAX_JSON:
        raise HTTPException(413, "Too large.")


def _iso(dt: datetime | None) -> str | None:
    return aware(dt).isoformat() if dt else None


def _since(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return aware(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        raise HTTPException(422, "since must be an ISO time from an earlier reply")


def _stale(existing_at: datetime | None, incoming: datetime | None) -> bool:
    return bool(existing_at and incoming and aware(incoming) < aware(existing_at))


# ---- who am I -----------------------------------------------------------------

@router.get("/me")
async def me(user: User = Depends(current_user)):
    return {"user": {"id": user.id, "email": user.email, "name": user.name, "is_owner": is_owner(user),
                     "created_at": _iso(user.created_at)},
            "access": access(user), "server_time": utcnow().isoformat()}


# ---- entries ------------------------------------------------------------------

class EntryIn(BaseModel):
    data: dict
    updated_at: datetime | None = None


def _entry_out(e: Entry) -> dict:
    return {"id": e.client_id, "data": None if e.deleted else e.data, "deleted": e.deleted,
            "updated_at": _iso(e.client_updated_at), "server_updated_at": _iso(e.updated_at)}


@router.get("/entries")
async def list_entries(since: str | None = None, user: User = Depends(paying_user), db: Session = Depends(get_db)):
    now = utcnow()
    q = select(Entry).where(Entry.user_id == user.id)
    if (t := _since(since)) is not None:
        q = q.where(Entry.updated_at > t)
    else:
        q = q.where(Entry.deleted.is_(False))
    return {"entries": [_entry_out(e) for e in db.scalars(q.order_by(Entry.updated_at))],
            "server_time": now.isoformat()}


def _put_entry(db: Session, user: User, client_id: str, body: EntryIn) -> dict:
    _size_ok(body.data)
    e = db.get(Entry, (user.id, client_id))
    if e is not None and _stale(e.client_updated_at, body.updated_at):
        return {**_entry_out(e), "stale": True}
    if e is None:
        e = Entry(user_id=user.id, client_id=client_id)
        db.add(e)
    e.data, e.deleted = body.data, False
    e.client_updated_at = body.updated_at or utcnow()
    e.updated_at = utcnow()
    return _entry_out(e)


@router.put("/entries/{client_id}")
async def put_entry(body: EntryIn, client_id: str = Path(pattern=ID), user: User = Depends(paying_user),
                    db: Session = Depends(get_db)):
    out = _put_entry(db, user, client_id, body)
    db.commit()
    return out


class BulkIn(BaseModel):
    entries: dict[str, EntryIn]


@router.post("/entries/bulk")
async def bulk_entries(body: BulkIn, user: User = Depends(paying_user), db: Session = Depends(get_db)):
    """Many at once: the offline queue catching up, or the one-time move
    of the owner's GitHub log. Up to 2000 per call."""
    if len(body.entries) > 2000:
        raise HTTPException(413, "At most 2000 entries per call.")
    import re
    out = {}
    for cid, e in body.entries.items():
        if not re.match(ID, cid):
            raise HTTPException(422, f"Bad id: {cid[:70]}")
        out[cid] = _put_entry(db, user, cid, e)
    db.commit()
    return {"saved": sum(1 for v in out.values() if not v.get("stale")),
            "stale": sum(1 for v in out.values() if v.get("stale")), "server_time": utcnow().isoformat()}


@router.delete("/entries/{client_id}")
async def delete_entry(client_id: str = Path(pattern=ID), updated_at: datetime | None = None, user: User = Depends(paying_user),
                       db: Session = Depends(get_db)):
    e = db.get(Entry, (user.id, client_id))
    if e is None:
        e = Entry(user_id=user.id, client_id=client_id)
        db.add(e)
    elif _stale(e.client_updated_at, updated_at):
        return {**_entry_out(e), "stale": True}
    e.data, e.deleted = None, True
    e.client_updated_at, e.updated_at = updated_at or utcnow(), utcnow()
    db.commit()
    return _entry_out(e)


# ---- settings -----------------------------------------------------------------

class SettingIn(BaseModel):
    value: dict | list | str | int | float | bool | None
    updated_at: datetime | None = None


@router.get("/settings")
async def get_settings_(user: User = Depends(paying_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Setting).where(Setting.user_id == user.id))
    return {"settings": {r.key: {"value": r.value, "updated_at": _iso(r.client_updated_at)} for r in rows}}


@router.put("/settings/{key}")
async def put_setting(key: str, body: SettingIn, user: User = Depends(paying_user), db: Session = Depends(get_db)):
    import re
    if not re.match(r"^[A-Za-z0-9._:-]{1,100}$", key):
        raise HTTPException(422, "Bad key.")
    _size_ok(body.value)
    r = db.get(Setting, (user.id, key))
    if r is not None and _stale(r.client_updated_at, body.updated_at):
        return {"key": key, "value": r.value, "updated_at": _iso(r.client_updated_at), "stale": True}
    if r is None:
        r = Setting(user_id=user.id, key=key)
        db.add(r)
    r.value, r.client_updated_at, r.updated_at = body.value, body.updated_at or utcnow(), utcnow()
    db.commit()
    return {"key": key, "value": r.value, "updated_at": _iso(r.client_updated_at)}


# ---- sheets -------------------------------------------------------------------

class SheetIn(BaseModel):
    name: str = Field(default="", max_length=300)
    data: dict | None = None
    updated_at: datetime | None = None


def _sheet_out(s: Sheet) -> dict:
    return {"id": s.client_id, "name": s.name, "data": None if s.deleted else s.data, "deleted": s.deleted,
            "file_type": s.file_type, "file_size": s.file_size,
            "file_url": f"{PREFIX}/api/sheets/{s.client_id}/file" if s.file_size and not s.deleted else None,
            "updated_at": _iso(s.client_updated_at), "server_updated_at": _iso(s.updated_at)}


@router.get("/sheets")
async def list_sheets(since: str | None = None, user: User = Depends(paying_user), db: Session = Depends(get_db)):
    now = utcnow()
    q = select(Sheet).where(Sheet.user_id == user.id)
    q = q.where(Sheet.updated_at > t) if (t := _since(since)) is not None else q.where(Sheet.deleted.is_(False))
    return {"sheets": [_sheet_out(s) for s in db.scalars(q.order_by(Sheet.updated_at))], "server_time": now.isoformat()}


@router.put("/sheets/{client_id}")
async def put_sheet(body: SheetIn, client_id: str = Path(pattern=ID), user: User = Depends(paying_user),
                    db: Session = Depends(get_db)):
    if body.data is not None:
        _size_ok(body.data)
    s = db.get(Sheet, (user.id, client_id))
    if s is not None and _stale(s.client_updated_at, body.updated_at):
        return {**_sheet_out(s), "stale": True}
    if s is None:
        s = Sheet(user_id=user.id, client_id=client_id)
        db.add(s)
    s.name, s.data, s.deleted = body.name, body.data, False
    s.client_updated_at, s.updated_at = body.updated_at or utcnow(), utcnow()
    db.commit()
    return _sheet_out(s)


ALLOWED_FILES = {"application/pdf", "image/png", "image/jpeg", "image/webp", "image/heic"}


@router.put("/sheets/{client_id}/file")
async def put_sheet_file(request: Request, client_id: str = Path(pattern=ID), user: User = Depends(paying_user),
                         db: Session = Depends(get_db)):
    """The sheet's PDF or picture, as the raw request body."""
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in ALLOWED_FILES:
        raise HTTPException(415, "Send a PDF or an image.")
    limit = get_settings().max_sheet_bytes
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, "That file is too large.")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, "That file is too large.")
    if not body:
        raise HTTPException(422, "The file is empty.")
    s = db.get(Sheet, (user.id, client_id))
    if s is None:
        s = Sheet(user_id=user.id, client_id=client_id, client_updated_at=utcnow())
        db.add(s)
    f = db.get(SheetFile, (user.id, client_id))
    if f is None:
        db.add(SheetFile(user_id=user.id, client_id=client_id, content=body))
    else:
        f.content = body
    s.file_type, s.file_size, s.deleted, s.updated_at = ctype, len(body), False, utcnow()
    db.commit()
    return _sheet_out(s)


@router.get("/sheets/{client_id}/file")
async def get_sheet_file(client_id: str = Path(pattern=ID), user: User = Depends(paying_user), db: Session = Depends(get_db)):
    s, f = db.get(Sheet, (user.id, client_id)), db.get(SheetFile, (user.id, client_id))
    if s is None or f is None or s.deleted:
        raise HTTPException(404, "No such sheet.")
    return Response(f.content, media_type=s.file_type or "application/octet-stream",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                             "Content-Disposition": "inline"})


@router.delete("/sheets/{client_id}")
async def delete_sheet(client_id: str = Path(pattern=ID), updated_at: datetime | None = None, user: User = Depends(paying_user),
                       db: Session = Depends(get_db)):
    s = db.get(Sheet, (user.id, client_id))
    if s is None:
        s = Sheet(user_id=user.id, client_id=client_id)
        db.add(s)
    elif _stale(s.client_updated_at, updated_at):
        return {**_sheet_out(s), "stale": True}
    db.execute(delete(SheetFile).where(SheetFile.user_id == user.id, SheetFile.client_id == client_id))
    s.data, s.deleted, s.file_size, s.file_type = None, True, None, None
    s.client_updated_at, s.updated_at = updated_at or utcnow(), utcnow()
    db.commit()
    return _sheet_out(s)


# ---- the account ---------------------------------------------------------------

@router.get("/account/export")
async def export(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Everything kept about this person, as one JSON file. Works after
    the trial too: it is their data."""
    entries = db.scalars(select(Entry).where(Entry.user_id == user.id, Entry.deleted.is_(False)))
    settings = db.scalars(select(Setting).where(Setting.user_id == user.id))
    sheets = db.scalars(select(Sheet).where(Sheet.user_id == user.id, Sheet.deleted.is_(False)))
    body = {"exported_at": utcnow().isoformat(),
            "account": {"email": user.email, "name": user.name, "created_at": _iso(user.created_at)},
            "entries": [{"id": e.client_id, "data": e.data, "updated_at": _iso(e.client_updated_at)} for e in entries],
            "settings": {r.key: r.value for r in settings},
            "sheets": [{"id": s.client_id, "name": s.name, "data": s.data, "file_type": s.file_type} for s in sheets],
            "note": "Sheet files download one by one from /api/sheets/<id>/file. Recordings were never uploaded."}
    return JSONResponse(body, headers={"Content-Disposition": 'attachment; filename="guitartracker-export.json"'})


@router.delete("/account")
async def delete_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Cancels any subscription at once, then deletes the person and every
    row of theirs. Stripe keeps its own payment records, as the law requires."""
    try:
        await cancel_subscription_now(user)
    except StripeError:
        raise HTTPException(502, "Could not cancel the subscription with Stripe; nothing was deleted. Try again.")
    for model in (SheetFile, Sheet, Setting, Entry):
        db.execute(delete(model).where(model.user_id == user.id))
    db.delete(user)
    db.commit()
    resp = JSONResponse({"deleted": True})
    clear_session(resp)
    return resp
