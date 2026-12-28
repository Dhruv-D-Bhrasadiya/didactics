"""Deterministic multi-language code sandbox and execution tracer.

Verifies SolverOutput approaches for Python, Java, C, and C++ against:
1. Canonical LeetCode problem examples.
2. Solver-generated edge cases.

All execution happens in an isolated temporary directory with strict timeouts
and OS resource limits (where supported).
"""
from __future__ import annotations

import ast
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from backend.configs import (
    TRACER_MAX_TRACE_STEPS,
    TRACER_MEMORY_LIMIT_MB,
    TRACER_TIMEOUT_SECONDS,
)
from backend.schemas.solver_schema import SolverOutput
from backend.schemas.tracer_schema import (
    ApproachVerificationResult,
    CaseVerificationResult,
    TraceStep,
    TracerReport,
)


def normalize_language(language: str) -> str:
    lang = (language or "").strip().lower()
    mapping = {
        "py": "python",
        "python3": "python",
        "python": "python",
        "java": "java",
        "c": "c",
        "cpp": "c++",
        "c++": "c++",
    }
    return mapping.get(lang, lang)


# ---------------------------------------------------------------------------
# Input / output parsing helpers
# ---------------------------------------------------------------------------

def _split_top_level(text: str, delimiter: str = ",") -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_quote: str | None = None
    escaped = False
    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if in_quote:
            buf.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
            buf.append(ch)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        if ch == delimiter and depth == 0:
            segment = "".join(buf).strip()
            if segment:
                parts.append(segment)
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def parse_literal(raw: str) -> Any:
    text = (raw or "").strip()
    if not text:
        return None
    # Try JSON first (handles true/false/null, arrays, strings, numbers).
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    # Handle Python literals and mixed JS/Python spellings.
    normalized = re.sub(r"\btrue\b", "True", text)
    normalized = re.sub(r"\bfalse\b", "False", normalized)
    normalized = re.sub(r"\bnull\b", "None", normalized)
    try:
        return ast.literal_eval(normalized)
    except (ValueError, SyntaxError):
        pass
    # If quoted single-char or string fallback
    return text


def parse_leetcode_input(raw: str) -> tuple[list[tuple[str | None, Any]], str]:
    """Parse LeetCode input strings like 'nums = [2,7,11,15], target = 9'.

    Returns (list of (param_name_or_None, value), error_message).
    """
    text = (raw or "").strip()
    if not text:
        return [], ""
    # Replace newlines separating arguments with commas when safe.
    if "\n" in text and "=" in text:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        text = ", ".join(lines)

    segments = _split_top_level(text, ",")
    parsed: list[tuple[str | None, Any]] = []
    for seg in segments:
        # Check for top-level '=' (not '==', '!=', '<=', '>=')
        eq_idx = -1
        depth = 0
        in_quote: str | None = None
        escaped = False
        for i, ch in enumerate(seg):
            if escaped:
                escaped = False
                continue
            if in_quote:
                if ch == "\\":
                    escaped = True
                elif ch == in_quote:
                    in_quote = None
                continue
            if ch in ('"', "'"):
                in_quote = ch
                continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}" and depth > 0:
                depth -= 1
            elif ch == "=" and depth == 0:
                prev_ch = seg[i - 1] if i > 0 else ""
                next_ch = seg[i + 1] if i + 1 < len(seg) else ""
                if prev_ch not in "=!<>:" and next_ch != "=":
                    eq_idx = i
                    break
        if eq_idx != -1:
            name = seg[:eq_idx].strip()
            val_raw = seg[eq_idx + 1:].strip()
            try:
                parsed.append((name, parse_literal(val_raw)))
            except Exception as exc:
                return [], f"Failed parsing argument '{name}': {exc}"
        else:
            parsed.append((None, parse_literal(seg)))
    return parsed, ""


def values_match(expected: Any, actual: Any) -> bool:
    if expected is None and actual is None:
        return True
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(expected) is type(actual) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if math.isnan(expected) or math.isnan(actual):
            return False
        if isinstance(expected, float) or isinstance(actual, float):
            return math.isclose(float(expected), float(actual), rel_tol=1e-5, abs_tol=1e-5)
        return expected == actual
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return False
        return all(values_match(a, b) for a, b in zip(expected, actual))
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected.keys()) != set(actual.keys()):
            return False
        return all(values_match(expected[k], actual[k]) for k in expected)
    return expected == actual


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except TypeError:
        return repr(value)


def _strip_code_fences(code: str) -> str:
    text = (code or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_+#-]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    return text.strip()


def _make_preexec_limits(memory_limit_mb: int, timeout_seconds: float, apply_as_limit: bool = True):
    """Create Unix resource limiter callable for subprocess execution."""
    def _apply() -> None:
        try:
            import resource
            cpu_limit = max(2, int(math.ceil(timeout_seconds)) + 1)
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
            # Limit file writes to 10 MB to avoid runaway disk usage.
            fsize = 10 * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
            if apply_as_limit and memory_limit_mb > 0:
                mem_bytes = memory_limit_mb * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        except Exception:
            pass
    return _apply if os.name == "posix" else None


def _run_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: float,
    stdin_text: str = "",
    apply_as_limit: bool = True,
) -> tuple[int, str, str, bool, float]:
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            cwd=str(cwd),
            timeout=timeout,
            preexec_fn=_make_preexec_limits(TRACER_MEMORY_LIMIT_MB, timeout, apply_as_limit),
        )
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return proc.returncode, proc.stdout or "", proc.stderr or "", False, elapsed_ms
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return -1, out, err or f"Execution timed out after {timeout:.1f}s.", True, elapsed_ms


def _collect_test_cases(problem_data: dict[str, Any] | None, solver: SolverOutput) -> list[dict[str, str]]:
    cases: list[dict[str, str]] = []
    if isinstance(problem_data, dict):
        for ex in problem_data.get("examples") or []:
            ex_num = ex.get("example_number", len(cases) + 1)
            inp = str(ex.get("input", "")).strip()
            out = str(ex.get("output", "")).strip()
            if inp or out:
                cases.append({
                    "case_id": f"example_{ex_num}",
                    "source": "problem_example",
                    "input_raw": inp,
                    "expected_raw": out,
                })
    for edge in solver.edge_cases or []:
        cases.append({
            "case_id": f"edge_{edge.Example_number}",
            "source": "solver_edge_case",
            "input_raw": str(edge.Input).strip(),
            "expected_raw": str(edge.Output).strip(),
        })
    return cases


# ---------------------------------------------------------------------------
# Python sandbox & line tracer
# ---------------------------------------------------------------------------

_PYTHON_HARNESS_TEMPLATE = r'''
import bisect, collections, copy, functools, heapq, itertools, json, math, re, sys
from collections import Counter, defaultdict, deque
from typing import Any, Dict, List, Optional, Set, Tuple, Union

class ListNode:
    def __init__(self, val=0, next=None):
        self.val = val
        self.next = next

class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right

def _build_list(arr, pos=-1):
    if not arr:
        return None
    nodes = [ListNode(v) for v in arr]
    for i in range(len(nodes) - 1):
        nodes[i].next = nodes[i + 1]
    if isinstance(pos, int) and 0 <= pos < len(nodes):
        nodes[-1].next = nodes[pos]
    return nodes[0]

def _serialize_list(head):
    out = []
    seen = set()
    cur = head
    while cur is not None:
        if id(cur) in seen:
            break
        seen.add(id(cur))
        out.append(cur.val)
        cur = cur.next
    return out

def _build_tree(arr):
    if not arr or arr[0] is None:
        return None
    root = TreeNode(arr[0])
    q = deque([root])
    i = 1
    while q and i < len(arr):
        node = q.popleft()
        if i < len(arr) and arr[i] is not None:
            node.left = TreeNode(arr[i])
            q.append(node.left)
        i += 1
        if i < len(arr) and arr[i] is not None:
            node.right = TreeNode(arr[i])
            q.append(node.right)
        i += 1
    return root

def _serialize_tree(root):
    if root is None:
        return []
    out = []
    q = deque([root])
    while q:
        node = q.popleft()
        if node is None:
            out.append(None)
        else:
            out.append(node.val)
            q.append(node.left)
            q.append(node.right)
    while out and out[-1] is None:
        out.pop()
    return out

def _safe_repr(val):
    if isinstance(val, ListNode):
        return f"ListNode({val.val})"
    if isinstance(val, TreeNode):
        return f"TreeNode({val.val})"
    try:
        s = repr(val)
    except Exception:
        s = f"<{type(val).__name__}>"
    return s if len(s) <= 80 else s[:77] + "..."

def _to_jsonable(val):
    if isinstance(val, ListNode):
        return _serialize_list(val)
    if isinstance(val, TreeNode):
        return _serialize_tree(val)
    if isinstance(val, tuple):
        return [_to_jsonable(x) for x in val]
    if isinstance(val, list):
        return [_to_jsonable(x) for x in val]
    if isinstance(val, set):
        return [_to_jsonable(x) for x in sorted(val)]
    return val

# --- USER SOLUTION ---
__USER_CODE__
# --- END USER SOLUTION ---

def _main():
    payload = json.loads(sys.stdin.read())
    method_name = payload["method_name"]
    param_hints = payload["param_hints"]
    raw_args = payload["args"]
    enable_trace = payload.get("enable_trace", False)
    max_steps = int(payload.get("max_trace_steps", 60))
    return_hint = payload.get("return_hint", "")
    is_void = payload.get("is_void", False)
    solution_file = __file__

    sol = Solution()
    fn = getattr(sol, method_name)

    # Convert special LeetCode structures (ListNode / TreeNode) based on annotations.
    # Remember original node lists in case the problem expects returning a node/cycle index.
    node_id_to_index = {}
    built_args = []
    pos_arg = None
    for name, val in raw_args:
        if name == "pos" and isinstance(val, int):
            pos_arg = val
    for idx, (name, val) in enumerate(raw_args):
        hint = param_hints[idx] if idx < len(param_hints) else ""
        if "ListNode" in hint and (val is None or isinstance(val, list)):
            # Check if this is a cycle list (pos provided and single list param)
            if name == "pos":
                continue
            head = _build_list(val or [], pos_arg if (pos_arg is not None and len(param_hints) == 1) else -1)
            cur = head
            seen = {}
            c_idx = 0
            while cur is not None and id(cur) not in seen:
                seen[id(cur)] = c_idx
                node_id_to_index[id(cur)] = c_idx
                cur = cur.next
                c_idx += 1
            built_args.append(head)
        elif "TreeNode" in hint and (val is None or isinstance(val, list)):
            built_args.append(_build_tree(val or []))
        else:
            built_args.append(copy.deepcopy(val))

    # Drop extra LeetCode display-only arg like `pos` if method doesn't accept it.
    import inspect
    sig = inspect.signature(fn)
    max_params = len(sig.parameters)
    if len(built_args) > max_params:
        built_args = built_args[:max_params]

    trace_steps = []
    def _tracer(frame, event, arg):
        if len(trace_steps) >= max_steps:
            return None
        if event not in ("call", "line", "return"):
            return _tracer
        if frame.f_code.co_filename != solution_file:
            return None
        if frame.f_code.co_name == "_main":
            return None
        snap = {}
        for k, v in frame.f_locals.items():
            if k == "self" or k.startswith("__"):
                continue
            snap[k] = _safe_repr(v)
        trace_steps.append({
            "step_index": len(trace_steps) + 1,
            "event": event,
            "line_no": frame.f_lineno,
            "function": frame.f_code.co_name,
            "locals_snapshot": snap,
        })
        return _tracer

    if enable_trace:
        sys.settrace(_tracer)
    try:
        result = fn(*built_args)
    finally:
        if enable_trace:
            sys.settrace(None)

    # Handle cycle-node return convention (e.g. LeetCode 142 returns ListNode inside cycle)
    if pos_arg is not None and isinstance(result, ListNode) and id(result) in node_id_to_index:
        actual = node_id_to_index[id(result)]
    elif is_void or (result is None and "None" not in return_hint and "Optional" not in return_hint and "ListNode" not in return_hint and "TreeNode" not in return_hint):
        # Likely in-place mutation of first argument
        actual = _to_jsonable(built_args[0]) if built_args else None
    else:
        actual = _to_jsonable(result)

    print("__DIDACTICS_RESULT__" + json.dumps({"actual": actual, "trace_steps": trace_steps}))

if __name__ == "__main__":
    _main()
'''


def _inspect_python_solution(code: str) -> tuple[str | None, list[str], str, bool, str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return None, [], "", False, f"SyntaxError: {exc}"
    sol_cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Solution"),
        None,
    )
    if sol_cls is None:
        # Support standalone function fallback
        funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]
        if not funcs:
            return None, [], "", False, "No class Solution or top-level function found."
        fn = funcs[0]
        args = fn.args.args
    else:
        methods = [
            n for n in sol_cls.body
            if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")
        ]
        if not methods:
            return None, [], "", False, "No public method found inside class Solution."
        fn = methods[0]
        args = fn.args.args[1:] if fn.args.args and fn.args.args[0].arg == "self" else fn.args.args

    param_hints = [ast.unparse(a.annotation) if a.annotation else "" for a in args]
    ret_hint = ast.unparse(fn.returns) if fn.returns else ""
    is_void = ret_hint.strip() == "None"
    return fn.name, param_hints, ret_hint, is_void, ""


def _verify_python_approach(
    code: str,
    cases: list[dict[str, str]],
    timeout: float,
    capture_trace: bool = True,
) -> tuple[bool, str, list[CaseVerificationResult]]:
    cleaned = _strip_code_fences(code)
    method_name, param_hints, ret_hint, is_void, err = _inspect_python_solution(cleaned)
    if err or not method_name:
        return False, err or "Could not identify Python entry method.", []

    # Wrap standalone functions into class Solution if needed
    try:
        tree = ast.parse(cleaned)
        has_solution_class = any(isinstance(n, ast.ClassDef) and n.name == "Solution" for n in tree.body)
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc}", []

    if not has_solution_class:
        indented = "\n".join("    " + ln for ln in cleaned.splitlines())
        cleaned = f"class Solution:\n{indented}\n"

    results: list[CaseVerificationResult] = []
    with tempfile.TemporaryDirectory(prefix="didactics_py_") as tmpdir:
        tmp = Path(tmpdir)
        harness = _PYTHON_HARNESS_TEMPLATE.replace("__USER_CODE__", cleaned)
        script = tmp / "runner.py"
        script.write_text(harness, encoding="utf-8")

        for idx, case in enumerate(cases):
            raw_args, parse_err = parse_leetcode_input(case["input_raw"])
            if parse_err:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="parse_error",
                    error_message=parse_err,
                ))
                continue

            expected = parse_literal(case["expected_raw"])
            payload = json.dumps({
                "method_name": method_name,
                "param_hints": param_hints,
                "return_hint": ret_hint,
                "is_void": is_void,
                "args": raw_args,
                "enable_trace": capture_trace and idx == 0,
                "max_trace_steps": TRACER_MAX_TRACE_STEPS,
            })
            rc, out, stderr, timed_out, elapsed = _run_subprocess(
                [sys.executable, str(script)],
                cwd=tmp,
                timeout=timeout,
                stdin_text=payload,
                apply_as_limit=True,
            )
            if timed_out:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="timeout",
                    runtime_ms=round(elapsed, 2),
                    error_message=stderr,
                ))
                continue

            marker = "__DIDACTICS_RESULT__"
            if rc != 0 or marker not in out:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="runtime_error",
                    runtime_ms=round(elapsed, 2),
                    error_message=(stderr or out)[-800:],
                    stdout=out.split(marker)[0][-400:],
                ))
                continue

            user_stdout, json_part = out.rsplit(marker, 1)
            try:
                data = json.loads(json_part.strip())
            except ValueError as exc:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="runtime_error",
                    runtime_ms=round(elapsed, 2),
                    error_message=f"Invalid harness JSON: {exc}",
                ))
                continue

            actual = data.get("actual")
            steps = [TraceStep.model_validate(s) for s in (data.get("trace_steps") or [])]
            passed = values_match(expected, actual)
            # Some cycle problems write prose expected output like "tail connects to node index 1"
            if not passed and isinstance(case["expected_raw"], str):
                m = re.search(r"node index\s+(-?\d+)", case["expected_raw"], re.I)
                if m and actual == int(m.group(1)):
                    passed = True
                elif "no cycle" in case["expected_raw"].lower() and actual in (None, -1, False):
                    passed = True

            results.append(CaseVerificationResult(
                case_id=case["case_id"],
                source=case["source"],  # type: ignore[arg-type]
                input_raw=case["input_raw"],
                expected_raw=case["expected_raw"],
                actual_raw=_canonical_json(actual),
                passed=passed,
                status="passed" if passed else "wrong_answer",
                runtime_ms=round(elapsed, 2),
                error_message="" if passed else f"Expected {_canonical_json(expected)}, got {_canonical_json(actual)}.",
                stdout=user_stdout[-400:],
                trace_steps=steps,
            ))

    return True, "", results


# ---------------------------------------------------------------------------
# C++ sandbox (g++)
# ---------------------------------------------------------------------------

def _parse_cpp_signature(code: str) -> tuple[str, str, list[tuple[str, str]], str]:
    cleaned = _strip_code_fences(code)
    # Remove single-line and multi-line comments for signature extraction
    no_comments = re.sub(r"//.*?$|/\*.*?\*/", "", cleaned, flags=re.S | re.M)
    m = re.search(
        r"public\s*:\s*([A-Za-z0-9_:<>,\s\*&]+?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)",
        no_comments,
    )
    if not m:
        return "", "", [], "Could not locate public method signature inside C++ class Solution."
    ret_type = " ".join(m.group(1).split())
    name = m.group(2).strip()
    params_raw = m.group(3).strip()
    params: list[tuple[str, str]] = []
    if params_raw:
        for p in _split_top_level(params_raw, ","):
            p = p.strip()
            pm = re.match(r"^(.*?)([A-Za-z_][A-Za-z0-9_]*)$", p)
            if pm:
                params.append((" ".join(pm.group(1).split()), pm.group(2)))
            else:
                params.append((p, f"arg{len(params)}"))
    return ret_type, name, params, ""


def _cpp_literal(val: Any, ctype: str) -> tuple[str, bool]:
    t = ctype.replace("const ", "").replace("&", "").strip()
    if t == "int":
        return str(int(val)), True
    if t in ("long", "long long"):
        return f"{int(val)}LL", True
    if t in ("double", "float"):
        return str(float(val)), True
    if t == "bool":
        return ("true" if bool(val) else "false"), True
    if t == "char":
        s = str(val)
        ch = s[0] if s else "\0"
        return f"'{ch}'", True
    if t == "string" or t == "std::string":
        escaped = json.dumps(str(val))
        return f"std::string({escaped})", True
    if re.match(r"^(std::)?vector<int>$", t):
        elems = ", ".join(str(int(x)) for x in (val or []))
        return f"std::vector<int>{{{elems}}}", True
    if re.match(r"^(std::)?vector<long long>$", t):
        elems = ", ".join(f"{int(x)}LL" for x in (val or []))
        return f"std::vector<long long>{{{elems}}}", True
    if re.match(r"^(std::)?vector<double>$", t):
        elems = ", ".join(str(float(x)) for x in (val or []))
        return f"std::vector<double>{{{elems}}}", True
    if re.match(r"^(std::)?vector<bool>$", t):
        elems = ", ".join("true" if x else "false" for x in (val or []))
        return f"std::vector<bool>{{{elems}}}", True
    if re.match(r"^(std::)?vector<char>$", t):
        elems = ", ".join("'" + (str(x)[0] if str(x) else "") + "'" for x in (val or []))
        return f"std::vector<char>{{{elems}}}", True
    if re.match(r"^(std::)?vector<(std::)?string>$", t):
        elems = ", ".join(f"std::string({json.dumps(str(x))})" for x in (val or []))
        return f"std::vector<std::string>{{{elems}}}", True
    if re.match(r"^(std::)?vector<(std::)?vector<int>>$", t):
        rows = ", ".join(
            "{" + ", ".join(str(int(x)) for x in row) + "}"
            for row in (val or [])
        )
        return f"std::vector<std::vector<int>>{{{rows}}}", True
    return "", False


_CPP_PRELUDE = r'''
#include <algorithm>
#include <climits>
#include <cmath>
#include <iostream>
#include <map>
#include <numeric>
#include <queue>
#include <set>
#include <sstream>
#include <stack>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>
using namespace std;

struct ListNode {
    int val;
    ListNode *next;
    ListNode() : val(0), next(nullptr) {}
    ListNode(int x) : val(x), next(nullptr) {}
    ListNode(int x, ListNode *next) : val(x), next(next) {}
};

struct TreeNode {
    int val;
    TreeNode *left;
    TreeNode *right;
    TreeNode() : val(0), left(nullptr), right(nullptr) {}
    TreeNode(int x) : val(x), left(nullptr), right(nullptr) {}
    TreeNode(int x, TreeNode *l, TreeNode *r) : val(x), left(l), right(r) {}
};

static string _to_json(int v) { return to_string(v); }
static string _to_json(long long v) { return to_string(v); }
static string _to_json(double v) { ostringstream os; os << v; return os.str(); }
static string _to_json(bool v) { return v ? "true" : "false"; }
static string _to_json(char v) { string s = "\""; s += v; s += "\""; return s; }
static string _to_json(const string& v) {
    string o = "\"";
    for (char c : v) {
        if (c == '\\') o += "\\\\";
        else if (c == '"') o += "\\\"";
        else o += c;
    }
    o += "\"";
    return o;
}
template<typename T>
static string _to_json(const vector<T>& vec) {
    string o = "[";
    for (size_t i = 0; i < vec.size(); ++i) {
        if (i) o += ",";
        o += _to_json(vec[i]);
    }
    o += "]";
    return o;
}
'''


def _verify_cpp_approach(
    code: str,
    cases: list[dict[str, str]],
    timeout: float,
) -> tuple[bool, str, list[CaseVerificationResult]]:
    gpp = shutil.which("g++")
    if not gpp:
        return False, "g++ compiler is not installed on this host.", []

    cleaned = _strip_code_fences(code)
    ret_type, method_name, params, sig_err = _parse_cpp_signature(cleaned)
    if sig_err:
        return False, sig_err, []

    results: list[CaseVerificationResult] = []
    # Strip any duplicate struct definitions only when standard ListNode/TreeNode aren't needed
    # (we leave Solution verbatim as long as it doesn't redefine ListNode/TreeNode).
    prelude = _CPP_PRELUDE
    if re.search(r"struct\s+ListNode\b", cleaned):
        prelude = re.sub(r"struct\s+ListNode\s*\{.*?\};", "", prelude, flags=re.S)
    if re.search(r"struct\s+TreeNode\b", cleaned):
        prelude = re.sub(r"struct\s+TreeNode\s*\{.*?\};", "", prelude, flags=re.S)

    with tempfile.TemporaryDirectory(prefix="didactics_cpp_") as tmpdir:
        tmp = Path(tmpdir)
        case_blocks: list[str] = []
        parsed_meta: list[tuple[dict[str, str], Any, bool, str]] = []

        for idx, case in enumerate(cases):
            raw_args, parse_err = parse_leetcode_input(case["input_raw"])
            if parse_err or len(raw_args) < len(params):
                parsed_meta.append((case, None, False, parse_err or "Argument count mismatch."))
                continue
            decls: list[str] = []
            call_names: list[str] = []
            ok = True
            fail_reason = ""
            for p_idx, (ptype, pname) in enumerate(params):
                lit, supported = _cpp_literal(raw_args[p_idx][1], ptype)
                if not supported:
                    ok = False
                    fail_reason = f"Unsupported C++ parameter type: {ptype}"
                    break
                var_type = ptype.replace("const ", "").replace("&", "").strip()
                var_name = f"a_{idx}_{p_idx}"
                decls.append(f"    {var_type} {var_name} = {lit};")
                call_names.append(var_name)
            if not ok:
                parsed_meta.append((case, None, False, fail_reason))
                continue

            expected = parse_literal(case["expected_raw"])
            if ret_type == "void" and call_names:
                call_stmt = f"    sol.{method_name}({', '.join(call_names)});\n    cout << \"__CASE_{idx}__\" << _to_json({call_names[0]}) << endl;"
            else:
                call_stmt = f"    auto r_{idx} = sol.{method_name}({', '.join(call_names)});\n    cout << \"__CASE_{idx}__\" << _to_json(r_{idx}) << endl;"
            case_blocks.append("  {\n" + "\n".join(decls) + "\n" + call_stmt + "\n  }")
            parsed_meta.append((case, expected, True, ""))

        if not case_blocks:
            for case, _, _, reason in parsed_meta:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="unsupported",
                    error_message=reason,
                ))
            return True, "", results

        src = (
            prelude
            + "\n"
            + cleaned
            + "\nint main() {\n    Solution sol;\n"
            + "\n".join(case_blocks)
            + "\n    return 0;\n}\n"
        )
        src_path = tmp / "solution.cpp"
        bin_path = tmp / "solution_bin"
        src_path.write_text(src, encoding="utf-8")

        rc, _, compile_err, timed_out, _ = _run_subprocess(
            [gpp, "-std=c++17", "-O2", str(src_path), "-o", str(bin_path)],
            cwd=tmp,
            timeout=max(10.0, timeout * 2),
            apply_as_limit=False,
        )
        if rc != 0 or timed_out or not bin_path.exists():
            return False, (compile_err or "C++ compilation failed.")[-1200:], []

        rc, out, stderr, timed_out, elapsed = _run_subprocess(
            [str(bin_path)],
            cwd=tmp,
            timeout=timeout,
            apply_as_limit=True,
        )
        per_case_ms = round(elapsed / max(1, len(case_blocks)), 2)

        for idx, (case, expected, supported, reason) in enumerate(parsed_meta):
            if not supported:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="unsupported",
                    error_message=reason,
                ))
                continue
            if timed_out:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="timeout",
                    runtime_ms=per_case_ms,
                    error_message=stderr,
                ))
                continue
            marker = f"__CASE_{idx}__"
            match = re.search(rf"{re.escape(marker)}(.*)", out)
            if not match:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="runtime_error",
                    runtime_ms=per_case_ms,
                    error_message=(stderr or "No output for test case.")[-600:],
                ))
                continue
            actual = parse_literal(match.group(1).strip())
            passed = values_match(expected, actual)
            results.append(CaseVerificationResult(
                case_id=case["case_id"],
                source=case["source"],  # type: ignore[arg-type]
                input_raw=case["input_raw"],
                expected_raw=case["expected_raw"],
                actual_raw=_canonical_json(actual),
                passed=passed,
                status="passed" if passed else "wrong_answer",
                runtime_ms=per_case_ms,
                error_message="" if passed else f"Expected {_canonical_json(expected)}, got {_canonical_json(actual)}.",
            ))

    return True, "", results


# ---------------------------------------------------------------------------
# C sandbox (gcc)
# ---------------------------------------------------------------------------

def _parse_c_signature(code: str) -> tuple[str, str, list[tuple[str, str]], str]:
    cleaned = _strip_code_fences(code)
    no_comments = re.sub(r"//.*?$|/\*.*?\*/", "", cleaned, flags=re.S | re.M)
    # Match top-level C function definitions (exclude control flow keywords)
    matches = list(re.finditer(
        r"(?m)^([A-Za-z_][A-Za-z0-9_\s\*]*?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*\{",
        no_comments,
    ))
    valid = [m for m in matches if m.group(2) not in {"if", "for", "while", "switch", "main"}]
    if not valid:
        return "", "", [], "Could not locate C function definition."
    # Prefer non-static function if helpers exist
    non_static = [m for m in valid if "static" not in m.group(1)]
    m = (non_static or valid)[-1]
    ret_type = " ".join(m.group(1).split())
    name = m.group(2).strip()
    params_raw = m.group(3).strip()
    params: list[tuple[str, str]] = []
    if params_raw and params_raw != "void":
        for p in _split_top_level(params_raw, ","):
            p = p.strip()
            pm = re.match(r"^(.*?)([A-Za-z_][A-Za-z0-9_]*)$", p)
            if pm:
                params.append((" ".join(pm.group(1).split()), pm.group(2)))
    return ret_type, name, params, ""


_C_PRELUDE = r'''
#include <limits.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void _print_int_array(const int* arr, int n) {
    printf("[");
    for (int i = 0; i < n; ++i) {
        if (i) printf(",");
        printf("%d", arr[i]);
    }
    printf("]");
}
static void _print_json_str(const char* s) {
    printf("\"");
    if (s) {
        for (; *s; ++s) {
            if (*s == '\\') printf("\\\\");
            else if (*s == '"') printf("\\\"");
            else putchar(*s);
        }
    }
    printf("\"");
}
'''


def _verify_c_approach(
    code: str,
    cases: list[dict[str, str]],
    timeout: float,
) -> tuple[bool, str, list[CaseVerificationResult]]:
    gcc = shutil.which("gcc")
    if not gcc:
        return False, "gcc compiler is not installed on this host.", []

    cleaned = _strip_code_fences(code)
    ret_type, fn_name, params, sig_err = _parse_c_signature(cleaned)
    if sig_err:
        return False, sig_err, []

    results: list[CaseVerificationResult] = []
    with tempfile.TemporaryDirectory(prefix="didactics_c_") as tmpdir:
        tmp = Path(tmpdir)
        case_blocks: list[str] = []
        parsed_meta: list[tuple[dict[str, str], Any, bool, str]] = []

        for idx, case in enumerate(cases):
            raw_args, parse_err = parse_leetcode_input(case["input_raw"])
            if parse_err:
                parsed_meta.append((case, None, False, parse_err))
                continue

            decls: list[str] = []
            call_args: list[str] = []
            arg_cursor = 0
            last_arr_len_var = ""
            first_arr_var = ""
            return_size_var = ""
            ok = True
            fail_reason = ""
            for p_idx, (ptype, pname) in enumerate(params):
                t = ptype.replace("const ", "").replace(" ", "")
                if pname == "returnSize" and t == "int*":
                    return_size_var = f"ret_sz_{idx}"
                    decls.append(f"    int {return_size_var} = 0;")
                    call_args.append(f"&{return_size_var}")
                    continue
                if t == "int*" and arg_cursor < len(raw_args) and isinstance(raw_args[arg_cursor][1], list):
                    vals = raw_args[arg_cursor][1]
                    arr_name = f"arr_{idx}_{p_idx}"
                    len_name = f"len_{idx}_{p_idx}"
                    elems = ", ".join(str(int(x)) for x in vals) if vals else "0"
                    decls.append(f"    int {arr_name}[] = {{{elems}}};")
                    decls.append(f"    int {len_name} = {len(vals)};")
                    call_args.append(arr_name if vals else "NULL")
                    if not first_arr_var:
                        first_arr_var = arr_name
                    last_arr_len_var = len_name
                    arg_cursor += 1
                    continue
                if t == "int" and pname.lower().endswith("size") and last_arr_len_var:
                    call_args.append(last_arr_len_var)
                    last_arr_len_var = ""
                    continue
                if t == "int" and arg_cursor < len(raw_args):
                    call_args.append(str(int(raw_args[arg_cursor][1])))
                    arg_cursor += 1
                    continue
                if t in ("long", "longlong") and arg_cursor < len(raw_args):
                    call_args.append(f"{int(raw_args[arg_cursor][1])}LL")
                    arg_cursor += 1
                    continue
                if t in ("double", "float") and arg_cursor < len(raw_args):
                    call_args.append(str(float(raw_args[arg_cursor][1])))
                    arg_cursor += 1
                    continue
                if t == "bool" and arg_cursor < len(raw_args):
                    call_args.append("true" if bool(raw_args[arg_cursor][1]) else "false")
                    arg_cursor += 1
                    continue
                if t == "char*" and arg_cursor < len(raw_args):
                    svar = f"str_{idx}_{p_idx}"
                    decls.append(f"    char {svar}[] = {json.dumps(str(raw_args[arg_cursor][1]))};")
                    call_args.append(svar)
                    arg_cursor += 1
                    continue
                ok = False
                fail_reason = f"Unsupported C parameter signature: {ptype} {pname}"
                break

            if not ok:
                parsed_meta.append((case, None, False, fail_reason))
                continue

            expected = parse_literal(case["expected_raw"])
            rt = ret_type.replace(" ", "")
            prefix_print = f'    printf("__CASE_{idx}__");'
            if rt == "int":
                call_stmt = f"    int r_{idx} = {fn_name}({', '.join(call_args)});\n{prefix_print}\n    printf(\"%d\\n\", r_{idx});"
            elif rt in ("long", "longlong"):
                call_stmt = f"    long long r_{idx} = {fn_name}({', '.join(call_args)});\n{prefix_print}\n    printf(\"%lld\\n\", r_{idx});"
            elif rt in ("double", "float"):
                call_stmt = f"    double r_{idx} = {fn_name}({', '.join(call_args)});\n{prefix_print}\n    printf(\"%g\\n\", r_{idx});"
            elif rt == "bool":
                call_stmt = f"    bool r_{idx} = {fn_name}({', '.join(call_args)});\n{prefix_print}\n    printf(\"%s\\n\", r_{idx} ? \"true\" : \"false\");"
            elif rt == "char*":
                call_stmt = f"    char* r_{idx} = {fn_name}({', '.join(call_args)});\n{prefix_print}\n    _print_json_str(r_{idx}); printf(\"\\n\");"
            elif rt == "int*" and return_size_var:
                call_stmt = (
                    f"    int* r_{idx} = {fn_name}({', '.join(call_args)});\n"
                    f"{prefix_print}\n"
                    f"    _print_int_array(r_{idx}, {return_size_var}); printf(\"\\n\");\n"
                    f"    if (r_{idx}) free(r_{idx});"
                )
            elif rt == "void" and first_arr_var:
                len_var = f"len_{idx}_0"
                call_stmt = (
                    f"    {fn_name}({', '.join(call_args)});\n"
                    f"{prefix_print}\n"
                    f"    _print_int_array({first_arr_var}, {len_var}); printf(\"\\n\");"
                )
            else:
                parsed_meta.append((case, None, False, f"Unsupported C return type: {ret_type}"))
                continue

            case_blocks.append("  {\n" + "\n".join(decls) + "\n" + call_stmt + "\n  }")
            parsed_meta.append((case, expected, True, ""))

        if not case_blocks:
            for case, _, _, reason in parsed_meta:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="unsupported",
                    error_message=reason,
                ))
            return True, "", results

        src = _C_PRELUDE + "\n" + cleaned + "\nint main(void) {\n" + "\n".join(case_blocks) + "\n    return 0;\n}\n"
        src_path = tmp / "solution.c"
        bin_path = tmp / "solution_bin"
        src_path.write_text(src, encoding="utf-8")

        rc, _, compile_err, timed_out, _ = _run_subprocess(
            [gcc, "-std=c11", "-O2", str(src_path), "-o", str(bin_path), "-lm"],
            cwd=tmp,
            timeout=max(10.0, timeout * 2),
            apply_as_limit=False,
        )
        if rc != 0 or timed_out or not bin_path.exists():
            return False, (compile_err or "C compilation failed.")[-1200:], []

        rc, out, stderr, timed_out, elapsed = _run_subprocess(
            [str(bin_path)],
            cwd=tmp,
            timeout=timeout,
            apply_as_limit=True,
        )
        per_case_ms = round(elapsed / max(1, len(case_blocks)), 2)

        for idx, (case, expected, supported, reason) in enumerate(parsed_meta):
            if not supported:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="unsupported",
                    error_message=reason,
                ))
                continue
            if timed_out:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="timeout",
                    runtime_ms=per_case_ms,
                    error_message=stderr,
                ))
                continue
            marker = f"__CASE_{idx}__"
            match = re.search(rf"{re.escape(marker)}(.*)", out)
            if not match:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="runtime_error",
                    runtime_ms=per_case_ms,
                    error_message=(stderr or "No output for test case.")[-600:],
                ))
                continue
            actual = parse_literal(match.group(1).strip())
            passed = values_match(expected, actual)
            results.append(CaseVerificationResult(
                case_id=case["case_id"],
                source=case["source"],  # type: ignore[arg-type]
                input_raw=case["input_raw"],
                expected_raw=case["expected_raw"],
                actual_raw=_canonical_json(actual),
                passed=passed,
                status="passed" if passed else "wrong_answer",
                runtime_ms=per_case_ms,
                error_message="" if passed else f"Expected {_canonical_json(expected)}, got {_canonical_json(actual)}.",
            ))

    return True, "", results


# ---------------------------------------------------------------------------
# Java sandbox (javac / java)
# ---------------------------------------------------------------------------

def _parse_java_signature(code: str) -> tuple[str, str, list[tuple[str, str]], str]:
    cleaned = _strip_code_fences(code)
    no_comments = re.sub(r"//.*?$|/\*.*?\*/", "", cleaned, flags=re.S | re.M)
    m = re.search(
        r"public\s+([A-Za-z0-9_<>,\[\]\s]+?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)",
        no_comments,
    )
    if not m:
        return "", "", [], "Could not locate public method inside Java class Solution."
    ret_type = " ".join(m.group(1).split())
    name = m.group(2).strip()
    params_raw = m.group(3).strip()
    params: list[tuple[str, str]] = []
    if params_raw:
        for p in _split_top_level(params_raw, ","):
            p = p.strip()
            pm = re.match(r"^(.*?)([A-Za-z_][A-Za-z0-9_]*)$", p)
            if pm:
                params.append((" ".join(pm.group(1).split()), pm.group(2)))
    return ret_type, name, params, ""


def _java_literal(val: Any, jtype: str) -> tuple[str, bool]:
    t = jtype.replace(" ", "")
    if t == "int":
        return str(int(val)), True
    if t == "long":
        return f"{int(val)}L", True
    if t == "double":
        return str(float(val)), True
    if t == "boolean":
        return ("true" if bool(val) else "false"), True
    if t == "char":
        ch = str(val)[0] if str(val) else "\\0"
        return f"'{ch}'", True
    if t == "String":
        return json.dumps(str(val)), True
    if t == "int[]":
        elems = ", ".join(str(int(x)) for x in (val or []))
        return f"new int[]{{{elems}}}", True
    if t == "long[]":
        elems = ", ".join(f"{int(x)}L" for x in (val or []))
        return f"new long[]{{{elems}}}", True
    if t == "double[]":
        elems = ", ".join(str(float(x)) for x in (val or []))
        return f"new double[]{{{elems}}}", True
    if t == "boolean[]":
        elems = ", ".join("true" if x else "false" for x in (val or []))
        return f"new boolean[]{{{elems}}}", True
    if t == "char[]":
        elems = ", ".join("'" + (str(x)[0] if str(x) else "") + "'" for x in (val or []))
        return f"new char[]{{{elems}}}", True
    if t == "String[]":
        elems = ", ".join(json.dumps(str(x)) for x in (val or []))
        return f"new String[]{{{elems}}}", True
    if t == "int[][]":
        rows = ", ".join(
            "new int[]{" + ", ".join(str(int(x)) for x in row) + "}"
            for row in (val or [])
        )
        return f"new int[][]{{{rows}}}", True
    if t == "List<Integer>":
        elems = ", ".join(str(int(x)) for x in (val or []))
        return f"new ArrayList<>(Arrays.asList({elems}))", True
    if t == "List<String>":
        elems = ", ".join(json.dumps(str(x)) for x in (val or []))
        return f"new ArrayList<>(Arrays.asList({elems}))", True
    return "", False


_JAVA_HELPERS = r'''
import java.util.*;

class DidacticsMain {
    static String toJson(int v) { return String.valueOf(v); }
    static String toJson(long v) { return String.valueOf(v); }
    static String toJson(double v) { return String.valueOf(v); }
    static String toJson(boolean v) { return v ? "true" : "false"; }
    static String toJson(String v) {
        if (v == null) return "null";
        StringBuilder sb = new StringBuilder("\"");
        for (int i = 0; i < v.length(); i++) {
            char c = v.charAt(i);
            if (c == '\\') sb.append("\\\\");
            else if (c == '"') sb.append("\\\"");
            else sb.append(c);
        }
        return sb.append("\"").toString();
    }
    static String toJson(int[] a) {
        if (a == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < a.length; i++) {
            if (i > 0) sb.append(",");
            sb.append(a[i]);
        }
        return sb.append("]").toString();
    }
    static String toJson(long[] a) {
        if (a == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < a.length; i++) {
            if (i > 0) sb.append(",");
            sb.append(a[i]);
        }
        return sb.append("]").toString();
    }
    static String toJson(boolean[] a) {
        if (a == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < a.length; i++) {
            if (i > 0) sb.append(",");
            sb.append(a[i] ? "true" : "false");
        }
        return sb.append("]").toString();
    }
    static String toJson(String[] a) {
        if (a == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < a.length; i++) {
            if (i > 0) sb.append(",");
            sb.append(toJson(a[i]));
        }
        return sb.append("]").toString();
    }
    static String toJson(char[] a) {
        if (a == null) return "null";
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < a.length; i++) {
            if (i > 0) sb.append(",");
            sb.append("\"").append(a[i]).append("\"");
        }
        return sb.append("]").toString();
    }
    static String toJson(Object obj) {
        if (obj == null) return "null";
        if (obj instanceof String) return toJson((String) obj);
        if (obj instanceof Number || obj instanceof Boolean) return String.valueOf(obj);
        if (obj instanceof int[]) return toJson((int[]) obj);
        if (obj instanceof long[]) return toJson((long[]) obj);
        if (obj instanceof boolean[]) return toJson((boolean[]) obj);
        if (obj instanceof String[]) return toJson((String[]) obj);
        if (obj instanceof char[]) return toJson((char[]) obj);
        if (obj instanceof List<?>) {
            List<?> lst = (List<?>) obj;
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < lst.size(); i++) {
                if (i > 0) sb.append(",");
                sb.append(toJson(lst.get(i)));
            }
            return sb.append("]").toString();
        }
        return toJson(String.valueOf(obj));
    }
    public static void main(String[] args) {
        Solution sol = new Solution();
__CASE_BLOCKS__
    }
}
'''


def _verify_java_approach(
    code: str,
    cases: list[dict[str, str]],
    timeout: float,
) -> tuple[bool, str, list[CaseVerificationResult]]:
    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        return False, "javac/java JDK binaries are not installed on this host.", []

    cleaned = _strip_code_fences(code)
    ret_type, method_name, params, sig_err = _parse_java_signature(cleaned)
    if sig_err:
        return False, sig_err, []

    # Ensure Solution.java compiles alongside DidacticsMain.java cleanly
    sol_code = re.sub(r"\bpublic\s+class\s+Solution\b", "class Solution", cleaned)
    if "import java.util.*;" not in sol_code:
        sol_code = "import java.util.*;\n" + sol_code

    results: list[CaseVerificationResult] = []
    with tempfile.TemporaryDirectory(prefix="didactics_java_") as tmpdir:
        tmp = Path(tmpdir)
        case_blocks: list[str] = []
        parsed_meta: list[tuple[dict[str, str], Any, bool, str]] = []

        for idx, case in enumerate(cases):
            raw_args, parse_err = parse_leetcode_input(case["input_raw"])
            if parse_err or len(raw_args) < len(params):
                parsed_meta.append((case, None, False, parse_err or "Argument count mismatch."))
                continue
            decls: list[str] = []
            call_names: list[str] = []
            ok = True
            fail_reason = ""
            for p_idx, (jtype, _) in enumerate(params):
                lit, supported = _java_literal(raw_args[p_idx][1], jtype)
                if not supported:
                    ok = False
                    fail_reason = f"Unsupported Java parameter type: {jtype}"
                    break
                var_name = f"a_{idx}_{p_idx}"
                decls.append(f"            {jtype} {var_name} = {lit};")
                call_names.append(var_name)
            if not ok:
                parsed_meta.append((case, None, False, fail_reason))
                continue
            expected = parse_literal(case["expected_raw"])
            if ret_type == "void" and call_names:
                call_stmt = f"            sol.{method_name}({', '.join(call_names)});\n            System.out.println(\"__CASE_{idx}__\" + toJson({call_names[0]}));"
            else:
                call_stmt = f"            System.out.println(\"__CASE_{idx}__\" + toJson(sol.{method_name}({', '.join(call_names)})));"
            case_blocks.append("        try {\n" + "\n".join(decls) + "\n" + call_stmt + "\n        } catch (Throwable t) { System.out.println(\"__ERR_" + str(idx) + "__\" + t.toString()); }")
            parsed_meta.append((case, expected, True, ""))

        if not case_blocks:
            for case, _, _, reason in parsed_meta:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="unsupported",
                    error_message=reason,
                ))
            return True, "", results

        (tmp / "Solution.java").write_text(sol_code, encoding="utf-8")
        (tmp / "DidacticsMain.java").write_text(
            _JAVA_HELPERS.replace("__CASE_BLOCKS__", "\n".join(case_blocks)),
            encoding="utf-8",
        )

        rc, _, compile_err, timed_out, _ = _run_subprocess(
            [javac, "Solution.java", "DidacticsMain.java"],
            cwd=tmp,
            timeout=max(15.0, timeout * 3),
            apply_as_limit=False,
        )
        if rc != 0 or timed_out:
            return False, (compile_err or "Java compilation failed.")[-1200:], []

        # Skip RLIMIT_AS for JVM (it reserves large virtual memory); cap heap with -Xmx instead.
        rc, out, stderr, timed_out, elapsed = _run_subprocess(
            [java, "-Xmx256m", "-cp", str(tmp), "DidacticsMain"],
            cwd=tmp,
            timeout=timeout,
            apply_as_limit=False,
        )
        per_case_ms = round(elapsed / max(1, len(case_blocks)), 2)

        for idx, (case, expected, supported, reason) in enumerate(parsed_meta):
            if not supported:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="unsupported",
                    error_message=reason,
                ))
                continue
            if timed_out:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="timeout",
                    runtime_ms=per_case_ms,
                    error_message=stderr,
                ))
                continue
            err_match = re.search(rf"__ERR_{idx}__(.*)", out)
            if err_match:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="runtime_error",
                    runtime_ms=per_case_ms,
                    error_message=err_match.group(1).strip()[:600],
                ))
                continue
            match = re.search(rf"__CASE_{idx}__(.*)", out)
            if not match:
                results.append(CaseVerificationResult(
                    case_id=case["case_id"],
                    source=case["source"],  # type: ignore[arg-type]
                    input_raw=case["input_raw"],
                    expected_raw=case["expected_raw"],
                    passed=False,
                    status="runtime_error",
                    runtime_ms=per_case_ms,
                    error_message=(stderr or "No output for test case.")[-600:],
                ))
                continue
            actual = parse_literal(match.group(1).strip())
            passed = values_match(expected, actual)
            results.append(CaseVerificationResult(
                case_id=case["case_id"],
                source=case["source"],  # type: ignore[arg-type]
                input_raw=case["input_raw"],
                expected_raw=case["expected_raw"],
                actual_raw=_canonical_json(actual),
                passed=passed,
                status="passed" if passed else "wrong_answer",
                runtime_ms=per_case_ms,
                error_message="" if passed else f"Expected {_canonical_json(expected)}, got {_canonical_json(actual)}.",
            ))

    return True, "", results


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------

def verify_solver_output(
    problem_number: int,
    problem_data: dict[str, Any] | None,
    solver: SolverOutput,
    language: str,
    timeout_seconds: float | None = None,
) -> TracerReport:
    """Execute every SolverOutput approach deterministically against examples and edge cases."""
    norm_lang = normalize_language(language)
    timeout = timeout_seconds if timeout_seconds is not None else TRACER_TIMEOUT_SECONDS
    cases = _collect_test_cases(problem_data, solver)

    if norm_lang not in {"python", "java", "c", "c++"}:
        return TracerReport(
            problem_number=problem_number,
            language=norm_lang,
            sandbox_available=False,
            all_passed=False,
            unsupported_reason=f"Deterministic tracer supports python, java, c, c++ (got {language!r}).",
            summary=f"Unsupported tracer language: {language}",
        )

    # Check toolchain availability
    required_bins = {
        "python": [sys.executable],
        "java": [shutil.which("javac"), shutil.which("java")],
        "c": [shutil.which("gcc")],
        "c++": [shutil.which("g++")],
    }[norm_lang]
    if not all(required_bins):
        return TracerReport(
            problem_number=problem_number,
            language=norm_lang,
            sandbox_available=False,
            all_passed=False,
            unsupported_reason=f"Required compiler/runtime for {norm_lang} is missing from PATH.",
            summary=f"Sandbox unavailable for {norm_lang}.",
        )

    approach_reports: list[ApproachVerificationResult] = []
    all_ok = True
    any_example_failed = False
    any_edge_failed = False
    total_examples = sum(1 for c in cases if c["source"] == "problem_example")
    total_edges = sum(1 for c in cases if c["source"] == "solver_edge_case")

    for idx, approach in enumerate(solver.approaches):
        if norm_lang == "python":
            compile_ok, compile_err, case_results = _verify_python_approach(
                approach.code, cases, timeout, capture_trace=True
            )
        elif norm_lang == "c++":
            compile_ok, compile_err, case_results = _verify_cpp_approach(
                approach.code, cases, timeout
            )
        elif norm_lang == "c":
            compile_ok, compile_err, case_results = _verify_c_approach(
                approach.code, cases, timeout
            )
        else:
            compile_ok, compile_err, case_results = _verify_java_approach(
                approach.code, cases, timeout
            )

        passed_ex = sum(1 for r in case_results if r.source == "problem_example" and r.passed)
        passed_ed = sum(1 for r in case_results if r.source == "solver_edge_case" and r.passed)
        runnable = [r for r in case_results if r.status != "unsupported"]
        app_ok = compile_ok and bool(runnable) and all(r.passed for r in runnable)
        if not compile_ok or any(not r.passed for r in runnable):
            all_ok = False
        if any(r.source == "problem_example" and not r.passed and r.status != "unsupported" for r in case_results):
            any_example_failed = True
        if any(r.source == "solver_edge_case" and not r.passed and r.status != "unsupported" for r in case_results):
            any_edge_failed = True

        approach_reports.append(ApproachVerificationResult(
            approach_index=idx,
            approach_tier=approach.approach_tier,
            approach_name=approach.approach_name,
            language=norm_lang,
            compile_ok=compile_ok,
            compile_error=compile_err,
            passed_examples=passed_ex,
            total_examples=total_examples,
            passed_edge_cases=passed_ed,
            total_edge_cases=total_edges,
            all_passed=app_ok,
            case_results=case_results,
        ))

    if not solver.approaches or not cases:
        all_ok = False

    passed_approaches = sum(1 for a in approach_reports if a.all_passed)
    summary = (
        f"{passed_approaches}/{len(approach_reports)} approach(es) passed "
        f"({total_examples} example(s), {total_edges} edge case(s)) in {norm_lang}."
    )
    return TracerReport(
        problem_number=problem_number,
        language=norm_lang,
        sandbox_available=True,
        all_passed=all_ok,
        examples_verified=bool(total_examples > 0 and not any_example_failed and all(a.compile_ok for a in approach_reports)),
        edge_cases_verified=bool(total_edges == 0 or (not any_edge_failed and all(a.compile_ok for a in approach_reports))),
        approaches=approach_reports,
        summary=summary,
    )
