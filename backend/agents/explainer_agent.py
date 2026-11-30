from pathlib import Path

from backend.agents.llm_factory import build_gemini_model
from backend.schema.explainer_schema import ExplainerSchema

class ExplainerAgent:
    def __init__(self):
        self.model = build_gemini_model(ExplainerSchema)
        self.system_prompt = Path("backend/prompt/explainer_prompt.md").read_text(encoding="utf-8")

    def run(self, user_prompt):
        # print(self.model.bound.first.get_num_tokens(self.system_prompt) + self.model.bound.first.get_num_tokens(user_prompt))

        return self.model.invoke([("system", self.system_prompt),("human", user_prompt),])