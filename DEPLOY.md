# Deployment: Google Cloud Run (backend) + Vercel (frontend)

The FastAPI backend (Wav2Vec2 voice tone, sentence-transformers retrieval) runs on Cloud Run and sleeps when
idle. The Next.js frontend runs on Vercel.

> **Merging to `main` puts the frontend live.** Vercel deploys `main` automatically. Do steps 1 and 2 first,
> or the site will call a backend that isn't there.

> **Use the free Gemini tier for demos with made-up conversations only.** Google's terms say not to send
> sensitive or personal information to the unpaid tier, and reviewers may read it. Turn on billing for the
> Gemini project before anyone uses this for real. The terms also bar medical advice and apps for under-18s.

## 1. Database

In [MongoDB Atlas](https://cloud.mongodb.com), check that the cluster is running. Free clusters pause after 30 idle
days. Vercel and Cloud Run have no fixed address, so **Network Access** has to allow `0.0.0.0/0`; use a long random
password.

## 2. Backend on Cloud Run

You need the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and a Google Cloud project with billing on.
Set a [budget alert](https://console.cloud.google.com/billing/budgets) first. It only emails you; the daily caps and
`--max-instances 1` below are what limit spending.

**Build the DSM-5 index.** Put your own copy of the PDF at `backend/DSM5.pdf`, then:

```bash
(cd backend && ../.venv/bin/python -c "import rag")   # writes backend/dsm5_*; about 90 seconds the first time
```

The image gets the index, not the PDF.

**Set up the project** (once):

```bash
gcloud config set project YOUR_PROJECT_ID
gcloud config set run/region us-central1
gcloud config set builds/timeout 1800
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
    secretmanager.googleapis.com texttospeech.googleapis.com

# The backend's own identity. It can read these three secrets and nothing else.
gcloud iam service-accounts create aicounselling-backend
SA="aicounselling-backend@$(gcloud config get-value project).iam.gserviceaccount.com"

for NAME in GOOGLE_API_KEY MONGODB_URI SAFETY_HASH_KEY; do
  printf "%s: " "$NAME"; read -rs VALUE; echo
  printf '%s' "$VALUE" | gcloud secrets create "$NAME" --data-file=-
  gcloud secrets add-iam-policy-binding "$NAME" --member="serviceAccount:$SA" \
      --role=roles/secretmanager.secretAccessor
done
unset VALUE
```

For `SAFETY_HASH_KEY`, use the output of `openssl rand -hex 32`.

**Deploy** (again for each backend change). `CLERK_ISSUER` is the Frontend API URL in the Clerk dashboard under
**API keys**. `ALLOWED_ORIGINS` is the exact address of the site, with no trailing slash.

```bash
SA="aicounselling-backend@$(gcloud config get-value project).iam.gserviceaccount.com"
gcloud run deploy aicounselling-backend --source . \
    --service-account "$SA" --allow-unauthenticated \
    --cpu 2 --memory 4Gi --concurrency 4 --min-instances 0 --max-instances 1 --timeout 300 --cpu-boost \
    --set-secrets GOOGLE_API_KEY=GOOGLE_API_KEY:latest,MONGODB_URI=MONGODB_URI:latest,SAFETY_HASH_KEY=SAFETY_HASH_KEY:latest \
    --set-env-vars CLERK_ISSUER=https://YOUR-APP.clerk.accounts.dev,ALLOWED_ORIGINS=https://YOUR-SITE
```

`--allow-unauthenticated` lets browsers reach the service. The app checks the Clerk session token itself on every
route except `/`, unless guest access is on.

**Check it:**

```bash
URL=$(gcloud run services describe aicounselling-backend --format='value(status.url)')
curl "$URL/"                                                                       # {"status":"ok"}
curl -i -X POST "$URL/respond" -H 'Content-Type: application/json' -d '{"message":"hi"}'   # 401
```

**Cost.** The free allowance is 180,000 vCPU-seconds and 360,000 GiB-seconds a month, which is about 25 hours of
active time at this size. Stored images beyond 0.5 GB cost about $0.10 per GB a month, and every deploy adds one, so
delete old images from the `cloud-run-source-deploy` repository in Artifact Registry.

## 3. Frontend on Vercel

Project > **Settings > Environment Variables**:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_FASTAPI_BASE_URL` | the Cloud Run URL, no trailing slash |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` | Clerk dashboard > API keys |
| `CLERK_WEBHOOK_SIGNING_SECRET` | from step 4 |
| `MONGODB_URI` | same connection string as the backend |

Remove `GCS_BUCKET` and `GCP_SA_JSON` if they are there; the frontend no longer uses them.
`NEXT_PUBLIC_*` values are built into the site, so redeploy after changing one.

Preview deployments can't call the backend, because their addresses aren't in `ALLOWED_ORIGINS`.

## 4. Clerk

1. **Restrictions:** set sign-ups to **Restricted** and invite people by email. Otherwise anyone can register and
   use up the daily caps. Guests don't need an invitation.
2. **Webhook:** add an endpoint at `https://YOUR-SITE/api/webhooks/clerk` for `user.created`, `user.updated` and
   `user.deleted`. Its signing secret is `CLERK_WEBHOOK_SIGNING_SECRET`. Deleting an account then deletes that user's data.
3. **Production instance:** the site currently uses Clerk's development instance, which shows a Clerk address at
   sign-in. A production instance needs a domain you own, such as a subdomain of your portfolio's. After switching,
   update the Clerk keys in Vercel, and `CLERK_ISSUER` and `ALLOWED_ORIGINS` on Cloud Run.

## 5. Guest access (optional)

Lets people try the app without signing in. It is off until you switch it on in both places:

- **Backend:** `gcloud run services update aicounselling-backend --update-env-vars GUEST_ACCESS=true`
- **Vercel:** add `GUEST_ACCESS` = `true`, then redeploy.

To stop guests at once, set the backend's to `false`; it takes effect without a rebuild. If you use guest access,
add `GUEST_ACCESS=true` to the deploy command in step 2 too, because `--set-env-vars` replaces the whole list.

Guests get 10 turns a day per network and 100 a day between them, out of the 300 for everyone. Change these with
`DAILY_GUEST_LIMIT` and `DAILY_ALL_GUESTS_LIMIT`. People behind one network, such as an office, share an allowance.
Someone who switches networks gets a new one, so the shared cap is the real limit.

The caps limit model and speech costs. They don't stop someone flooding the service with requests, which still uses
Cloud Run time. One instance at this size running nonstop would cost about $5 a day, so set the budget alert.

## 6. Clean up the old setup

- Delete the Hugging Face Space. It runs old code with no sign-in check or crisis guardrails, and contains the DSM-5 PDF.
- Empty the old Cloud Storage bucket. It holds voice recordings, and nothing reads them now.
- Delete the old service-account key (`gen-lang-client-...json`) in Google Cloud. Cloud Run doesn't need it.
- Chats saved before this change have no `created_at` date, so they won't expire. Delete them in Atlas if you don't need them.
- The DSM-5 PDF is still in this repository's git history. Removing it means rewriting the history and force-pushing.
