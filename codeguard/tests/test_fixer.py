"""Tests for the FixAgent."""

import pytest

from codeguard.agent.fixer import FixAgent
from codeguard.models.issue import Category, Issue, Severity


class TestFixAgent:
    """Tests for the FixAgent."""

    @pytest.fixture
    def fixable_typo(self) -> Issue:
        return Issue(
            id="ISS-001",
            file="utils.py",
            line_start=1,
            line_end=2,
            severity=Severity.LOW,
            category=Category.TYPO,
            title="Typo in function name",
            description="'caluclate' should be 'calculate'.",
            suggestion="Rename to 'calculate_discount'.",
            code_snippet="def caluclate_discount(price, rate):\n    retrun price * (1 - rate)",
            confidence=0.98,
            is_auto_fixable=True,
        )

    @pytest.fixture
    def unfixable_bug(self) -> Issue:
        return Issue(
            id="ISS-002",
            file="auth.py",
            line_start=10,
            line_end=10,
            severity=Severity.HIGH,
            category=Category.SECURITY,
            title="SQL injection",
            description="Dangerous SQL query construction.",
            suggestion="Use parameterized queries.",
            code_snippet='db.query("SELECT * FROM users WHERE name = \'" + username + "\'")',
            confidence=0.95,
            is_auto_fixable=False,
        )

    @pytest.fixture
    def fixable_style(self) -> Issue:
        return Issue(
            id="ISS-003",
            file="app.py",
            line_start=5,
            line_end=5,
            severity=Severity.LOW,
            category=Category.STYLE,
            title="Missing type annotation",
            description="Function parameter lacks type hint.",
            suggestion="Add type hints: def process(data: list) -> list:",
            code_snippet="def process(data):",
            confidence=0.85,
            is_auto_fixable=True,
        )

    def test_can_auto_fix_typo(self, fixable_typo):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient()
        agent = FixAgent(client)
        assert agent.can_auto_fix(fixable_typo)

    def test_cannot_auto_fix_bug(self, unfixable_bug):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient()
        agent = FixAgent(client)
        assert not agent.can_auto_fix(unfixable_bug)

    def test_can_auto_fix_style(self, fixable_style):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient()
        agent = FixAgent(client)
        assert agent.can_auto_fix(fixable_style)

    def test_auto_fix_typo(self, fixable_typo, mock_anthropic_response_fix):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient(response_data=mock_anthropic_response_fix)
        agent = FixAgent(client)

        results = agent.auto_fix([fixable_typo])
        assert len(results) == 1
        assert results[0].success
        assert "calculate" in results[0].fixed_lines
        assert "return" in results[0].fixed_lines

    def test_auto_fix_bug_refused(self, unfixable_bug):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient()
        agent = FixAgent(client)

        results = agent.auto_fix([unfixable_bug])
        assert len(results) == 1
        assert not results[0].success
        assert "Not eligible" in results[0].error

    def test_auto_fix_mixed(self, fixable_typo, unfixable_bug, mock_anthropic_response_fix):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient(response_data=mock_anthropic_response_fix)
        agent = FixAgent(client)

        results = agent.auto_fix([fixable_typo, unfixable_bug])
        assert len(results) == 2

        # First should succeed (typo)
        assert results[0].success

        # Second should fail (security bug)
        assert not results[1].success

    def test_validate_fix_syntax_error(self, fixable_typo):
        from tests.conftest import MockAnthropicClient

        # Fix that introduces a syntax error
        bad_fix = {
            "fixed_code": "def calculate_discount(price, rate)\n    return price * (1 - rate",
            "explanation": "Bad fix",
        }
        client = MockAnthropicClient(response_data=bad_fix)
        agent = FixAgent(client)

        validation = agent._validate_fix(
            fixable_typo.code_snippet, bad_fix["fixed_code"], fixable_typo
        )
        assert "syntax" in validation.lower() or "SyntaxError" in validation

    def test_validate_fix_empty(self, fixable_typo):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient()
        agent = FixAgent(client)

        validation = agent._validate_fix(fixable_typo.code_snippet, "", fixable_typo)
        assert "empty" in validation.lower()

    def test_validate_fix_ok(self, fixable_typo):
        from tests.conftest import MockAnthropicClient

        client = MockAnthropicClient()
        agent = FixAgent(client)

        good_fix = "def calculate_discount(price, rate):\n    return price * (1 - rate)"
        validation = agent._validate_fix(
            fixable_typo.code_snippet, good_fix, fixable_typo
        )
        assert validation == "ok"


class TestFixResult:
    """Tests for the FixResult model."""

    def test_fix_result_success(self):
        from codeguard.models.report import FixResult

        result = FixResult(
            issue_id="ISS-001",
            file="test.py",
            success=True,
            original_lines="def foo():\n    pass",
            fixed_lines="def bar():\n    pass",
            diff="-def foo():\n+def bar():\n     pass",
            validation_notes="ok",
        )
        assert result.success
        assert result.error == ""

    def test_fix_result_failure(self):
        from codeguard.models.report import FixResult

        result = FixResult(
            issue_id="ISS-001",
            file="test.py",
            success=False,
            error="Cannot auto-fix: logic change required",
        )
        assert not result.success
        assert result.error
