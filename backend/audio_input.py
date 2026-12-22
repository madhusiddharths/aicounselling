"""Turns an uploaded recording into a short temporary WAV. Recordings are never stored."""
import contextlib
import os
import subprocess
import tempfile

from fastapi import HTTPException, UploadFile

import config


@contextlib.contextmanager
def uploaded_wav(file: UploadFile):
    """Yield the path of a 16 kHz mono WAV holding at most MAX_AUDIO_SECONDS of the upload."""
    data = file.file.read(config.MAX_AUDIO_BYTES + 1)
    if len(data) > config.MAX_AUDIO_BYTES:
        raise HTTPException(413, "Recording is too large")
    if not data:
        raise HTTPException(400, "Recording is empty")

    with tempfile.TemporaryDirectory() as tmp:
        src, wav = os.path.join(tmp, "upload"), os.path.join(tmp, "audio.wav")
        with open(src, "wb") as f:
            f.write(data)
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-protocol_whitelist", "file", "-err_detect", "ignore_err",
            "-i", src, "-vn", "-t", str(config.MAX_AUDIO_SECONDS), "-ac", "1", "-ar", "16000", wav,
        ]
        try:
            subprocess.run(cmd, capture_output=True, timeout=60)
        except subprocess.TimeoutExpired:
            raise HTTPException(400, "Could not read the recording")
        # ffmpeg can fail part-way and still leave usable audio; 44 bytes is an empty WAV header.
        if not os.path.exists(wav) or os.path.getsize(wav) <= 44:
            raise HTTPException(400, "Could not read the recording")
        yield wav
