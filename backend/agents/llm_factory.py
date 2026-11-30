from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel
from backend.configs.config import get_settings


def build_gemini_model(
        schema: type[BaseModel] | None = None,
        max_retries: int | None = None
    ):
    
    settings = get_settings()

    api_key = (
        settings.gemini_api_key.get_secret_value()
        if settings.gemini_api_key
        else None
    )

    model = ChatGoogleGenerativeAI(
        model=settings.GEMINI_MODEL,
        api_key=api_key
    )

    if schema:
        model = model.with_structured_output(
            schema,
            method = "json_schema"
        )

    if max_retries:
        model = model.with_retry(stop_after_attempt=max_retries)
    
    return model
