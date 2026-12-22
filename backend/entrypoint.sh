#!/usr/bin/env sh
set -e

# Cloud Run sets PORT and gives the container Google credentials for Text-to-Speech. Locally, use
# GOOGLE_APPLICATION_CREDENTIALS or `gcloud auth application-default login`.
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
