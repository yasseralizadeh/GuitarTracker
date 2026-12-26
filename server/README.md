# GuitarTracker server

The app's files and its small API, as one Railway service, reached at
`https://affectionatealien.ai/guitar-tracker/`. The company site
(`affectionatealien-site`) forwards `/guitar-tracker/*` here unchanged.
The API contract for the app is in [API.md](API.md).

- Sign-in: Google (OwnPlate's sign-in app, scopes `openid email profile` only) or an
  emailed link (Resend).
- Data: Postgres on Railway. Entries, settings and sheets (files included), per person.
  No recordings, ever.
- Payments: the company's Stripe account (shared with OwnPlate). Everything made here is
  tagged `metadata.product = guitartracker`, and the webhook ignores everything else.
  Price $9.99 a month; 14-day trial from sign-up, no card needed.
- Deploys: Railway builds the `Dockerfile` at the repo root on every push to `main`,
  so app changes and server changes ship the same way.
- Tables are created on first start (`create_all`). Before the first change to an
  existing table, add Alembic.

## Environment (Railway variables)

| Variable | What |
|---|---|
| `BASE_URL` | `https://affectionatealien.ai/guitar-tracker` |
| `DATABASE_URL` | From the Railway Postgres service (`${{Postgres.DATABASE_URL}}`) |
| `SESSION_SECRET` | Long random string; signs the sign-in cookie |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | OwnPlate's Google sign-in app |
| `RESEND_API_KEY`, `MAIL_FROM` | Sign-in emails |
| `STRIPE_SECRET_KEY` | The company Stripe account |
| `STRIPE_PRICE_MONTHLY` | The GuitarTracker $9.99 monthly price id |
| `STRIPE_WEBHOOK_SECRET` | Signing secret of the GuitarTracker webhook endpoint |
| `OWNER_EMAILS` | Accounts that never pay (comma-separated) |
| `EXTRA_ORIGINS` | Optional: the service's own Railway address, for testing writes there |
| `TRIAL_DAYS`, `GRACE_DAYS`, `MAX_SHEET_BYTES` | Optional; 14, 7, 25 MB |

Set up once, outside the code:

- Google Cloud Console, on OwnPlate's OAuth client: add the redirect URI
  `https://affectionatealien.ai/guitar-tracker/api/auth/google/callback`, and add
  `affectionatealien.ai` to the consent screen's authorized domains.
- Stripe webhook endpoint: `https://affectionatealien.ai/guitar-tracker/api/billing/webhook`, with events
  `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`,
  `customer.subscription.deleted`, `invoice.paid` and `invoice.payment_failed`.

## Run and test

```bash
pip install -r server/requirements-dev.txt
pytest -q server/tests
uvicorn server.main:app --port 8080     # then open http://localhost:8080/guitar-tracker/
```
