import unittest
from pathlib import Path
from unittest.mock import patch

from tools.manim_runner import render_manim_video


class ManimRunnerTests(unittest.TestCase):
    @patch("tools.manim_runner.subprocess.run")
    def test_quality_render_does_not_open_preview_player(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = "rendered"
        run.return_value.stderr = ""

        result = render_manim_video(
            Path("scene.py"), Path("media"), quality="qh"
        )

        command = run.call_args.args[0]
        self.assertIn("-qh", command)
        self.assertFalse(any(argument.startswith("-p") for argument in command))
        self.assertEqual(result, (True, "rendered"))


if __name__ == "__main__":
    unittest.main()
