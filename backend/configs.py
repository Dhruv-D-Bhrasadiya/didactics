import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")
load_dotenv(BASE_DIR / ".env")

OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# LLM providers & defaults (default: gemini, fallback: groq -> openai)
# ---------------------------------------------------------------------------
DEFAULT_LLM_PROVIDER = os.getenv("DEFAULT_LLM_PROVIDER", "gemini").strip().lower()
LLM_FALLBACK_ORDER = [
    item.strip().lower()
    for item in os.getenv("LLM_FALLBACK_ORDER", "gemini,groq,openai").split(",")
    if item.strip()
]

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")

# ---------------------------------------------------------------------------
# TTS / Audio providers & defaults (default: gtts)
# ---------------------------------------------------------------------------
DEFAULT_TTS_PROVIDER = os.getenv("DEFAULT_TTS_PROVIDER", "gtts").strip().lower()
TTS_FALLBACK_TO_GTTS = os.getenv("TTS_FALLBACK_TO_GTTS", "true").strip().lower() in {
    "1", "true", "yes", "on"
}

ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
DEFAULT_ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "cBTYF7NiJbR8Bvmdeuse")
DEFAULT_ELEVENLABS_MODEL_ID = os.getenv("ELEVENLABS_MODEL_ID", "eleven_v4")

DEFAULT_OPENAI_TTS_MODEL = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
DEFAULT_OPENAI_TTS_VOICE = os.getenv("OPENAI_TTS_VOICE", "alloy")

DEFAULT_GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
DEFAULT_GEMINI_TTS_VOICE = os.getenv("GEMINI_TTS_VOICE", "Kore")

# ---------------------------------------------------------------------------
# Deterministic tracer sandbox & rendering / concurrency settings
# ---------------------------------------------------------------------------
TRACER_TIMEOUT_SECONDS = float(os.getenv("TRACER_TIMEOUT_SECONDS", "5.0"))
TRACER_MEMORY_LIMIT_MB = int(os.getenv("TRACER_MEMORY_LIMIT_MB", "512"))
TRACER_MAX_TRACE_STEPS = int(os.getenv("TRACER_MAX_TRACE_STEPS", "60"))

ANIMATOR_MAX_WORKERS = max(1, int(os.getenv("ANIMATOR_MAX_WORKERS", "3")))
MANIM_RENDER_TIMEOUT_SECONDS = float(os.getenv("MANIM_RENDER_TIMEOUT_SECONDS", "300.0"))
DEFAULT_RENDER_QUALITY = os.getenv("MANIM_QUALITY", "ql").strip().lower()
DEFAULT_MUX_MODE = os.getenv("MUX_MODE", "external").strip().lower()

# ---------------------------------------------------------------------------
# Observability: LangSmith & Langfuse
# ---------------------------------------------------------------------------
LANGSMITH_TRACING = os.getenv("LANGSMITH_TRACING", os.getenv("LANGCHAIN_TRACING_V2", "false")).strip().lower() in {
    "1", "true", "yes", "on"
}
LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY", os.getenv("LANGCHAIN_API_KEY", ""))
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", os.getenv("LANGCHAIN_PROJECT", "didactics"))
LANGSMITH_ENDPOINT = os.getenv("LANGSMITH_ENDPOINT", os.getenv("LANGCHAIN_ENDPOINT", "https://api.smith.langchain.com"))

LANGFUSE_ENABLED = os.getenv("LANGFUSE_ENABLED", "false").strip().lower() in {
    "1", "true", "yes", "on"
}
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
LANGFUSE_HOST = os.getenv("LANGFUSE_HOST", os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"))
