import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")
load_dotenv(BASE_DIR / ".env")

OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
DEFAULT_ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "cBTYF7NiJbR8Bvmdeuse")
DEFAULT_ELEVENLABS_MODEL_ID = os.getenv("ELEVENLABS_MODEL_ID", "eleven_v4")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# Langfuse v5 observability
LANGFUSE_ENABLED = os.getenv("LANGFUSE_ENABLED", "true").strip().lower() in {
    "1", "true", "yes", "on",
}
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
LANGFUSE_BASE_URL = os.getenv(
    "LANGFUSE_BASE_URL",
    os.getenv("LANGFUSE_HOST", "https://jp.cloud.langfuse.com"),
)
LANGFUSE_ENVIRONMENT = os.getenv("LANGFUSE_ENVIRONMENT", "default")
LANGFUSE_RELEASE = os.getenv("LANGFUSE_RELEASE", "")

# Prompt (system + user) and response cache
LLM_CACHE_ENABLED = os.getenv("LLM_CACHE_ENABLED", "true").strip().lower() in {
    "1", "true", "yes", "on",
}
LLM_CACHE_DIR = Path(os.getenv("LLM_CACHE_DIR", str(OUTPUT_DIR / ".llm_cache")))
LLM_CACHE_TTL_SECONDS = int(os.getenv("LLM_CACHE_TTL_SECONDS", "0"))  # 0 = never expire

# Quota / cost safety guardrails
MAX_LLM_CALLS_PER_RUN = max(1, int(os.getenv("MAX_LLM_CALLS_PER_RUN", "35")))
MAX_REVIEW_FRAMES = max(1, min(10, int(os.getenv("MAX_REVIEW_FRAMES", "8"))))
MANIM_RENDER_TIMEOUT_SECONDS = float(os.getenv("MANIM_RENDER_TIMEOUT_SECONDS", "300"))
