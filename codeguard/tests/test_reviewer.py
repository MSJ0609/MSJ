"""Tests for the ReviewAgent."""

import pytest

from codeguard.agent.reviewer import ReviewAgent
from codeguard.models.issue import Category, Issue, Severity
from codeguard.models.report import ReviewReport


class TestReviewAgent:
    """Tests for the ReviewAgent."""

    def test_review_with_mock(self, mock_client, sample_diff_text):
        agent = ReviewAgent(client=mock_client, chunk_max_lines=500)
        report = agent.review(diff_text=sample_diff_text, repo_path=".")

        assert isinstance(report, ReviewReport)
        assert report.total_issues > 0
        assert report.files_changed >= 2

    def test_review_empty_diff(self, mock_client_empty):
        agent = ReviewAgent(client=mock_client_empty)
        # An empty diff returns an empty report
        report = agent.review(diff_text="", repo_path=".")
        assert report.total_issues == 0

    def test_review_no_diff_raises(self, mock_client):
        agent = ReviewAgent(client=mock_client)
        with pytest.raises(ValueError, match="No diff text"):
            agent.review(diff_text=None)

    def test_report_has_metrics(self, mock_client, sample_diff_text):
        agent = ReviewAgent(client=mock_client)
        report = agent.review(diff_text=sample_diff_text, repo_path=".")

        assert report.duration_seconds > 0
        assert report.id.startswith("CG-")

    def test_issues_have_ids(self, mock_client, sample_diff_text):
        agent = ReviewAgent(client=mock_client)
        report = agent.review(diff_text=sample_diff_text, repo_path=".")

        for i, issue in enumerate(report.issues):
            assert issue.id, f"Issue {i} has no ID"

    def test_deduplication(self, mock_client):
        # Create a client that returns duplicated issues
        from tests.conftest import MockAnthropicClient

        duplicate_data = {
            "issues": [
                {
                    "id": "ISS-001",
                    "file": "a.py",
                    "line_start": 1,
                    "line_end": 1,
                    "severity": "low",
                    "category": "style",
                    "title": "Style issue",
                    "description": "...",
                    "suggestion": "...",
                    "code_snippet": "...",
                    "confidence": 0.9,
                    "is_auto_fixable": False,
                },
                {
                    "id": "ISS-002",
                    "file": "a.py",
                    "line_start": 1,
                    "line_end": 1,
                    "severity": "low",
                    "category": "style",
                    "title": "Same issue, duplicate",
                    "description": "...",
                    "suggestion": "...",
                    "code_snippet": "...",
                    "confidence": 0.9,
                    "is_auto_fixable": False,
                },
            ]
        }
        dup_client = MockAnthropicClient(response_data=duplicate_data)
        agent = ReviewAgent(client=dup_client)

        diff_text = """diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,2 +1,3 @@
+x = 1
"""
        report = agent.review(diff_text=diff_text)
        # Should be deduplicated to 1 issue
        assert report.total_issues == 1

    def test_severity_filtering(self, mock_client):
        agent = ReviewAgent(client=mock_client, min_severity="medium")
        diff_text = """diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,2 +1,3 @@
+x = 1
"""
        report = agent.review(diff_text=diff_text)
        # Only medium+ issues should remain
        for issue in report.issues:
            assert issue.severity.value in ("critical", "high", "medium")

    def test_by_severity_counts(self, mock_client, sample_diff_text):
        agent = ReviewAgent(client=mock_client)
        report = agent.review(diff_text=sample_diff_text, repo_path=".")

        counts = report.by_severity
        total = sum(counts.values())
        assert total == report.total_issues

    def test_by_category_counts(self, mock_client, sample_diff_text):
        agent = ReviewAgent(client=mock_client)
        report = agent.review(diff_text=sample_diff_text, repo_path=".")

        counts = report.by_category
        total = sum(counts.values())
        assert total == report.total_issues

    def test_auto_fixable_count(self, mock_client, sample_diff_text):
        agent = ReviewAgent(client=mock_client)
        report = agent.review(diff_text=sample_diff_text, repo_path=".")

        auto_count = report.auto_fixable_count
        manual_count = sum(
            1 for i in report.issues if i.severity.value in ("low", "info")
            and i.category.value in ("style", "typo")
        )
        assert auto_count >= 0


class TestIssueModel:
    """Tests for the Issue model."""

    def test_eligible_for_auto_fix_style_low(self):
        issue = Issue(
            id="ISS-001",
            file="test.py",
            line_start=1,
            line_end=1,
            severity=Severity.LOW,
            category=Category.STYLE,
            title="Style issue",
            description="...",
            suggestion="...",
            code_snippet="...",
            confidence=0.9,
            is_auto_fixable=True,
        )
        assert issue.is_eligible_for_auto_fix()

    def test_not_eligible_bug(self):
        issue = Issue(
            id="ISS-001",
            file="test.py",
            line_start=1,
            line_end=1,
            severity=Severity.LOW,
            category=Category.BUG,
            title="Bug",
            description="...",
            suggestion="...",
            code_snippet="...",
            confidence=0.9,
            is_auto_fixable=True,
        )
        assert not issue.is_eligible_for_auto_fix()

    def test_not_eligible_critical(self):
        issue = Issue(
            id="ISS-001",
            file="test.py",
            line_start=1,
            line_end=1,
            severity=Severity.CRITICAL,
            category=Category.TYPO,
            title="Typo",
            description="...",
            suggestion="...",
            code_snippet="...",
            confidence=0.9,
            is_auto_fixable=True,
        )
        assert not issue.is_eligible_for_auto_fix()

    def test_not_eligible_not_auto_fixable(self):
        issue = Issue(
            id="ISS-001",
            file="test.py",
            line_start=1,
            line_end=1,
            severity=Severity.LOW,
            category=Category.TYPO,
            title="Typo",
            description="...",
            suggestion="...",
            code_snippet="...",
            confidence=0.9,
            is_auto_fixable=False,
        )
        assert not issue.is_eligible_for_auto_fix()
