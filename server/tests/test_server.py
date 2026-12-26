"""The server's promises, end to end through HTTP. Run from the repo root:
    pip install -r server/requirements-dev.txt && pytest -q server/tests
"""
import hashlib
import hmac
import json
import os
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

os.environ.update({
    "SESSION_SECRET": "test-secret", "OWNER_EMAILS": "owner@example.com",
    "STRIPE_SECRET_KEY": "sk_test_x", "STRIPE_PRICE_MONTHLY": "price_test_999",
    "STRIPE_WEBHOOK_SECRET": "whsec_test", "BASE_URL": "http://testserver/guitar-tracker",
})
os.environ.pop("GOOGLE_CLIENT_ID", None)

from server import auth, billing, db as dbm  # noqa: E402
from server.main import app  # noqa: E402

P = "/guitar-tracker"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path):
    dbm.reset_for_tests(f"sqlite:///{tmp_path}/t.db")
    auth._ip_hits.clear()
    yield


def client():
    return TestClient(app)


def sign_in(c, email, monkeypatch):
    sent = []

    async def fake_send(to, subject, text):
        sent.append(text)
        return True
    monkeypatch.setattr(auth, "send_mail", fake_send)
    assert c.post(P + "/api/auth/email", json={"email": email}).json() == {"sent": True}
    token = sent[-1].split("token=")[1].split()[0]
    r = c.post(P + "/api/auth/email/verify", data={"token": token}, follow_redirects=False)
    assert r.status_code == 303
    return token


def user_row(email):
    s = next(dbm.get_db())
    from sqlalchemy import select
    return s, s.scalar(select(dbm.User).where(dbm.User.email == email))


# ---- the app's files ------------------------------------------------------------

def test_serves_the_app_and_nothing_else_from_the_repo():
    c = client()
    r = c.get(P, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == P + "/"
    r = c.get(P + "/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache"
    r = c.get(P + "/sw.js")
    assert r.headers["cache-control"] == "no-cache" and r.headers["content-type"].startswith("text/javascript")
    assert c.get(P + "/manifest.json").headers["content-type"] == "application/json"
    cmap = sorted(os.listdir("pdfjs/cmaps"))[0]
    r = c.get(f"{P}/pdfjs/cmaps/{cmap}")
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"
    assert c.get(P + "/vendor/lame.min.js").status_code == 200
    for hidden in ("data/sessions.json", "AI_REBUILD_PROMPT.md", "netlify.toml", "netlify/functions/save-session.js",
                   "server/config.py", "requirements.txt", "pdfjs/../data/sessions.json", "Dockerfile"):
        assert c.get(f"{P}/{hidden}").status_code == 404, hidden
    assert c.get(P + "/api/nothing").status_code == 404


# ---- signing in -----------------------------------------------------------------

def test_email_link_signs_in_once_and_scanners_cannot_use_it(monkeypatch):
    c = client()
    assert c.get(P + "/api/me").status_code == 401
    token = sign_in(c, "Player@Example.com", monkeypatch)
    me = c.get(P + "/api/me").json()
    assert me["user"]["email"] == "player@example.com"
    assert me["access"]["allowed"] and me["access"]["reason"] == "trial"
    # A GET (what a mail scanner does) shows a button and uses nothing up...
    other = client()
    assert "Sign in" in other.get(P + "/api/auth/email/verify", params={"token": token}).text
    # ...and the link already used cannot sign anyone in again.
    r = other.post(P + "/api/auth/email/verify", data={"token": token}, follow_redirects=False)
    assert r.status_code == 200 and "expired" in r.text
    assert other.get(P + "/api/me").status_code == 401
    c.post(P + "/api/auth/logout")
    assert c.get(P + "/api/me").status_code == 401


def test_sign_in_never_redirects_to_another_site():
    assert auth.safe_next("https://evil.example/") == P + "/"
    assert auth.safe_next(P + "//evil.example") == P + "/"
    assert auth.safe_next(P + "/?paid=1") == P + "/?paid=1"


def test_email_links_are_rate_limited(monkeypatch):
    c, sent = client(), []

    async def fake_send(to, subject, text):
        sent.append(to)
        return True
    monkeypatch.setattr(auth, "send_mail", fake_send)
    for _ in range(8):
        assert c.post(P + "/api/auth/email", json={"email": "a@example.com"}).json() == {"sent": True}
    assert len(sent) == 5


def test_google_needs_configuration_and_checks_state(monkeypatch):
    c = client()
    assert c.get(P + "/api/auth/google").status_code == 503
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    auth.get_settings.cache_clear()
    r = c.get(P + "/api/auth/google", follow_redirects=False)
    assert r.status_code == 302 and "accounts.google.com" in r.headers["location"]
    assert "redirect_uri=http%3A%2F%2Ftestserver%2Fguitar-tracker%2Fapi%2Fauth%2Fgoogle%2Fcallback" in r.headers["location"]
    assert "scope=openid+email+profile" in r.headers["location"]
    r = c.get(P + "/api/auth/google/callback", params={"state": "forged", "code": "x"}, follow_redirects=False)
    assert r.headers["location"].endswith("?signin=failed")
    assert c.get(P + "/api/me").status_code == 401


def test_writes_from_other_sites_are_refused(monkeypatch):
    c = client()
    sign_in(c, "p@example.com", monkeypatch)
    r = c.put(P + "/api/entries/e1", json={"data": {"a": 1}}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert c.put(P + "/api/entries/e1", json={"data": {"a": 1}}, headers={"origin": "http://testserver"}).status_code == 200


# ---- each person's data -----------------------------------------------------------

def test_entries_sync_with_since_stale_writes_and_tombstones(monkeypatch):
    c = client()
    sign_in(c, "p@example.com", monkeypatch)
    r = c.put(P + "/api/entries/s1", json={"data": {"song": "Dastgah", "score": 80}, "updated_at": "2026-12-20T10:00:00Z"})
    assert r.status_code == 200 and r.json()["data"]["score"] == 80
    first = c.get(P + "/api/entries").json()
    assert [e["id"] for e in first["entries"]] == ["s1"]
    # An older change arriving late does not overwrite the newer one.
    r = c.put(P + "/api/entries/s1", json={"data": {"score": 10}, "updated_at": "2026-12-19T10:00:00Z"})
    assert r.json()["stale"] and r.json()["data"]["score"] == 80
    time.sleep(0.01)
    c.delete(P + "/api/entries/s1", params={"updated_at": "2026-12-21T10:00:00Z"})
    changed = c.get(P + "/api/entries", params={"since": first["server_time"]}).json()["entries"]
    assert changed[0]["id"] == "s1" and changed[0]["deleted"]
    assert c.get(P + "/api/entries").json()["entries"] == []
    assert c.put(P + "/api/entries/bad id!", json={"data": {}}).status_code == 422


def test_bulk_import(monkeypatch):
    c = client()
    sign_in(c, "owner@example.com", monkeypatch)
    body = {"entries": {f"gh-{i}": {"data": {"n": i}, "updated_at": "2026-01-01T00:00:00Z"} for i in range(30)}}
    r = c.post(P + "/api/entries/bulk", json=body).json()
    assert r["saved"] == 30 and r["stale"] == 0
    assert len(c.get(P + "/api/entries").json()["entries"]) == 30


def test_nobody_sees_anyone_elses_data(monkeypatch):
    a, b = client(), client()
    sign_in(a, "a@example.com", monkeypatch)
    sign_in(b, "b@example.com", monkeypatch)
    a.put(P + "/api/entries/same-id", json={"data": {"who": "a"}})
    a.put(P + "/api/settings/goal", json={"value": 30})
    a.put(P + "/api/sheets/sh1", json={"name": "A's sheet", "data": {"bars": 4}})
    a.put(P + "/api/sheets/sh1/file", content=b"%PDF-1.4 a", headers={"content-type": "application/pdf"})
    assert b.get(P + "/api/entries").json()["entries"] == []
    assert b.get(P + "/api/settings").json()["settings"] == {}
    assert b.get(P + "/api/sheets").json()["sheets"] == []
    assert b.get(P + "/api/sheets/sh1/file").status_code == 404
    b.put(P + "/api/entries/same-id", json={"data": {"who": "b"}})
    assert a.get(P + "/api/entries").json()["entries"][0]["data"] == {"who": "a"}


def test_settings_and_sheet_files(monkeypatch):
    c = client()
    sign_in(c, "p@example.com", monkeypatch)
    c.put(P + "/api/settings/tempo.Dastgah", json={"value": {"bpm": 92}, "updated_at": "2026-12-20T00:00:00Z"})
    assert c.put(P + "/api/settings/tempo.Dastgah", json={"value": {"bpm": 1}, "updated_at": "2026-12-01T00:00:00Z"}).json()["stale"]
    assert c.get(P + "/api/settings").json()["settings"]["tempo.Dastgah"]["value"] == {"bpm": 92}
    pdf = b"%PDF-1.4 " + b"x" * 1000
    r = c.put(P + "/api/sheets/sh1/file", content=pdf, headers={"content-type": "application/pdf"})
    assert r.status_code == 200 and r.json()["file_url"] == P + "/api/sheets/sh1/file"
    got = c.get(P + "/api/sheets/sh1/file")
    assert got.content == pdf and got.headers["content-type"] == "application/pdf"
    assert c.put(P + "/api/sheets/sh2/file", content=b"<script>", headers={"content-type": "text/html"}).status_code == 415
    monkeypatch.setenv("MAX_SHEET_BYTES", "100")
    billing.get_settings.cache_clear()
    assert c.put(P + "/api/sheets/sh3/file", content=b"x" * 200, headers={"content-type": "application/pdf"}).status_code == 413
    c.delete(P + "/api/sheets/sh1")
    assert c.get(P + "/api/sheets/sh1/file").status_code == 404


# ---- the trial and the paywall ------------------------------------------------------

def test_after_the_trial_data_is_locked_but_kept_and_exportable(monkeypatch):
    c = client()
    sign_in(c, "p@example.com", monkeypatch)
    c.put(P + "/api/entries/s1", json={"data": {"score": 90}})
    s, u = user_row("p@example.com")
    u.trial_ends_at = dbm.utcnow() - timedelta(minutes=1)
    s.commit()
    assert c.get(P + "/api/me").json()["access"] == {**c.get(P + "/api/me").json()["access"], "allowed": False, "reason": "ended"}
    assert c.get(P + "/api/entries").status_code == 402
    assert c.put(P + "/api/entries/s2", json={"data": {}}).status_code == 402
    exported = c.get(P + "/api/account/export").json()
    assert exported["entries"][0]["data"] == {"score": 90}


def test_owner_and_comp_never_pay():
    now = dbm.utcnow()
    expired = dict(trial_ends_at=now - timedelta(days=30), created_at=now - timedelta(days=60))
    assert billing.access(dbm.User(email="owner@example.com", **expired))["reason"] == "owner"
    assert billing.access(dbm.User(email="friend@example.com", comp=True, **expired))["reason"] == "comp"
    assert billing.access(dbm.User(email="x@example.com", **expired))["allowed"] is False
    assert billing.access(dbm.User(email="x@example.com", sub_status="active", **expired))["reason"] == "subscription"
    late = dbm.User(email="x@example.com", sub_status="past_due", past_due_since=now - timedelta(days=3), **expired)
    assert billing.access(late)["reason"] == "grace"
    late.past_due_since = now - timedelta(days=8)
    assert billing.access(late)["allowed"] is False


def test_checkout_is_tagged_and_keeps_the_remaining_trial():
    now = dbm.utcnow()
    u = dbm.User(id="u-1", email="p@example.com", trial_ends_at=now + timedelta(days=10))
    form = billing.checkout_form(u, now)
    assert form["line_items[0][price]"] == "price_test_999"
    assert form["metadata[product]"] == "guitartracker" == form["subscription_data[metadata][product]"]
    assert form["client_reference_id"] == "u-1" and form["customer_email"] == "p@example.com"
    assert int(form["subscription_data[trial_end]"]) == int(u.trial_ends_at.timestamp())
    u.trial_ends_at = now + timedelta(hours=20)      # too close for Stripe: charge now
    assert "subscription_data[trial_end]" not in billing.checkout_form(u, now)
    u.stripe_customer_id = "cus_1"
    assert billing.checkout_form(u, now)["customer"] == "cus_1"


# ---- Stripe's webhook ----------------------------------------------------------------

def _signed(event):
    payload = json.dumps(event).encode()
    ts = str(int(time.time()))
    sig = hmac.new(b"whsec_test", f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return payload, {"stripe-signature": f"t={ts},v1={sig}", "content-type": "application/json"}


def _post(c, event):
    payload, headers = _signed(event)
    return c.post(P + "/api/billing/webhook", content=payload, headers=headers)


def test_webhook_subscribes_ignores_ownplate_and_repeats(monkeypatch):
    c = client()
    sign_in(c, "p@example.com", monkeypatch)
    s, u = user_row("p@example.com")
    assert c.post(P + "/api/billing/webhook", content=b"{}", headers={"stripe-signature": "t=1,v1=x"}).status_code == 400

    # OwnPlate's events arrive here too (one Stripe account); they change nothing.
    r = _post(c, {"id": "evt_op", "type": "checkout.session.completed", "livemode": False,
                  "data": {"object": {"client_reference_id": "7", "metadata": {"user_id": "7", "plan": "monthly"},
                                      "mode": "subscription", "subscription": "sub_op"}}})
    assert r.json()["ignored"] == "checkout.session.completed"

    async def fake_stripe(method, path, form=None):
        assert path == "/subscriptions/sub_gt"
        return {"id": "sub_gt", "customer": "cus_gt", "status": "active",
                "items": {"data": [{"current_period_end": int(time.time()) + 30 * 86400}]},
                "metadata": {"product": "guitartracker", "user_id": u.id}}
    monkeypatch.setattr(billing, "_stripe", fake_stripe)
    done = {"id": "evt_1", "type": "checkout.session.completed", "livemode": False,
            "data": {"object": {"client_reference_id": u.id, "customer": "cus_gt", "subscription": "sub_gt",
                                "metadata": {"product": "guitartracker", "user_id": u.id}}}}
    assert _post(c, done).json() == {"ok": True}
    assert _post(c, done).json()["ignored"] == "already handled"
    s.expire_all()
    u = s.get(dbm.User, u.id)
    assert (u.sub_status, u.stripe_customer_id, u.stripe_subscription_id) == ("active", "cus_gt", "sub_gt")
    assert c.get(P + "/api/me").json()["access"]["reason"] == "subscription"

    # A live event never touches a test server.
    assert _post(c, {**done, "id": "evt_live", "livemode": True}).json()["ignored"] == "mode mismatch"

    # Payment fails: a week's grace, then locked when it is cancelled.
    _post(c, {"id": "evt_2", "type": "invoice.payment_failed", "livemode": False,
              "data": {"object": {"subscription": "sub_gt"}}})
    assert c.get(P + "/api/me").json()["access"]["reason"] == "grace"
    _post(c, {"id": "evt_3", "type": "customer.subscription.deleted", "livemode": False,
              "data": {"object": {"id": "sub_gt", "status": "canceled", "metadata": {"product": "guitartracker", "user_id": u.id}}}})
    s.expire_all()
    assert s.get(dbm.User, u.id).sub_status == "canceled"


def test_deleting_the_account_cancels_and_erases(monkeypatch):
    c = client()
    sign_in(c, "p@example.com", monkeypatch)
    c.put(P + "/api/entries/s1", json={"data": {"a": 1}})
    c.put(P + "/api/sheets/sh1/file", content=b"%PDF", headers={"content-type": "application/pdf"})
    s, u = user_row("p@example.com")
    u.stripe_subscription_id, u.sub_status = "sub_x", "active"
    s.commit()
    calls = []

    async def fake_stripe(method, path, form=None):
        calls.append((method, path))
        return {}
    monkeypatch.setattr(billing, "_stripe", fake_stripe)
    assert c.delete(P + "/api/account").json() == {"deleted": True}
    assert calls == [("DELETE", "/subscriptions/sub_x")]
    assert c.get(P + "/api/me").status_code == 401
    s2, gone = user_row("p@example.com")
    assert gone is None
    from sqlalchemy import func, select
    for model in (dbm.Entry, dbm.Sheet, dbm.SheetFile, dbm.Setting):
        assert s2.scalar(select(func.count()).select_from(model)) == 0
