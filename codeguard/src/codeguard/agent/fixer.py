"""Auto-Fix Agent — generates and applies safe fixes for simple issues."""

import difflib
from pathlib import Path
from typing import Optional

from ..api.client import AnthropicClient
from ..api.prompts import FIX_SYSTEM_PROMPT
from ..models.issue import Issue
from ..models.report import FixResult
from ..utils.logger import setup_logger

logger = setup_logger(__name__)

# Only these categories are eligible for auto-fix
SAFE_CATEGORIES = {"style", "typo"}

# Only these severities are auto-fixed
SAFE_SEVERITIES = {"low", "info"}


class FixAgent:
    """Agent that attempts to auto-fix simple, safe issues.

    Safety constraints (hard gates):
    - Only fixes style and typo categories
    - Only fixes low and info severity
    - Never modifies security, bug, or performance issues
    - Reports failures transparently
    """

    def __init__(self, client: AnthropicClient):
        self.client = client

    def can_auto_fix(self, issue: Issue) -> bool:
        """Check if an issue is eligible for auto-fix."""
        return (
            issue.category.value in SAFE_CATEGORIES
            and issue.severity.value in SAFE_SEVERITIES
            and issue.is_auto_fixable
        )

    def auto_fix(
        self,
        issues: list[Issue],
        repo_path: str = ".",
    ) -> list[FixResult]:
        """Attempt auto-fix on eligible issues.

        Args:
            issues: List of issues from the review report.
            repo_path: Path to the repository root.

        Returns:
            List of FixResult objects, one per attempted fix.
        """
        results: list[FixResult] = []

        for issue in issues:
            if not self.can_auto_fix(issue):
                results.append(
                    FixResult(
                        issue_id=issue.id,
                        file=issue.file,
                        success=False,
                        error=f"Not eligible: category={issue.category.value}, "
                        f"severity={issue.severity.value}",
                    )
                )
                continue

            try:
                result = self._fix_single(issue, repo_path)
                results.append(result)
            except Exception as e:
                logger.error(f"Fix failed for {issue.id}: {e}")
                results.append(
                    FixResult(
                        issue_id=issue.id,
                        file=issue.file,
                        success=False,
                        error=str(e),
                    )
                )

        return results

    def _fix_single(self, issue: Issue, repo_path: str) -> FixResult:
        """Generate and validate a fix for a single issue."""
        # Build the fix prompt
        user_content = (
            f"Fix the following issue in file '{issue.file}':\n\n"
            f"Title: {issue.title}\n"
            f"Description: {issue.description}\n"
            f"Suggestion: {issue.suggestion}\n"
            f"Lines {issue.line_start}-{issue.line_end}:\n"
            f"```\n{issue.code_snippet}\n```\n\n"
            "Return the fixed code block as JSON."
        )

        response = self.client.send_message(
            system_prompt=FIX_SYSTEM_PROMPT,
            user_content=user_content,
            cache_system=True,
        )

        fixed_code = response.get("fixed_code", "")
        explanation = response.get("explanation", "")

        if not fixed_code:
            return FixResult(
                issue_id=issue.id,
                file=issue.file,
                success=False,
                error=f"API refused: {explanation}",
            )

        # Generate a unified diff for the fix
        original = issue.code_snippet
        diff = "\n".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                fixed_code.splitlines(keepends=True),
                fromfile=f"a/{issue.file}",
                tofile=f"b/{issue.file}",
                lineterm="",
            )
        )

        # Basic validation
        validation = self._validate_fix(original, fixed_code, issue)

        return FixResult(
            issue_id=issue.id,
            file=issue.file,
            success=validation == "ok",
            original_lines=original,
            fixed_lines=fixed_code,
            diff=diff,
            validation_notes=validation,
        )

    def _validate_fix(
        self, original: str, fixed: str, issue: Issue
    ) -> str:
        """Basic validation that the fix is safe."""
        # Don't allow fixes that are dramatically different
        if len(fixed) == 0:
            return "Fixed code is empty"

        if len(fixed) < len(original) * 0.3:
            return "Fixed code is suspiciously shorter than original"

        if len(fixed) > len(original) * 3:
            return "Fixed code is suspiciously longer than original"

        # For Python files, check basic syntax
        if issue.file.endswith(".py"):
            try:
                compile(fixed, "<fix>", "exec")
            except SyntaxError as e:
                return f"Python syntax error in fix: {e}"

        return "ok"

    def apply_fix(self, result: FixResult, repo_path: str = ".") -> bool:
        """Apply a successful fix to the actual file.

        Args:
            result: A successful FixResult.
            repo_path: Repository root path.

        Returns:
            True if the fix was applied successfully.
        """
        if not result.success:
            logger.warning(f"Cannot apply failed fix: {result.issue_id}")
            return False

        filepath = Path(repo_path) / result.file
        if not filepath.exists():
            logger.error(f"File not found: {filepath}")
            return False

        try:
            content = filepath.read_text(encoding="utf-8")
            # Replace original lines with fixed lines
            if result.original_lines in content:
                new_content = content.replace(
                    result.original_lines, result.fixed_lines, 1
                )
                filepath.write_text(new_content, encoding="utf-8")
                logger.info(f"Applied fix for {result.issue_id} in {result.file}")
                return True
            else:
                logger.error(
                    f"Original lines not found in {result.file} — file may have changed"
                )
                return False
        except (OSError, UnicodeDecodeError) as e:
            logger.error(f"Failed to apply fix: {e}")
            return False
