"""Shared pytest fixtures for CodeGuard tests."""

import json
from pathlib import Path
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_diff_text() -> str:
    """Load the sample diff fixture."""
    return (FIXTURES_DIR / "sample_diff.patch").read_text(encoding="utf-8")


@pytest.fixture
def sample_bug_code() -> str:
    """Load the sample buggy Python code fixture."""
    return (FIXTURES_DIR / "sample_bug.py").read_text(encoding="utf-8")


@pytest.fixture
def mock_anthropic_response_issues():
    """Mock API response with 2 issues."""
    return {
        "issues": [
            {
                "id": "ISS-001",
                "file": "src/auth.py",
                "line_start": 10,
                "line_end": 10,
                "severity": "high",
                "category": "security",
                "title": "SQL injection vulnerability",
                "description": "Username concatenated into SQL query.",
                "suggestion": "Use parameterized queries.",
                "code_snippet": 'query = "SELECT * FROM users WHERE name = \'" + username + "\'"',
                "confidence": 0.95,
                "is_auto_fixable": False,
            },
            {
                "id": "ISS-002",
                "file": "src/utils.py",
                "line_start": 1,
                "line_end": 2,
                "severity": "low",
                "category": "typo",
                "title": "Typos in function name and return",
                "description": "'caluclate' -> 'calculate', 'retrun' -> 'return'.",
                "suggestion": "Fix spelling.",
                "code_snippet": "def caluclate_discount(price, rate):\n    retrun price * (1 - rate)",
                "confidence": 0.98,
                "is_auto_fixable": True,
            },
        ]
    }


@pytest.fixture
def mock_anthropic_response_empty():
    """Mock API response with no issues."""
    return {"issues": []}


@pytest.fixture
def mock_anthropic_response_fix():
    """Mock API response for a fix request."""
    return {
        "fixed_code": "def calculate_discount(price, rate):\n    return price * (1 - rate)",
        "explanation": "Fixed typos: 'caluclate' -> 'calculate', 'retrun' -> 'return'",
    }


class MockUsage:
    input_tokens = 500
    output_tokens = 200
    cache_read_input_tokens = 0
    cache_creation_input_tokens = 2000


class MockResponse:
    """Mock Anthropic API response."""

    def __init__(self, data: dict[str, Any]):
        self._data = data
        self.usage = MockUsage()
        self.content = [
            MagicMock(
                type="text",
                text=json.dumps(data),
            )
        ]


class MockAnthropicClient:
    """Mock version of AnthropicClient that returns canned responses."""

    def __init__(self, response_data: Optional[dict] = None):
        self.response_data = response_data or {"issues": []}
        self.model = "claude-sonnet-4-6"
        self.cache_enabled = True

        # Usage tracking mimics
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.cache_hits = 0
        self.cache_misses = 0
        self.cache_write_tokens = 0

    def send_message(self, **kwargs) -> dict[str, Any]:
        """Return the canned response data."""
        self.total_input_tokens += 500
        self.total_output_tokens += 200
        self.cache_hits += 1
        return self.response_data

    @property
    def cache_stats(self) -> dict[str, Any]:
        return {
            "hits": self.cache_hits,
            "misses": self.cache_misses,
            "hit_rate": 0.8,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "cache_write_tokens": self.cache_write_tokens,
        }


@pytest.fixture
def mock_client(mock_anthropic_response_issues):
    """Create a mock AnthropicClient."""
    return MockAnthropicClient(response_data=mock_anthropic_response_issues)


@pytest.fixture
def mock_client_empty(mock_anthropic_response_empty):
    """Create a mock AnthropicClient that returns no issues."""
    return MockAnthropicClient(response_data=mock_anthropic_response_empty)
