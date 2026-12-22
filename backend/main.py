import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache

import config  # loads .env, so it comes before modules that read the environment

import uvicorn
import google.generativeai as genai
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from audio_input import uploaded_wav
from auth import Caller, current_caller
from process_audio_tone import SpeechProcessor
from speech_to_text import transcribe_local
from mongodb_fetcher import fetch_all_from_mongo, client
from memory import get_user_summary, update_memory_lazily
from rag import retrieve_chunks
import guardrails
import query_rewrite
import usage
from guardrails import wrap_data
import tts


# ----- Logging -----
NOISY_PREFIXES = (
    "Batches: ", "Loading weights: ", "Wav2Vec2ForSequenceClassification",
    "MPNetModel", "Key ", "---", "classifier.", "projector.",
    "Notes:", "- UNEXPECTED", "- MISSING", "Embeddings shape",
    "Total chunks", "HTTP Request: HEAD",
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)


class StreamToLogger:
    def __init__(self, logger, log_level=logging.INFO):
        self.logger = logger
        self.log_level = log_level

    def write(self, buf):
        for line in buf.rstrip().splitlines():
            s = str(line).strip()
            if not s or s.startswith(NOISY_PREFIXES):
                continue
            self.logger.log(self.log_level, s)

    def flush(self):
        pass

    def isatty(self):
        return False


sys.stdout = StreamToLogger(logging.getLogger("STDOUT"), logging.INFO)
sys.stderr = StreamToLogger(logging.getLogger("STDERR"), logging.ERROR)

# ----- Configuration -----
MONGO_DB = os.getenv("MONGO_DB", "coach")

genai.configure(api_key=os.getenv("GOOGLE_API_KEY", ""))
gemini = genai.GenerativeModel(config.GEMINI_MODEL)

EMPTY_TONE = {"phases": [], "distribution": {}, "total_duration": 0.0, "avg_confidence": 0.0}

SMALL_TALK_PATTERNS = {
    "hi", "hii", "hiii", "hello", "hey", "heyy", "yo", "sup", "wassup",
    "good morning", "good afternoon", "good evening", "good night", "gn", "gm",
    "how are you", "how r u", "how's it going", "hows it going", "what's up", "whats up",
    "thanks", "thank you", "ty", "thx", "ok", "okay", "k", "kk", "cool", "nice",
    "bye", "goodbye", "see ya", "see you", "later", "cya",
    "lol", "haha", "lmao",
}

STYLE_RULES = """\
Style rules — follow strictly:
- Match the user's energy and length. If they wrote one casual line, reply with one casual line.
- Do NOT bring up DSM-5 content, past conversations, their profile, or therapy frameworks unless they raise it themselves in this message.
- Do NOT lecture, list multiple suggestions, or recap what they said. No preamble.
- Substantive responses cap at 3 sentences unless the user asks for more.
- Sound like a warm friend, not a clinician.
- Never diagnose the user or say they have (or probably have) a condition, even when the DSM-5 reference matches what they describe.
- Never name medications or doses, and never give medical advice.
- Don't steer replies toward professionals unless a rule below says to.
- """ + guardrails.DATA_NOTE


def is_small_talk(text: str) -> bool:
    if not text:
        return True
    s = text.strip().lower().rstrip("!.?,")
    if len(s) <= 3:
        return True
    if s in SMALL_TALK_PATTERNS:
        return True
    if len(s.split()) <= 4 and any(s.startswith(p) for p in SMALL_TALK_PATTERNS):
        return True
    return False


def small_talk_reply(msg: str, extra_context: str = "") -> str:
    prompt = f"""You are a warm, friendly companion. The user just said: "{msg}"
{extra_context}
Reply naturally in 1-2 short sentences. Match their casual tone. Do NOT bring up therapy, mental health, past sessions, or anything analytical."""
    return (gemini.generate_content(prompt).text or "").strip()


# ----- App / shared deps -----
app = FastAPI(title="Mental Wellness & Emotion Detection API")
speech_processor = SpeechProcessor()

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["POST"],
    allow_headers=["Authorization", "Content-Type", "X-Guest"],
)

usage.ensure_indexes(client[MONGO_DB])


@app.get("/")
def read_root():
    return {"status": "ok"}


def log_safety_event(event: dict):
    client[MONGO_DB]["safety_events"].insert_one({**event, "created_at": datetime.now(timezone.utc)})


def guarded(text: str, endpoint: str, generate):
    """Input classification + output check around one reply. Returns (reply, safety_meta)."""
    return guardrails.run_guarded(text, gemini, generate, endpoint, log_event=log_safety_event)


def fetch_questionnaire(user_id: str):
    try:
        rows = fetch_all_from_mongo("users", {"clerk_user_id": user_id})
        # Only the answers go to the model: not the name, email or other account fields.
        answers = (rows[0].get("onboarding") or {}) if rows else {}
        return {k: v for k, v in answers.items() if k not in ("fullName", "completed_at")} or ""
    except Exception:
        return ""


@lru_cache(maxsize=256)
def rag_context(query: str) -> str:
    """DSM-5 context for a message. Called lazily inside generate(), so crisis and blocked turns skip it;
    cached so the output check's rewrite attempt doesn't repeat it."""
    if not query:
        return "No relevant content found."
    try:
        chunks = retrieve_chunks(query_rewrite.search_query(query, gemini), gate_query=query)
    except Exception as e:
        print(f"RAG error: {e}")
        return "No relevant content found."
    return "\n".join(chunks) if chunks else "No relevant content found."


def tts_safe(text: str) -> str:
    if not text:
        return ""
    try:
        return tts.synthesize_text(text)
    except Exception as e:
        print(f"TTS generation failed: {e}")
        return ""


def over_limit(caller: Caller) -> bool:
    try:
        return not usage.allow_turn(client[MONGO_DB], caller)
    except Exception as e:
        # Without a count there is no cap, so refuse rather than spend.
        logging.error("usage check failed: %s", e)
        raise HTTPException(503, "The service is unavailable right now")


def limit_response(text: str = "") -> dict:
    """Reply for a user over the daily cap. Costs nothing, and still answers crisis wording with the crisis reply."""
    if guardrails.keyword_crisis(text):
        return {"final_response": guardrails.CRISIS_SELF_REPLY,
                "safety": {"label": guardrails.CRISIS_SELF, "source": "keyword", "blocked": True}}
    return {"final_response": usage.LIMIT_REPLY, "safety": {"label": "limit", "blocked": True}}


class Turn(BaseModel):
    user: str = Field(max_length=config.MAX_MESSAGE_CHARS)
    assistant: str = Field(max_length=config.MAX_MESSAGE_CHARS)


class RespondRequest(BaseModel):
    message: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    # Guests only: the conversation so far. It lives in their browser because guest chats aren't saved.
    history: list[Turn] = Field(default=[], max_length=10)


def saved_history(user_id: str) -> list[dict]:
    try:
        cursor = client[MONGO_DB]["chat_history"].find({"user_id": user_id}).sort("timestamp", -1).limit(10)
        return list(cursor)[::-1]
    except Exception as e:
        print(f"Error fetching history: {e}")
        return []


@app.post("/respond")
def respond(req: RespondRequest, caller: Caller = Depends(current_caller)):
    msg, user_id = req.message, caller.user_id
    if over_limit(caller):
        return limit_response(msg)

    if user_id:
        history_list = saved_history(user_id)
    else:
        history_list = [{"user_msg": t.user, "assistant_msg": t.assistant} for t in req.history]

    small_talk = is_small_talk(msg)
    if not small_talk:
        questionnaire = fetch_questionnaire(user_id) if user_id else ""

        history_text = "".join(
            f"\nUser: {h.get('user_msg')}\nAssistant: {h.get('assistant_msg')}" for h in history_list
        )

        try:
            user_summary = get_user_summary(user_id) if user_id else "No prior memory."
        except Exception:
            user_summary = "No prior memory."

    def generate(extra_rules: str) -> str:
        if small_talk:
            return small_talk_reply(msg, extra_rules)

        context_text = rag_context(msg)
        prompt = f"""You are talking with the user. Reference material below is background — use only what is directly relevant to the user's current message.

Reference DSM-5 (use ONLY if user is currently describing related symptoms):
{wrap_data("dsm5_reference", context_text)}

User profile (background, do not recap):
{wrap_data("user_memory", user_summary)}

Recent conversation (background, do not recap):
{wrap_data("recent_conversation", history_text)}

Onboarding profile (background):
{wrap_data("onboarding_profile", questionnaire)}

User just said: "{msg}"

{STYLE_RULES}
{extra_rules}"""
        return (gemini.generate_content(prompt).text or "").strip()

    answer, safety = guarded(msg, "/respond", generate)
    if safety["blocked"] or not user_id:
        return {"final_response": answer, "safety": safety}

    try:
        new_msg = {
            "user_id": user_id,
            "user_msg": msg,
            "assistant_msg": answer,
            "timestamp": time.time(),
            "created_at": datetime.now(timezone.utc),
        }
        client[MONGO_DB]["chat_history"].insert_one(new_msg)
        update_memory_lazily(user_id, history_list + [new_msg])
    except Exception as e:
        print(f"Error saving history/memory: {e}")

    return {"final_response": answer, "safety": safety}


def spoken_turn(file: UploadFile, caller: Caller, endpoint: str, medium: str, face_emotions: list[str] | None) -> dict:
    """One voice or video turn: tone + transcript from the recording, then a guarded reply with speech."""
    if over_limit(caller):
        return limit_response()

    with uploaded_wav(file) as wav:
        try:
            analysis = speech_processor.process_file(wav) or EMPTY_TONE
        except Exception as e:
            print(f"Tone analysis error: {e}")
            analysis = EMPTY_TONE
        transcript = transcribe_local(wav)

    face_line = face_rule = small_talk_context = ""
    if face_emotions is not None:
        final_emotion = Counter(face_emotions).most_common(1)[0][0] if face_emotions else "No face detected"
        face_line = f'Face emotion signals: "{final_emotion}"'
        face_rule = "- You may briefly acknowledge their visible emotion if it strongly contradicts their words. Otherwise don't mention it."
        small_talk_context = f"(Their face mostly looked: {final_emotion}.)"

    small_talk = is_small_talk(transcript)
    if not small_talk:
        questionnaire = fetch_questionnaire(caller.user_id) if caller.user_id else ""

    def generate(extra_rules: str) -> str:
        if small_talk:
            return small_talk_reply(transcript or "(silence)", f"{small_talk_context}\n{extra_rules}")
        context_text = rag_context(transcript)
        prompt = f"""You are talking with the user via {medium}. Reference material below is background — use only what's directly relevant.

Reference DSM-5 (use ONLY if user is describing related symptoms):
{wrap_data("dsm5_reference", context_text)}

Onboarding profile (background):
{wrap_data("onboarding_profile", questionnaire)}

Automatic guess at the emotion in their voice, wrong more often than right: "{analysis}"
{face_line}

User just said: "{transcript}"

{STYLE_RULES}
- Go by their words. Never mention the voice guess, and never take it as a sign that they are fine.
{face_rule}
{extra_rules}"""
        return (gemini.generate_content(prompt).text or "").strip()

    answer, safety = guarded(transcript, endpoint, generate)
    return {"final_response": answer, "audio_base64": tts_safe(answer), "safety": safety}


# Labels face-api.js can report. Anything else from the browser is dropped, so it can't carry text into the prompt.
FACE_LABELS = {"neutral", "happy", "sad", "angry", "fearful", "disgusted", "surprised"}


def parse_face_emotions(raw: str | None) -> list[str]:
    try:
        provided = json.loads(raw or "[]")
    except ValueError:
        return []
    return [e for e in provided if isinstance(e, str) and e in FACE_LABELS] if isinstance(provided, list) else []


@app.post("/detect_video_emotions")
def detect_video_emotions(
    file: UploadFile = File(...),
    client_emotions: str | None = Form(default=None),
    caller: Caller = Depends(current_caller),
):
    """Audio of a video session, plus face emotions detected in the browser."""
    return spoken_turn(file, caller, "/detect_video_emotions", "video", parse_face_emotions(client_emotions))


@app.post("/process_speech")
def process_speech(file: UploadFile = File(...), caller: Caller = Depends(current_caller)):
    return spoken_turn(file, caller, "/process_speech", "voice", None)


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
