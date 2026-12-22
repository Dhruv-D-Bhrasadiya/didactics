from backend.agents.teaching_agent import run_teaching_agent
from backend.services.save_agent_output import save_any_schema_md

with open('leetcode_question.txt', 'r', encoding='utf-8') as f:
    agent_1_str_input = f.read()

with open('agent_1_output.json', 'r', encoding='utf-8') as f:
    agent_1_output = f.read()

agent_2_output = run_teaching_agent(agent_1_str_input, agent_1_output)

save_any_schema_md(agent_2_output)

print(agent_2_output)

type(agent_2_output)

