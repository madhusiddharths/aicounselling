# --- Convert the models. PyTorch is needed here and nowhere else. ---
FROM python:3.12-slim AS models

ENV PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt requirements-build.txt ./
# CPU-only torch first: the default Linux build pulls in several GB of NVIDIA libraries.
RUN pip install --index-url https://download.pytorch.org/whl/cpu "$(grep '^torch==' requirements-build.txt)" \
    && pip install -r requirements-build.txt

COPY backend/export_models.py ./
RUN python export_models.py


# --- Runtime ---
# Cloud Run reads the image over the network as files are first used, so a small image is what makes a start fast.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

# Backend code plus the prebuilt DSM-5 index (backend/dsm5_*). The PDF itself is not copied.
COPY backend/ ./backend/
RUN python -m compileall -q backend && chmod -R a+rX backend
# After the chmod, which would otherwise store a second copy of these large files in the image.
COPY --from=models /app/models ./backend/models

# The build stops here if the DSM-5 index is missing or out of date, or a model doesn't load for the app's user.
RUN useradd --create-home --uid 10001 app
USER app
WORKDIR /app/backend
RUN python -c "import rag; from process_audio_tone import SpeechProcessor; SpeechProcessor(); print(len(rag.retrieve_chunks('panic attacks')))"

EXPOSE 8000
CMD ["sh", "entrypoint.sh"]
