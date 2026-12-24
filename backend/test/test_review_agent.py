import pytest
from backend.schemas.review_schema import ReviewEvidence, ReviewIssue


def test_review_issue_requires_evidence():
    with pytest.raises(ValueError):
        ReviewIssue(severity="major", category="visual", description="Objects overlap.",
                    fix_suggestion="Move the pointer.", evidence=[])


def test_review_issue_accepts_concrete_evidence():
    issue = ReviewIssue(severity="minor", category="visual", description="Label is close to node.",
        fix_suggestion="Increase spacing.", evidence=[ReviewEvidence(
            artifact="frame", location="scene 2 at 00:03", observed="Label touches the node border.")])
    assert issue.evidence[0].artifact == "frame"
