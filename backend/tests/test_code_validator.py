import shutil
import unittest

from tools.code_validator import run_validation_program


class CodeValidatorTests(unittest.TestCase):
    def test_python_program_passes_matching_json_outputs(self):
        result = run_validation_program(
            "python",
            "import json\nprint(json.dumps([[1, 2], 3]))\n",
            [[1, 2], 3],
        )

        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["case_count"], 2)

    def test_python_program_reports_mismatched_outputs(self):
        result = run_validation_program(
            "python",
            "print('[[1]]')\n",
            [[2]],
        )

        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["mismatches"][0]["expected"], [2])
        self.assertEqual(result["mismatches"][0]["actual"], [1])

    def test_python_program_must_emit_a_json_array(self):
        result = run_validation_program(
            "python",
            "print('not json')\n",
            [],
        )

        self.assertEqual(result["status"], "failed")
        self.assertIn("JSON result array", result["reason"])

    def test_python_program_times_out(self):
        result = run_validation_program(
            "python",
            "while True:\n    pass\n",
            [],
            timeout_seconds=0.2,
        )

        self.assertEqual(result["status"], "failed")
        self.assertIn("timed out", result["reason"])

    def test_python_program_output_is_bounded(self):
        result = run_validation_program(
            "python",
            "print('x' * 1000000)\n",
            [],
        )

        self.assertEqual(result["status"], "failed")
        self.assertIn("64 KiB limit", result["reason"])

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("java"),
        "Java compiler/runtime is unavailable",
    )
    def test_java_program_compiles_and_passes(self):
        result = run_validation_program(
            "java",
            (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                "        System.out.println(\"[[1,2]]\");\n"
                "    }\n"
                "}\n"
            ),
            [[1, 2]],
        )

        self.assertEqual(result["status"], "passed")

    @unittest.skipUnless(shutil.which("node"), "Node.js runtime is unavailable")
    def test_javascript_program_passes(self):
        result = run_validation_program(
            "javascript",
            "console.log(JSON.stringify([[1, 2]]));\n",
            [[1, 2]],
        )

        self.assertEqual(result["status"], "passed")

    def test_unknown_language_is_rejected(self):
        with self.assertRaises(ValueError):
            run_validation_program("ruby", "puts '[]'", [])


if __name__ == "__main__":
    unittest.main()
