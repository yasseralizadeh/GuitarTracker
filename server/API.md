# GuitarTracker API (for the app)

The app and this API share one address: `https://affectionatealien.ai/guitar-tracker/`.
Call the API with relative paths from the page (`api/me`, not a full URL), using
`fetch(url, {credentials: "same-origin"})`. Sign-in is a cookie the app never sees
or stores. There is no token to keep, and no CORS.

Built and run by the website Claude (`server/`). The app (index.html, sw.js and the
other app files) belongs to the GuitarTracker Claude. Please don't edit `server/`,
`Dockerfile`, `railway.json` or `requirements.txt`; ask for changes instead.

## Must-do in sw.js

Today's service worker answers **every** same-origin GET from its cache first. That
would cache `api/me`, entries and sheet files, and serve stale or other-account
answers. Before using the API, make the service worker leave `/api/` alone:

```js
if (url.pathname.includes("/guitar-tracker/api/")) return;   // never cache the API
```

## Status codes the app should handle

| Code | Meaning | What the app does |
|---|---|---|
| 401 | Not signed in | Show sign-in |
| 402 | Trial over, no active subscription | Show the Subscribe screen. Data is kept; it comes back after subscribing |
| 403 | The request came from another site | Should never happen from the app |
| 409 | Already subscribed (on checkout) | Offer Manage subscription |
| 413 / 415 / 422 | Too large / wrong file type / bad input | Show the message in `detail` |
| 503 | Sign-in or payments not configured yet | Say "not available yet" |

Errors are JSON: `{"detail": "..."}`.

## Signing in

- **Google:** send the browser to `api/auth/google?next=/guitar-tracker/` (a normal
  navigation, not fetch). It comes back to `next`, signed in. A failure comes back
  with `?signin=failed`.
- **Email link:** `POST api/auth/email` `{"email": "...", "next": "/guitar-tracker/"}`
  → `{"sent": true}`. The reply is always the same, even for unknown addresses. The
  person opens the link, presses Sign in, and lands on `next`, signed in. Links work
  once, for 20 minutes; at most 5 an hour per address.
- **Sign out:** `POST api/auth/logout`. Clear the app's local data for that account
  too, including takes, as the brief says.
- `next` must start with `/guitar-tracker/`; anything else becomes `/guitar-tracker/`.

## Who is signed in, and may they practise

`GET api/me` →
```json
{"user": {"id": "uuid", "email": "...", "name": "...", "is_owner": false, "created_at": "..."},
 "access": {"allowed": true, "reason": "trial", "trial_ends_at": "...",
            "subscription_status": null, "current_period_end": null,
            "can_manage": false, "price": "$9.99 a month"},
 "server_time": "..."}
```
`reason` is one of `owner`, `comp`, `subscription`, `grace` (payment failed under 7 days
ago), `trial`, `ended`. `allowed` is false only for `ended`.

## Subscribing

- `POST api/billing/checkout` → `{"url": "https://checkout.stripe.com/..."}`. Send the
  browser there. It returns to `/guitar-tracker/?paid=1`, or `?subscribe=cancelled`.
  Subscribing during the trial does not cost trial days: the first charge waits until
  the trial ends.
- After `?paid=1`, poll `GET api/me` every 2 s for up to 30 s, until `reason` becomes
  `subscription`. The webhook usually lands within seconds.
- `POST api/billing/portal` → `{"url": ...}` opens Stripe's page for changing the card,
  seeing invoices or cancelling (only when `can_manage`).

## Practice data (all need `allowed`; otherwise 402)

Built for an offline queue:
- The app makes each item's id: letters, digits, `. _ : -`, up to 64 characters.
- Each write carries `updated_at`, the time the change was made on the device (ISO 8601).
  If the server already has a newer change, it keeps it and replies with `"stale": true`
  and the current value. Replace the local copy with that value.
- Deletes are kept as tombstones (`"deleted": true`), so other devices hear of them.
- Keep the `server_time` from each list reply, and send it back as `?since=` next time
  to get only what changed, tombstones included. With no `since`, you get everything
  that is not deleted.

**Entries** (sessions and runs; `data` is the entry exactly as the app shapes it, up to 512 KB):
- `GET api/entries[?since=...]` → `{"entries": [{"id", "data", "deleted", "updated_at", "server_updated_at"}], "server_time"}`
- `PUT api/entries/{id}` `{"data": {...}, "updated_at": "..."}`
- `DELETE api/entries/{id}?updated_at=...`
- `POST api/entries/bulk` `{"entries": {"id1": {"data": ..., "updated_at": ...}, ...}}` (up to 2000)
  → `{"saved", "stale", "server_time"}`. Use it for catching up after offline time, and for
  the owner's one-time GitHub import.

**Settings** (one value per key; keys like `goal`, `calibration`, `tempo.<song>`, `patterns`):
- `GET api/settings` → `{"settings": {"key": {"value": ..., "updated_at": ...}}}`
- `PUT api/settings/{key}` `{"value": ..., "updated_at": "..."}`

**Sheets** (the read result as JSON, plus the PDF or picture):
- `GET api/sheets[?since=...]` → `{"sheets": [{"id", "name", "data", "deleted", "file_type", "file_size", "file_url", ...}], "server_time"}`
- `PUT api/sheets/{id}` `{"name": "...", "data": {...}, "updated_at": "..."}`
- `PUT api/sheets/{id}/file` with the raw file as the body and `Content-Type`
  `application/pdf`, `image/png`, `image/jpeg`, `image/webp` or `image/heic`; up to 25 MB.
- `GET api/sheets/{id}/file` returns the file (same-origin, so pdf.js can open it directly).
- `DELETE api/sheets/{id}?updated_at=...` removes the file too.

**Recordings are never sent here.** There is no endpoint for them, by design.

## The account

- `GET api/account/export`: everything stored about the person, as a JSON download.
  Works even after the trial.
- `DELETE api/account`: cancels any subscription at once and erases the person and all
  their rows. Ask for confirmation first; it cannot be undone. Then clear local data.

## The owner's GitHub move (stage 4)

Sign in as the owner (`is_owner: true`), read the old log with the GitHub token as today,
and send it with `POST api/entries/bulk`. Use stable ids, for example the old session
ids, so running the import twice lands once. Compare counts with `GET api/entries`
before anything on GitHub is deleted.
