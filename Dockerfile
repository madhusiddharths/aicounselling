FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/.cache/huggingface

WORKDIR /app

# System deps for librosa/pydub audio decoding (libsndfile, ffmpeg).
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# CPU-only torch first: the default Linux build pulls in several GB of NVIDIA libraries that Cloud Run can't use.
RUN pip install --index-url https://download.pytorch.org/whl/cpu "$(grep '^torch==' requirements.txt)" \
    && pip install -r requirements.txt

# Backend code plus the prebuilt DSM-5 index (backend/dsm5_*). The PDF itself is not copied.
COPY backend/ ./backend/

# Bake the models into the image so cold starts don't download them. "import rag" also checks the index:
# the build stops here if it is missing or out of date.
RUN cd backend && python -c "import rag; from process_audio_tone import SpeechProcessor; SpeechProcessor()" \
    && chmod -R a+rX /app

ENV HF_HUB_OFFLINE=1

# Drop privileges
RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000

WORKDIR /app/backend
CMD ["sh", "entrypoint.sh"]
