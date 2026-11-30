from pathlib import Path

from backend.agents.llm_factory import build_gemini_model
from backend.schema.storyboard_schema import StoryboardSchema

class StoryBoardAgent:
    def __init__(self):
        self.model = build_gemini_model(StoryboardSchema)
        self.system_prompt = Path("backend/prompt/storyboard_prompt.md").read_text(encoding="utf-8")

    def run(self, user_prompt):
        # print(self.model.bound.first.get_num_tokens(self.system_prompt) + self.model.bound.first.get_num_tokens(user_prompt))
        
        return self.model.invoke([("system", self.system_prompt),("human", user_prompt),])