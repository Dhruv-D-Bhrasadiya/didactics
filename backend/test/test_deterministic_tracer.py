from backend.schemas.solver_schema import ApproachSolution, EdgeCase, SolverOutput
from backend.services.deterministic_tracer import (
    parse_leetcode_input,
    values_match,
    verify_solver_output,
)


TWO_SUM_PROBLEM = {
    "examples": [
        {"example_number": 1, "input": "nums = [2,7,11,15], target = 9", "output": "[0,1]"},
        {"example_number": 2, "input": "nums = [3,2,4], target = 6", "output": "[1,2]"},
    ]
}


def test_parse_leetcode_input_handles_nested_and_strings():
    args, err = parse_leetcode_input('matrix = [[1,2],[3,4]], s = "a,b", flag = true')
    assert not err
    assert args == [("matrix", [[1, 2], [3, 4]]), ("s", "a,b"), ("flag", True)]


def test_values_match_distinguishes_bool_and_int():
    assert values_match([0, 1], [0, 1]) is True
    assert values_match(True, 1) is False
    assert values_match(1.000001, 1.0) is True


def test_tracer_verifies_python_and_captures_trace():
    code = (
        "class Solution:\n"
        "    def twoSum(self, nums: list[int], target: int) -> list[int]:\n"
        "        seen = {}\n"
        "        for i, n in enumerate(nums):\n"
        "            if target - n in seen:\n"
        "                return [seen[target - n], i]\n"
        "            seen[n] = i\n"
        "        return []\n"
    )
    solver = SolverOutput(
        approaches=[ApproachSolution(
            approach_tier="Optimal Solution",
            approach_name="Hash Map",
            code=code,
            time_complexity="O(N)",
            space_complexity="O(N)",
        )],
        edge_cases=[EdgeCase(
            Example_number=3, Input="nums = [3,3], target = 6", Output="[0,1]", Explanation="Duplicates."
        )],
    )
    report = verify_solver_output(1, TWO_SUM_PROBLEM, solver, "python")
    assert report.all_passed is True
    assert report.examples_verified is True
    assert report.edge_cases_verified is True
    assert len(report.sample_trace_summary()) > 0


def test_tracer_detects_wrong_answer_and_bad_edge_case():
    bad_code = (
        "class Solution:\n"
        "    def twoSum(self, nums: list[int], target: int) -> list[int]:\n"
        "        return [0, 0]\n"
    )
    solver = SolverOutput(
        approaches=[ApproachSolution(
            approach_tier="Brute Force",
            approach_name="Broken",
            code=bad_code,
            time_complexity="O(1)",
            space_complexity="O(1)",
        )],
        edge_cases=[EdgeCase(
            Example_number=3, Input="nums = [3,3], target = 6", Output="[0,1]", Explanation="Duplicates."
        )],
    )
    report = verify_solver_output(1, TWO_SUM_PROBLEM, solver, "python")
    assert report.all_passed is False
    assert "wrong_answer" in report.to_solver_feedback()


def test_tracer_verifies_java_cpp_and_c():
    cases = [
        (
            "java",
            "class Solution {\n"
            "    public int[] twoSum(int[] nums, int target) {\n"
            "        Map<Integer,Integer> m = new HashMap<>();\n"
            "        for (int i = 0; i < nums.length; i++) {\n"
            "            int need = target - nums[i];\n"
            "            if (m.containsKey(need)) return new int[]{m.get(need), i};\n"
            "            m.put(nums[i], i);\n"
            "        }\n"
            "        return new int[]{};\n"
            "    }\n"
            "}\n",
        ),
        (
            "c++",
            "class Solution {\n"
            "public:\n"
            "    vector<int> twoSum(vector<int>& nums, int target) {\n"
            "        unordered_map<int,int> m;\n"
            "        for (int i = 0; i < (int)nums.size(); i++) {\n"
            "            int need = target - nums[i];\n"
            "            if (m.count(need)) return {m[need], i};\n"
            "            m[nums[i]] = i;\n"
            "        }\n"
            "        return {};\n"
            "    }\n"
            "};\n",
        ),
        (
            "c",
            "int* twoSum(int* nums, int numsSize, int target, int* returnSize) {\n"
            "    int* res = (int*)malloc(2 * sizeof(int));\n"
            "    *returnSize = 2;\n"
            "    for (int i = 0; i < numsSize; i++) {\n"
            "        for (int j = i + 1; j < numsSize; j++) {\n"
            "            if (nums[i] + nums[j] == target) { res[0] = i; res[1] = j; return res; }\n"
            "        }\n"
            "    }\n"
            "    *returnSize = 0; return NULL;\n"
            "}\n",
        ),
    ]
    for lang, code in cases:
        solver = SolverOutput(
            approaches=[ApproachSolution(
                approach_tier="Optimal Solution",
                approach_name="Two Sum",
                code=code,
                time_complexity="O(N)",
                space_complexity="O(N)",
            )],
            edge_cases=[EdgeCase(
                Example_number=3, Input="nums = [3,3], target = 6", Output="[0,1]", Explanation="Duplicates."
            )],
        )
        report = verify_solver_output(1, TWO_SUM_PROBLEM, solver, lang)
        assert report.sandbox_available is True
        assert report.all_passed is True, f"{lang} failed: {report.to_solver_feedback()}"
