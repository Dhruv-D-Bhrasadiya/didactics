from backend.agents.solver_agent import run_solver_agent
from backend.schemas.solver_schema import ApproachSolution
from backend.services.leetcode_source import fetch_problem
from backend.tests.test_leetcode_source import str_prompt
from backend.services.save_agent_output import save_any_schema_md

with open('leetcode_question.txt', 'r', encoding='utf-8') as f:
    leetcode_question = f.read()

agent_1_str_input = str_prompt(leetcode_question)

agent_1_output = run_solver_agent(agent_1_str_input, "java")

save_any_schema_md(agent_1_output)

print(agent_1_output)

type(agent_1_output)

print(agent_1_output.model_fields_set)

# Loop through all approaches
for approach in agent_1_output.approaches:
    print(f"Tier: {approach.approach_tier}")
    print(f"Name: {approach.approach_name}")
    print(f"Time: {approach.time_complexity} | Space: {approach.space_complexity}")
    print(f"Code:\n{approach.code}")
    print("-" * 40)