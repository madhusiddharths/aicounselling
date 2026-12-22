# Deployment: Google Cloud Run

One script puts the whole app on Cloud Run, as two services that sleep when idle:

| Service | What it runs | Size |
|---|---|---|
| `aicounselling` | The Next.js site. It needs a Node server for sign-in checks, database pages and the Clerk webhook, so it can't be static files. | 1 vCPU, 512 MB |
| `aicounselling-backend` | FastAPI with the voice-tone and retrieval models | 2 vCPU, 4 GB |

They are separate so that opening a page doesn't pay for the large machine.

> **Use the free Gemini tier for demos with made-up conversations only.** Google's terms say not to send
> sensitive or personal information to the unpaid tier, and reviewers may read it. Turn on billing for the
> Gemini project before anyone uses this for real. The terms also bar medical advice and apps for under-18s.

## 1. Before the first deploy

- **Google Cloud:** a project with billing on, and the [gcloud CLI](https://cloud.google.com/sdk/docs/install) signed in
  (`gcloud auth login`). Set a [budget alert](https://console.cloud.google.com/billing/budgets). It only emails you; the
  daily caps and the limit of one instance per service are what hold spending down.
- **Database:** in [MongoDB Atlas](https://cloud.mongodb.com), check that the cluster is running (free ones pause after 30
  idle days) and that **Network Access** has an active `0.0.0.0/0` entry, because Cloud Run has no fixed address. Use a
  long random password.
- **Keys** in `.env.local`, `.env` or `backend/.env`: `MONGODB_URI`, `GOOGLE_API_KEY`, `CLERK_SECRET_KEY` and
  `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`. These files stay on your computer.
- **DSM-5 index:** put your own copy of the PDF at `backend/DSM5.pdf`, then run this (a few minutes). The image gets
  the index, not the PDF.

  ```bash
  .venv/bin/pip install -r requirements-build.txt
  (cd backend && ../.venv/bin/python export_models.py && ../.venv/bin/python -c "import rag")
  ```

## 2. Deploy

```bash
.venv/bin/python scripts/deploy.py --project YOUR_PROJECT_ID --check   # tests the keys and database, deploys nothing
.venv/bin/python scripts/deploy.py --project YOUR_PROJECT_ID
```

The script tests the database, stores the keys in Secret Manager, builds both images, deploys them, points them at each
other and checks that they answer. It prints the site's address at the end. Run it again after any change; it is safe to
repeat. `--only frontend` or `--only backend` rebuilds one part, and `--no-guests` makes everyone sign in.

The backend's address is built into the site, and the backend accepts browser calls only from the site's own addresses.
If you add a custom domain, add it to `ALLOWED_ORIGINS` in the script.

**First load.** After about 15 idle minutes a service goes to sleep, and the next visitor waits while it starts. Most of
that is Cloud Run reading the image, so the image leaves out PyTorch and holds compact copies of the two models. The site
wakes the backend as soon as the homepage opens, which hides much of the wait.

**Cost.** The free allowance is 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests a month, shared by every
Cloud Run service on the billing account. The backend uses it up in about 25 hours of active time; the site uses it far
more slowly. Stored images beyond 0.5 GB cost about $0.10 per GB a month. The script keeps only the newest of each.

## 3. Clerk

1. **Restrictions:** set sign-ups to **Restricted** and invite people by email. Otherwise anyone can register and use up
   the daily caps. Guests don't need an invitation.
2. **Webhook:** add an endpoint at `https://YOUR-SITE/api/webhooks/clerk` for `user.created`, `user.updated` and
   `user.deleted`. Put its signing secret in `.env.local` as `CLERK_WEBHOOK_SIGNING_SECRET` and run the script with
   `--only frontend`. Until then, deleting an account doesn't delete that user's data.
3. **Production instance:** the development instance works on any address but shows a Clerk one at sign-in. A production
   instance needs a domain you own; a `run.app` address isn't accepted. To switch, change the two Clerk keys and run the
   script again.

## 4. Guest access

The script lets people try the app without signing in. To stop guests at once:

```bash
gcloud run services update aicounselling-backend --region us-central1 --update-env-vars GUEST_ACCESS=false
```

Then run the script with `--no-guests`, so the site stops offering it.

Guests get 10 turns a day per network and 100 a day between them, out of the 300 for everyone. Change these with
`DAILY_GUEST_LIMIT` and `DAILY_ALL_GUESTS_LIMIT`. People behind one network, such as an office, share an allowance.
Someone who switches networks gets a new one, so the shared cap is the real limit.

The caps limit model and speech costs. They don't stop someone flooding the services with requests, which still uses
Cloud Run time. Both services running nonstop would cost about $7 a day, so set the budget alert.

## 5. Clean up the old setup

- Delete the Vercel project once the new site works. `vercel.json` already turns off its automatic deployments.
- The Hugging Face Space is kept, but nothing here uses it. It has the old code, with no sign-in check or crisis guardrails.
- Empty the old Cloud Storage bucket. It holds voice recordings, and nothing reads them now.
- Delete the old service-account key (`gen-lang-client-...json`) in Google Cloud. Cloud Run doesn't need it.
- Chats saved before this change have no `created_at` date, so they won't expire. Delete them in Atlas if you don't need them.
- The DSM-5 PDF is still in this repository's git history. Removing it means rewriting the history and force-pushing.
