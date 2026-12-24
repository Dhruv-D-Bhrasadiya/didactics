"""LeetCode source integration tests are opt-in to avoid network calls during unit-test collection."""
import os
import pytest


@pytest.mark.skipif(os.getenv("RUN_LEETCODE_INTEGRATION") != "1",
                    reason="Set RUN_LEETCODE_INTEGRATION=1 to run the live LeetCode integration test.")
def test_fetch_problem_returns_problem_payload():
    from backend.services.leetcode_source import fetch_problem
    result = fetch_problem(142, language="python")
    assert isinstance(result, dict)
    assert result.get("problem_number") == 142
    assert result.get("description")
