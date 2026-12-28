from pydantic import BaseModel, Field, field_validator, model_validator

from backend.schemas.teaching_schema import TeachingStageName


class StageNarrationScript(BaseModel):
    """Spoken TTS-ready script for a single canonical teaching stage."""
    stage: TeachingStageName = Field(description="Exact stage matching PedagogyPlanOutput.")
    spoken_script: str = Field(
        description="Natural, engaging, TTS-ready spoken explanation with operators spoken as words."
    )
    pacing_notes: str = Field(
        default="",
        description="Brief pause/emphasis cues (e.g. pause after prediction question).",
    )
    estimated_seconds: float = Field(
        default=20.0,
        description="Estimated spoken duration at normal narration speed (~145 wpm).",
    )

    @field_validator("spoken_script")
    @classmethod
    def check_spoken_operators(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("spoken_script cannot be empty.")
        for symbol in ("!=", "==", "->"):
            if symbol in text:
                raise ValueError(f"Speak operator '{symbol}' as words in TTS narration.")
        return text


class ScriptWriterOutput(BaseModel):
    """Output of the Script Writer Agent."""
    tone: str = Field(default="clear, encouraging, technical tutor")
    scripts: list[StageNarrationScript] = Field(
        description="Ordered narration scripts matching every stage in PedagogyPlanOutput."
    )
    pronunciation_hints: list[str] = Field(
        default_factory=list,
        description="Tricky algorithm/variable terms flagged for TTS pronunciation clarity.",
    )

    @model_validator(mode="after")
    def validate_unique_order(self):
        order = [item.value for item in TeachingStageName]
        names = [item.stage.value for item in self.scripts]
        if len(names) != len(set(names)) or names != sorted(names, key=order.index):
            raise ValueError("Script stages must be unique and follow canonical order.")
        return self
