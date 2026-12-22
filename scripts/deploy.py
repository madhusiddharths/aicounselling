"""Deploy the frontend and the backend to Google Cloud Run.

    .venv/bin/python scripts/deploy.py --project YOUR_PROJECT_ID

Safe to run again: it creates what is missing and updates the rest. Keys are read from .env.local, .env and
backend/.env, stored in Secret Manager, and never printed. See DEPLOY.md.
"""
import argparse
import base64
import json
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import pymongo
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV_FILES = (".env.local", ".env", "backend/.env")
INDEX_FILES = ("dsm5_chunks.json", "dsm5_embeddings.npy", "dsm5_manifest.json")

BACKEND = "aicounselling-backend"
FRONTEND = "aicounselling"
IMAGE_REPO = "aicounselling"
APIS = ("run", "cloudbuild", "artifactregistry", "secretmanager", "texttospeech", "iam")

# Old images cost storage, so keep only the newest of each.
CLEANUP_POLICY = [
    {"name": "keep-newest", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 1}},
    {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "86400s"}},
]


def fail(message: str):
    sys.exit(f"\nStopped: {message}")


class Gcloud:
    def __init__(self, project: str):
        self.project = project

    def _command(self, args):
        return ["gcloud", *args, f"--project={self.project}", "--quiet"]

    def run(self, *args, stdin: str | None = None):
        """Run a command, showing its output. Never pass a secret in args; use stdin."""
        if subprocess.run(self._command(args), input=stdin, text=True, cwd=ROOT).returncode:
            fail(f"`gcloud {' '.join(args[:3])}` failed. The error is above.")

    def read(self, *args) -> str | None:
        """Return a command's output, or None if what it asks for doesn't exist."""
        result = subprocess.run(self._command(args), capture_output=True, text=True, cwd=ROOT)
        if result.returncode == 0:
            return result.stdout
        if "NOT_FOUND" in result.stderr or "not found" in result.stderr.lower() or "cannot find" in result.stderr.lower():
            return None
        fail(f"`gcloud {' '.join(args[:3])}` failed:\n{result.stderr.strip()}")


def load_settings(env_dir: Path) -> dict[str, list[str]]:
    """Every distinct value found for each setting, in the order of ENV_FILES."""
    found: dict[str, list[str]] = {}
    for name in ENV_FILES:
        for key, value in dotenv_values(env_dir / name).items():
            if value and value not in found.setdefault(key, []):
                found[key].append(value)
    return found


def first(settings: dict[str, list[str]], key: str) -> str:
    if not settings.get(key):
        fail(f"{key} is not set in any of {', '.join(ENV_FILES)}.")
    return settings[key][0]


def working_mongodb_uri(settings: dict[str, list[str]]) -> str:
    """The first connection string that reaches a hosted database."""
    first(settings, "MONGODB_URI")
    problems = []
    for uri in settings["MONGODB_URI"]:
        if "localhost" in uri or "127.0.0.1" in uri:
            problems.append("it points at this computer, which Cloud Run can't reach")
            continue
        try:
            with pymongo.MongoClient(uri, serverSelectionTimeoutMS=15000) as client:
                client.admin.command("ping")
            return uri
        except Exception as err:  # the message can contain the host name or user, so show only the kind of error
            text = str(err)
            if "SSL" in text or "TLS" in text:
                hint = "Atlas refused the connection: check Network Access"
            elif "auth" in text.lower():
                hint = "wrong user name or password"
            elif "DNS" in text or "resolution" in text.lower():
                hint = "the cluster address doesn't exist, or the cluster is paused"
            else:
                hint = "no further detail"
            problems.append(f"{type(err).__name__}: {hint}")
    fail("MONGODB_URI doesn't work. " + "; ".join(problems))


def clerk_issuer(publishable_key: str) -> str:
    """The Clerk address is encoded in the publishable key."""
    match = re.fullmatch(r"pk_(?:test|live)_([A-Za-z0-9+/=_-]+)", publishable_key)
    if not match:
        fail("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY should start with pk_test_ or pk_live_.")
    encoded = match.group(1).rstrip("=")
    return "https://" + base64.b64decode(encoded + "=" * (-len(encoded) % 4)).decode().rstrip("$")


def ensure_service_account(gcloud: Gcloud, name: str) -> str:
    email = f"{name}@{gcloud.project}.iam.gserviceaccount.com"
    if gcloud.read("iam", "service-accounts", "list", f"--filter=email={email}", "--format=value(email)").strip() == "":
        gcloud.run("iam", "service-accounts", "create", name)
        time.sleep(10)  # a new account takes a moment to be usable
    return email


def store_secret(gcloud: Gcloud, name: str, value: str, readers: list[str]) -> None:
    if gcloud.read("secrets", "describe", name) is None:
        gcloud.run("secrets", "create", name, "--replication-policy=automatic", "--data-file=-", stdin=value)
    elif gcloud.read("secrets", "versions", "access", "latest", f"--secret={name}") != value:
        gcloud.run("secrets", "versions", "add", name, "--data-file=-", stdin=value)
    for email in readers:
        gcloud.run("secrets", "add-iam-policy-binding", name, f"--member=serviceAccount:{email}",
                   "--role=roles/secretmanager.secretAccessor", "--format=none")


def service_urls(gcloud: Gcloud, service: str, region: str) -> list[str]:
    """Cloud Run gives each service two addresses."""
    described = gcloud.read("run", "services", "describe", service, f"--region={region}", "--format=json")
    if described is None:
        return []
    annotations = json.loads(described)["metadata"].get("annotations", {})
    return json.loads(annotations.get("run.googleapis.com/urls", "[]"))


def env_flag(values: dict[str, str]) -> str:
    return "--set-env-vars=^|^" + "|".join(f"{k}={v}" for k, v in values.items())


def status_of(url: str, body: dict | None = None) -> int:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return response.status
    except urllib.error.HTTPError as err:
        return err.code


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy the app to Google Cloud Run.")
    parser.add_argument("--project", required=True, help="Google Cloud project ID")
    parser.add_argument("--region", default="us-central1")
    parser.add_argument("--only", choices=["frontend", "backend"], help="rebuild and deploy just one part")
    parser.add_argument("--no-guests", action="store_true", help="require everyone to sign in")
    parser.add_argument("--env-dir", type=Path, default=ROOT, help="folder holding the .env files (default: this repo)")
    parser.add_argument("--check", action="store_true", help="test the settings and the database, then stop")
    args = parser.parse_args()

    settings = load_settings(args.env_dir)
    publishable_key = first(settings, "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY")
    issuer = clerk_issuer(publishable_key)
    clerk_secret, google_key = first(settings, "CLERK_SECRET_KEY"), first(settings, "GOOGLE_API_KEY")
    if publishable_key.split("_")[1] != clerk_secret.split("_")[1]:
        fail("the two Clerk keys are from different instances (one is test, one is live).")
    if args.only != "frontend":
        missing = [name for name in INDEX_FILES if not (ROOT / "backend" / name).exists()]
        if missing:
            fail(f"backend/{missing[0]} is missing. Build the DSM-5 index first (see DEPLOY.md).")
    print("Testing the database...")
    mongodb_uri = working_mongodb_uri(settings)
    print("Database: ok")
    if args.check:
        return

    gcloud = Gcloud(args.project)
    number = (gcloud.read("projects", "describe", args.project, "--format=value(projectNumber)") or "").strip()
    if not number:
        fail(f"project {args.project} was not found.")
    # These addresses are fixed by the names, so each part can be told the other's before it exists.
    backend_url = f"https://{BACKEND}-{number}.{args.region}.run.app"
    frontend_url = f"https://{FRONTEND}-{number}.{args.region}.run.app"

    print("Preparing the project...")
    gcloud.run("services", "enable", *(f"{api}.googleapis.com" for api in APIS))
    if gcloud.read("artifacts", "repositories", "describe", IMAGE_REPO, f"--location={args.region}") is None:
        gcloud.run("artifacts", "repositories", "create", IMAGE_REPO, f"--location={args.region}",
                   "--repository-format=docker")
    with tempfile.NamedTemporaryFile("w", suffix=".json") as policy:
        json.dump(CLEANUP_POLICY, policy)
        policy.flush()
        gcloud.run("artifacts", "repositories", "set-cleanup-policies", IMAGE_REPO, f"--location={args.region}",
                   f"--policy={policy.name}", "--no-dry-run", "--format=none")

    backend_account = ensure_service_account(gcloud, BACKEND)
    frontend_account = ensure_service_account(gcloud, f"{FRONTEND}-frontend")

    print("Storing the keys in Secret Manager...")
    prefix = "aicounselling-"
    store_secret(gcloud, prefix + "mongodb-uri", mongodb_uri, [backend_account, frontend_account])
    store_secret(gcloud, prefix + "google-api-key", google_key, [backend_account])
    store_secret(gcloud, prefix + "clerk-secret-key", clerk_secret, [frontend_account])
    frontend_secrets = {"MONGODB_URI": "mongodb-uri", "CLERK_SECRET_KEY": "clerk-secret-key"}
    if settings.get("CLERK_WEBHOOK_SIGNING_SECRET"):
        store_secret(gcloud, prefix + "clerk-webhook-secret", settings["CLERK_WEBHOOK_SIGNING_SECRET"][0],
                     [frontend_account])
        frontend_secrets["CLERK_WEBHOOK_SIGNING_SECRET"] = "clerk-webhook-secret"
    # This key has to stay the same between deploys, so an existing one is kept.
    hash_name = prefix + "safety-hash-key"
    hash_key = (settings.get("SAFETY_HASH_KEY") or [None])[0]
    if hash_key is None and gcloud.read("secrets", "describe", hash_name):
        hash_key = gcloud.read("secrets", "versions", "access", "latest", f"--secret={hash_name}")
    store_secret(gcloud, hash_name, hash_key or secrets.token_hex(32), [backend_account])

    def secret_flag(names: dict[str, str]) -> str:
        return "--set-secrets=" + ",".join(f"{k}={prefix}{v}:latest" for k, v in names.items())

    images = f"{args.region}-docker.pkg.dev/{args.project}/{IMAGE_REPO}"
    tag = time.strftime("%Y%m%d-%H%M%S")
    guests = "false" if args.no_guests else "true"
    shared = {"GUEST_ACCESS": guests, "MONGO_DB": (settings.get("MONGO_DB") or ["coach"])[0]}

    if args.only != "backend":
        print("Building and deploying the frontend (a few minutes)...")
        image = f"{images}/frontend:{tag}"
        gcloud.run("builds", "submit", ".", "--config=cloudbuild.frontend.yaml", "--ignore-file=.gcloudignore.frontend",
                   f"--substitutions=_IMAGE={image},_BACKEND_URL={backend_url},_CLERK_PUBLISHABLE_KEY={publishable_key}")
        gcloud.run("run", "deploy", FRONTEND, f"--image={image}", f"--region={args.region}",
                   f"--service-account={frontend_account}", "--allow-unauthenticated", "--cpu=1", "--memory=512Mi",
                   "--min-instances=0", "--max-instances=1", "--cpu-boost", env_flag(shared),
                   secret_flag(frontend_secrets))

    if args.only != "frontend":
        print("Building and deploying the backend (15 to 25 minutes the first time)...")
        image = f"{images}/backend:{tag}"
        origins = sorted({frontend_url, *service_urls(gcloud, FRONTEND, args.region)})
        gcloud.run("builds", "submit", ".", f"--tag={image}", "--timeout=3000s")
        gcloud.run("run", "deploy", BACKEND, f"--image={image}", f"--region={args.region}",
                   f"--service-account={backend_account}", "--allow-unauthenticated", "--cpu=2", "--memory=4Gi",
                   "--concurrency=4", "--min-instances=0", "--max-instances=1", "--timeout=300", "--cpu-boost",
                   env_flag({**shared, "CLERK_ISSUER": issuer, "ALLOWED_ORIGINS": ",".join(origins)}),
                   secret_flag({"MONGODB_URI": "mongodb-uri", "GOOGLE_API_KEY": "google-api-key",
                                "SAFETY_HASH_KEY": "safety-hash-key"}))

    print("Checking the site...")
    checks = {
        "sign-in page": (status_of(f"{frontend_url}/sign-in"), 200),
        "backend": (status_of(f"{backend_url}/"), 200),
        "backend refuses callers with no login": (status_of(f"{backend_url}/respond", {"message": "hi"}), 401),
    }
    for name, (got, wanted) in checks.items():
        print(f"  {name}: {'ok' if got == wanted else f'expected {wanted}, got {got}'}")
    print(f"\nSite:    {frontend_url}\nBackend: {backend_url}")
    if any(got != wanted for got, wanted in checks.values()):
        fail("the deploy finished, but a check failed.")


if __name__ == "__main__":
    main()
