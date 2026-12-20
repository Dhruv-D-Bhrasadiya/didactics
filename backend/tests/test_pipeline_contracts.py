import unittest

from agents.pipeline import _validate_source_examples, _validate_test_case_output
from schemas import (
    ApproachSolution,
    GeneratedTestCase,
    SolverOutput,
    TestCaseOutput,
    ValidationProgram,
)


class PipelineContractTests(unittest.TestCase):
    def test_validation_program_must_include_the_solver_approach(self):
        approach = ApproachSolution(
            approach_tier="Optimal",
            approach_name="Direct scan",
            core_invariant="The scan visits every input once.",
            intuition_and_logic="Scan and return.",
            code="def solve():\n    return 1",
            code_walkthrough="Return the result.",
            time_complexity="O(1)",
            time_complexity_explanation="One return.",
            space_complexity="O(1)",
            space_complexity_explanation="No extra storage.",
            dry_runs=[],
        )
        solver_output = SolverOutput(
            problem_number=1,
            problem_title="Example",
            language="python",
            question_explanation="Example problem.",
            basic_intuition="Return one.",
            visual_example_summary="One value.",
            approaches=[approach],
        )
        test_output = TestCaseOutput(
            test_cases=[
                GeneratedTestCase(
                    case_name="Edge",
                    arguments=[],
                    expected_output=1,
                    explanation="Single result.",
                )
            ],
            validation_programs=[
                ValidationProgram(
                    approach_index=1,
                    source_code="print('[1]')",
                )
            ],
        )

        with self.assertRaisesRegex(ValueError, "must include the matching solution code"):
            _validate_test_case_output(test_output, solver_output, {})

    def test_fetched_examples_must_be_present_with_exact_outputs(self):
        test_output = TestCaseOutput(
            test_cases=[
                GeneratedTestCase(
                    case_name="Example 1",
                    source_example_number=1,
                    arguments=[[1]],
                    expected_output=[1],
                    explanation="Fetched example.",
                )
            ],
            validation_programs=[],
        )

        _validate_source_examples(test_output, [{"output": "[1]"}])

    def test_missing_fetched_example_is_rejected(self):
        test_output = TestCaseOutput(
            test_cases=[
                GeneratedTestCase(
                    case_name="Edge case",
                    arguments=[[]],
                    expected_output=[],
                    explanation="Empty input.",
                )
            ],
            validation_programs=[],
        )

        with self.assertRaisesRegex(ValueError, "every fetched LeetCode example"):
            _validate_source_examples(test_output, [{"output": "[1]"}])

    def test_changed_fetched_example_output_is_rejected(self):
        test_output = TestCaseOutput(
            test_cases=[
                GeneratedTestCase(
                    case_name="Example 1",
                    source_example_number=1,
                    arguments=[[1]],
                    expected_output=[2],
                    explanation="Fetched example.",
                )
            ],
            validation_programs=[],
        )

        with self.assertRaisesRegex(ValueError, "does not preserve the fetched output"):
            _validate_source_examples(test_output, [{"output": "[1]"}])


if __name__ == "__main__":
    unittest.main()
