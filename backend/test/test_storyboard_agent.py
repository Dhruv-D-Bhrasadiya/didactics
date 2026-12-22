from backend.agents.storyboard_agent import run_storyboard_agent
from backend.services.save_agent_output import save_any_schema_md

with open('agent_2_output.json', 'r', encoding='utf-8') as f:
    agent_2_output = f.read()

with open('agent_1_output.json', 'r', encoding='utf-8') as f:
    agent_1_output = f.read()

agent_3_output = run_storyboard_agent(agent_2_output, agent_1_output)

save_any_schema_md(agent_3_output)

agent_3_output