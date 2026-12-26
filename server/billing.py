"""Paying: $9.99 a month after a 14-day trial, through Stripe.

The Stripe account is the company's, shared with OwnPlate. Every object
made here carries metadata product=guitartracker, so the books can tell
the apps apart, and the webhook ignores anything that is not ours.
The checkout redirect is never proof of payment; only a signed webhook
event changes who has paid.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from server.auth import current_user, is_owner
from server.config import PREFIX, PRODUCT, get_settings
from server.db import StripeEvent, User, aware, get_db, utcnow

logger = logging.getLogger("guitartracker.billing")
router = APIRouter(prefix=PREFIX + "/api/billing")
STRIPE = "https://api.stripe.com/v1"


class StripeError(Exception):
    pass


# ---- who may use the app --------------------------------------------------------

def access(user: User, now: datetime | None = None) -> dict:
    """Allowed while the trial runs, while a subscription is active, or for
    a week after a failed payment. The owner, and anyone the owner marks
    comp, never pays."""
    s = get_settings()
    now = now or utcnow()
    trial_end = aware(user.trial_ends_at)
    period_end = aware(user.current_period_end)
    past_due = aware(user.past_due_since)
    if is_owner(user):
        reason = "owner"
    elif user.comp:
        reason = "comp"
    elif user.sub_status in ("active", "trialing") and (period_end is None or period_end > now - timedelta(days=1)):
        reason = "subscription"
    elif user.sub_status == "past_due" and past_due and now - past_due < timedelta(days=s.grace_days):
        reason = "grace"
    elif trial_end and trial_end > now:
        reason = "trial"
    else:
        reason = "ended"
    return {
        "allowed": reason != "ended",
        "reason": reason,
        "trial_ends_at": trial_end.isoformat() if trial_end else None,
        "subscription_status": user.sub_status,
        "current_period_end": period_end.isoformat() if period_end else None,
        "can_manage": bool(user.stripe_customer_id),
        "price": "$9.99 a month",
    }


def paying_user(user: User = Depends(current_user)) -> User:
    """The gate on practice data. 402 tells the app to show Subscribe;
    the data itself stays saved."""
    if not access(user)["allowed"]:
        raise HTTPException(402, "Your trial has ended. Subscribe to keep practising.")
    return user


# ---- Stripe calls ---------------------------------------------------------------

async def _stripe(method: str, path: str, form: dict | None = None) -> dict:
    key = get_settings().stripe_secret_key
    if not key:
        raise StripeError("Payments are not configured yet.")
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.request(method, STRIPE + path, auth=(key, ""), data=form)
    if r.status_code != 200:
        logger.warning("stripe %s %s -> %s: %s", method, path, r.status_code, r.text[:300])
        raise StripeError(f"Stripe said {r.status_code}")
    return r.json()


def checkout_form(user: User, now: datetime | None = None) -> dict:
    """Separate from the POST so a test can read exactly what Stripe is told."""
    s = get_settings()
    if not s.stripe_price_monthly:
        raise StripeError("No price configured.")
    now = now or utcnow()
    form = {
        "mode": "subscription",
        "line_items[0][price]": s.stripe_price_monthly,
        "line_items[0][quantity]": "1",
        "success_url": s.base_url + "/?paid=1",
        "cancel_url": s.base_url + "/?subscribe=cancelled",
        "client_reference_id": user.id,
        "metadata[product]": PRODUCT,
        "metadata[user_id]": user.id,
        "subscription_data[metadata][product]": PRODUCT,
        "subscription_data[metadata][user_id]": user.id,
        "subscription_data[description]": "GuitarTracker",
    }
    if user.stripe_customer_id:
        form["customer"] = user.stripe_customer_id
    else:
        form["customer_email"] = user.email
    # Subscribing early does not cost trial days: the first charge waits
    # for the trial's end. Stripe needs that end at least 48 hours away.
    trial_end = aware(user.trial_ends_at)
    if trial_end and trial_end - now > timedelta(hours=49):
        form["subscription_data[trial_end]"] = str(int(trial_end.timestamp()))
    return form


@router.get("/status")
async def status(user: User = Depends(current_user)):
    return access(user)


@router.post("/checkout")
async def checkout(user: User = Depends(current_user)):
    if user.sub_status in ("active", "trialing", "past_due"):
        raise HTTPException(409, "You already have a subscription. Use Manage subscription.")
    try:
        session = await _stripe("POST", "/checkout/sessions", checkout_form(user))
    except StripeError as e:
        raise HTTPException(503, str(e))
    return {"url": session["url"]}


@router.post("/portal")
async def portal(user: User = Depends(current_user)):
    if not user.stripe_customer_id:
        raise HTTPException(404, "No subscription to manage yet.")
    try:
        session = await _stripe("POST", "/billing_portal/sessions", {
            "customer": user.stripe_customer_id, "return_url": get_settings().base_url + "/"})
    except StripeError as e:
        raise HTTPException(503, str(e))
    return {"url": session["url"]}


async def cancel_subscription_now(user: User) -> None:
    if user.stripe_subscription_id and user.sub_status not in (None, "canceled", "incomplete_expired"):
        await _stripe("DELETE", f"/subscriptions/{user.stripe_subscription_id}")


# ---- the webhook ----------------------------------------------------------------

def verify(payload: bytes, header: str, tolerance: int = 300) -> bool:
    secret = get_settings().stripe_webhook_secret
    if not secret or not header:
        return False
    parts: dict[str, list[str]] = {}
    for p in header.split(","):
        if "=" in p:
            k, v = p.split("=", 1)
            parts.setdefault(k.strip(), []).append(v.strip())
    ts = (parts.get("t") or [""])[0]
    try:
        if abs(time.time() - int(ts)) > tolerance:
            return False
    except ValueError:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, v) for v in parts.get("v1", []))


def _period_end(sub: dict) -> datetime | None:
    # Newer Stripe API versions keep this on each item, not the subscription.
    raw = sub.get("current_period_end")
    if not raw:
        ends = [it.get("current_period_end") for it in ((sub.get("items") or {}).get("data") or [])
                if it.get("current_period_end")]
        raw = max(ends) if ends else None
    return datetime.fromtimestamp(int(raw), tz=timezone.utc) if raw else None


def _ours(obj: dict) -> bool:
    return (obj.get("metadata") or {}).get("product") == PRODUCT


def apply_subscription(db: Session, user: User, sub: dict, deleted: bool = False) -> None:
    user.stripe_subscription_id = sub.get("id") or user.stripe_subscription_id
    if sub.get("customer"):
        user.stripe_customer_id = sub["customer"]
    status = "canceled" if deleted else str(sub.get("status") or "")
    user.sub_status = status or user.sub_status
    user.current_period_end = _period_end(sub) or user.current_period_end
    if status == "past_due":
        user.past_due_since = user.past_due_since or utcnow()
    elif status in ("active", "trialing", "canceled"):
        user.past_due_since = None


@router.post("/webhook")
async def webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.body()
    if not verify(payload, request.headers.get("stripe-signature", "")):
        raise HTTPException(400, "Bad signature")
    event = json.loads(payload)
    kind, obj = event.get("type", ""), (event.get("data") or {}).get("object") or {}
    # A test event must never touch live accounts, nor the other way round.
    if "livemode" in event and bool(event["livemode"]) != get_settings().stripe_live:
        return {"ok": True, "ignored": "mode mismatch"}
    if event.get("id") and db.get(StripeEvent, event["id"]):
        return {"ok": True, "ignored": "already handled"}

    handled = False
    if kind == "checkout.session.completed" and _ours(obj):
        user = db.get(User, (obj.get("metadata") or {}).get("user_id") or obj.get("client_reference_id") or "")
        if user is not None:
            user.stripe_customer_id = obj.get("customer") or user.stripe_customer_id
            if obj.get("subscription"):
                try:
                    apply_subscription(db, user, await _stripe("GET", f"/subscriptions/{obj['subscription']}"))
                except StripeError:
                    # The subscription events that follow fill this in either way.
                    user.stripe_subscription_id = obj["subscription"]
                    user.sub_status = user.sub_status or "active"
            handled = True
    elif kind.startswith("customer.subscription.") and kind.rsplit(".", 1)[-1] in ("created", "updated", "deleted"):
        user = None
        if _ours(obj):
            user = db.get(User, (obj.get("metadata") or {}).get("user_id") or "")
        if user is None and obj.get("id"):
            user = db.scalar(select(User).where(User.stripe_subscription_id == obj["id"]))
        if user is not None:
            apply_subscription(db, user, obj, deleted=kind.endswith("deleted"))
            handled = True
    elif kind in ("invoice.payment_failed", "invoice.paid"):
        sub_id = obj.get("subscription") or ((obj.get("parent") or {}).get("subscription_details") or {}).get("subscription")
        user = db.scalar(select(User).where(User.stripe_subscription_id == sub_id)) if sub_id else None
        if user is not None:
            if kind == "invoice.payment_failed":
                user.sub_status = "past_due"
                user.past_due_since = user.past_due_since or utcnow()
            else:
                user.past_due_since = None
                if user.sub_status == "past_due":
                    user.sub_status = "active"
            handled = True

    if event.get("id"):
        db.add(StripeEvent(id=event["id"]))
    db.commit()
    return {"ok": True} if handled else {"ok": True, "ignored": kind}
