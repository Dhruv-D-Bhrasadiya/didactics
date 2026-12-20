import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any


SUPPORTED_LANGUAGES = {
    "python": ("python", ".py"),
    "java": ("java", ".java"),
    "c": ("c", ".c"),
    "c++": ("cpp", ".cpp"),
    "javascript": ("javascript", ".js"),
}
MAX_OUTPUT_BYTES = 65536


def _minimal_environment() -> dict[str, str]:
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "JAVA_HOME")
    return {key: os.environ[key] for key in allowed if key in os.environ}


def _run_command(
    command: list[str], cwd: Path, timeout_seconds: float
) -> tuple[int | None, str, str]:
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=_minimal_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError:
        return None, "", f"Required executable was not found: {command[0]}"

    if process.stdout is None or process.stderr is None:
        raise RuntimeError("Validation subprocess output pipes were not created.")

    stdout_buffer = bytearray()
    stderr_buffer = bytearray()
    output_exceeded = threading.Event()

    def collect(stream, buffer: bytearray) -> None:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                return
            available = MAX_OUTPUT_BYTES - len(buffer)
            if len(chunk) > available:
                buffer.extend(chunk[:available])
                output_exceeded.set()
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                return
            buffer.extend(chunk)

    stdout_thread = threading.Thread(
        target=collect, args=(process.stdout, stdout_buffer), daemon=True
    )
    stderr_thread = threading.Thread(
        target=collect, args=(process.stderr, stderr_buffer), daemon=True
    )
    stdout_thread.start()
    stderr_thread.start()

    timed_out = False
    try:
        process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
        process.wait()
    stdout_thread.join()
    stderr_thread.join()
    process.stdout.close()
    process.stderr.close()

    stdout = stdout_buffer.decode("utf-8", errors="replace")
    stderr = stderr_buffer.decode("utf-8", errors="replace")
    if timed_out:
        return None, stdout, (
            f"Command timed out after {timeout_seconds:g} seconds.\n{stderr}"
        )
    if output_exceeded.is_set():
        return None, stdout, "Program output exceeded the 64 KiB limit."
    return process.returncode, stdout, stderr


def _commands(language: str, source_path: Path, directory: Path) -> tuple[list[str] | None, list[str], str | None]:
    if language == "python":
        return None, [sys.executable, "-I", str(source_path)], None
    if language == "javascript":
        return None, ["node", str(source_path)], None
    if language == "java":
        return (
            ["javac", str(source_path)],
            ["java", "-cp", str(directory), "Main"],
            None,
        )
    compiler = "gcc" if language == "c" else "g++"
    executable = directory / ("validation.exe" if os.name == "nt" else "validation")
    standard = "-std=c11" if language == "c" else "-std=c++17"
    return (
        [compiler, standard, str(source_path), "-o", str(executable)],
        [str(executable)],
        None,
    )


def run_validation_program(
    language: str,
    source_code: str,
    expected_outputs: list[Any],
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    normalized_language = language.strip().lower()
    language_info = SUPPORTED_LANGUAGES.get(normalized_language)
    if language_info is None:
        raise ValueError(f"Unsupported validation language: {language}")
    runtime, extension = language_info

    runtime_executable = {
        "python": sys.executable,
        "javascript": "node",
        "java": "javac",
        "c": "gcc",
        "cpp": "g++",
    }[runtime]
    if runtime != "python" and shutil.which(runtime_executable) is None:
        return {
            "status": "skipped",
            "passed": None,
            "reason": f"Required {runtime_executable} executable is unavailable.",
        }

    with tempfile.TemporaryDirectory(prefix="leetcode_validation_") as temporary_dir:
        directory = Path(temporary_dir)
        source_name = "Main" + extension if runtime == "java" else "validation" + extension
        source_path = directory / source_name
        source_path.write_text(source_code, encoding="utf-8")
        compile_command, run_command, _ = _commands(runtime, source_path, directory)

        if compile_command is not None:
            return_code, _, compile_error = _run_command(
                compile_command, directory, timeout_seconds
            )
            if return_code is None:
                status = "skipped" if "was not found" in compile_error else "failed"
                return {"status": status, "passed": None if status == "skipped" else False, "reason": compile_error}
            if return_code != 0:
                return {
                    "status": "failed",
                    "passed": False,
                    "reason": f"Compilation failed:\n{compile_error[:MAX_OUTPUT_BYTES]}",
                }

        return_code, stdout, stderr = _run_command(
            run_command, directory, timeout_seconds
        )
        if return_code is None:
            status = "skipped" if "was not found" in stderr else "failed"
            return {"status": status, "passed": None if status == "skipped" else False, "reason": stderr}
        if return_code != 0:
            return {
                "status": "failed",
                "passed": False,
                "reason": f"Program exited with code {return_code}:\n{stderr[:MAX_OUTPUT_BYTES]}",
            }

        try:
            actual_outputs = json.loads(stdout)
        except json.JSONDecodeError as exc:
            return {
                "status": "failed",
                "passed": False,
                "reason": f"Program did not print a JSON result array: {exc}",
                "stdout": stdout[:MAX_OUTPUT_BYTES],
                "stderr": stderr[:MAX_OUTPUT_BYTES],
            }
        if not isinstance(actual_outputs, list):
            return {
                "status": "failed",
                "passed": False,
                "reason": "Program output must be a JSON array with one result per test case.",
                "actual_outputs": actual_outputs,
            }
        if len(actual_outputs) != len(expected_outputs):
            return {
                "status": "failed",
                "passed": False,
                "reason": (
                    f"Expected {len(expected_outputs)} outputs, "
                    f"received {len(actual_outputs)}."
                ),
                "actual_outputs": actual_outputs,
            }

        mismatches = [
            {
                "case_index": index + 1,
                "expected": expected,
                "actual": actual,
            }
            for index, (expected, actual) in enumerate(
                zip(expected_outputs, actual_outputs)
            )
            if json.dumps(expected, sort_keys=True, separators=(",", ":"))
            != json.dumps(actual, sort_keys=True, separators=(",", ":"))
        ]
        if mismatches:
            return {
                "status": "failed",
                "passed": False,
                "reason": "One or more outputs did not match the expected values.",
                "mismatches": mismatches,
            }
        return {
            "status": "passed",
            "passed": True,
            "case_count": len(expected_outputs),
        }
