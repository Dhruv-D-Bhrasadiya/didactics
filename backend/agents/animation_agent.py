from pathlib import Path
from langchain.agents import create_agent

from backend.agents.llm_factory import build_gemini_model
from backend.schema.animation_schema import AnimationSchema
from backend.tools.registry import build_tools

class AnimationAgent():
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.tools = build_tools(run_id=run_id)

        self.system_prompt = Path("backend/prompt/animation_prompt.md").read_text(encoding="utf-8")
        
        self.model = build_gemini_model()

        self.agent = create_agent(
            model=self.model,
            tools=self.tools,
            system_prompt=self.system_prompt,
            response_format=AnimationSchema,
        )
        

    def run(self, user_prompt):
        # print(self.model.bound.first.get_num_tokens(self.system_prompt) + self.model.bound.first.get_num_tokens(user_prompt))
        
        result = self.agent.invoke(
            {"messages": [("human", user_prompt)]},
            config={"recursion_limit": 50}, 
        )

        return result["structured_response"]