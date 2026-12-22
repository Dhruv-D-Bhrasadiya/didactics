from langchain_core.language_models.chat_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from backend.configs import GOOGLE_API_KEY, GEMINI_MODEL, GROQ_API_KEY, GROQ_MODEL

def get_llm(temperature: float = 0.2) -> BaseChatModel:
    if not GOOGLE_API_KEY:
        if not GROQ_API_KEY:
            raise RuntimeError(
                "Both GOOGLE_API_KEY and GROQ_API_KEY are missing in .env."
            )
        # raise RuntimeError(
        #     "GOOGLE_API_KEY is missing. Set it in your .env file before running."
        # )
        return ChatGroq(
                    model=GROQ_MODEL,
                    temperature=temperature,
                    max_retries=2,
                )
    
    return ChatGoogleGenerativeAI(
        model=GEMINI_MODEL,
        google_api_key=GOOGLE_API_KEY,
        temperature=temperature,
    )
