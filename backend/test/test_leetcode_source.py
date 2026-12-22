import json
from services.leetcode_source import fetch_problem

# Fetch problem from LeetCode 
leetcode_question = fetch_problem(142, language="java")

print(leetcode_question.keys())

# Print the fetched question keys 
def print_keys():
    print(f"Problem Number:- {leetcode_question['problem_number']} \n")
    print(f"Name:- {leetcode_question['name']} \n")
    print(f"Difficulty:- {leetcode_question['difficulty']} \n")
    print(f"Description:- {leetcode_question['description']} \n")
    # print(f"Examples:- {leetcode_question['examples']} \n")

    for example in leetcode_question['examples']:
        print(f"Example Number:- {example['example_number']} \n")
        print(f"Input:- {example['input']} \n")
        print(f"Output:- {example['output']} \n")
        print(f"Explanation:- {example['explanation']} \n")
        print(f"Image:- {example['image']} \n")

    print(f"Constraints:- {leetcode_question['constraints']} \n")
    print(f"Similar Questions:- {leetcode_question['similar_questions']} \n")
    print(f"Topics:- {leetcode_question['topics']} \n")
    print(f"Hints:- {leetcode_question['hints']} \n")
    print(f"Code Template:- {leetcode_question['code_template']} \n")
    print(f"Markdown Path:- {leetcode_question['markdown_path']} \n")

# Dict to JSON (str) conversion 
def json_prompt():
    agent_1_dict_input = {
        "problem_description": leetcode_question.get("description") or "Not fetched",
        "examples": [],
        "code_template": leetcode_question.get("code_template") or "Not fetched",
    }

    for example in leetcode_question.get("examples", []):
        agent_1_dict_input["examples"].append({
            "example_number": (
                example.get("example_number")
                if example.get("example_number") is not None
                else "Not fetched"
            ),
            "input": (
                example.get("input")
                if example.get("input") is not None
                else "Not fetched"
            ),
            "output": (
                example.get("output")
                if example.get("output") is not None
                else "Not fetched"
            ),
            "explanation": (
                example.get("explanation")
                if example.get("explanation") is not None
                else "Not fetched"
            ),
            "image": (
                example.get("image")
                if example.get("image") is not None
                else "Not fetched"
            ),
        })

    agent_1_json_input = json.dumps(agent_1_dict_input, indent=4)

    print(agent_1_dict_input)
    print(agent_1_json_input)

    print(type(agent_1_dict_input))
    print(type(agent_1_json_input))

# String conversion
def str_prompt(leetcode_question):
    # Only give description, example (input, output, explaination, image (if all of these is not None else "Not fetched")), code template
    agent_1_str_input = f"Problem Description:- {leetcode_question['description']} \n"

    for example in leetcode_question['examples']:
        agent_1_str_input += f"Example:- {example['example_number']} \n"
        agent_1_str_input += f"Input:- {example['input']} \n"
        agent_1_str_input += f"Output:- {example['output']} \n"
        agent_1_str_input += f"Explanation:- {example['explanation']} \n"

        if example['image'] is not None:
            agent_1_str_input += f"Image:- {example['image']} \n"
        else:
            agent_1_str_input += f"Image:- Not fetched \n"

    agent_1_str_input += f"Code Template:- {leetcode_question['code_template']} \n"

    agent_1_str_input += f"Constraints:- {leetcode_question['constraints']} \n"

    print(agent_1_str_input)

    print(type(agent_1_str_input))

    return agent_1_str_input

# XML (str) conversion
def xml_prompt():
    examples_xml = ""
    for ex in leetcode_question.get("examples", []):
        # Helper to replace None with "Not fetched"
        ex_input = ex.get("input") if ex.get("input") is not None else "Not fetched"
        ex_output = ex.get("output") if ex.get("output") is not None else "Not fetched"
        ex_explanation = ex.get("explanation") if ex.get("explanation") is not None else "Not fetched"
        ex_image = ex.get("image") if ex.get("image") is not None else "Not fetched"

        examples_xml += f"""  <example number="{ex.get('example_number', '')}">
        <input>{ex_input}</input>
        <output>{ex_output}</output>
        <explanation>{ex_explanation}</explanation>
        <image>{ex_image}</image>
    </example>\n"""

    agent_1_xml_input = f"""<problem>
    <description>
    {leetcode_question.get('description', '')}
    </description>
    <examples>
    {examples_xml.rstrip()}
    </examples>
    <code_template>
    {leetcode_question.get('code_template', '')}
    </code_template>
    </problem>"""

    print(agent_1_xml_input)

    print(type(agent_1_xml_input))

# Save content to file
def save_to_file(content, filename):
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(content)


print_keys()
json_prompt()
str = str_prompt(leetcode_question)
xml_prompt()

save_to_file(str, 'leetcode_question.txt')