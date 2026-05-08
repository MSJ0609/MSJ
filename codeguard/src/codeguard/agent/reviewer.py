"""Code Review Agent — orchestrates diff chunking, API calls, and report aggregation."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

from ..api.client import AnthropicClient
from ..api.prompts import REVIEW_SYSTEM_PROMPT
from ..models.issue import Category, Issue, Severity
from ..models.report import ReviewReport
from ..scanners.git_diff import DiffChunk, chunk_for_review, parse_diff_text
from ..utils.logger import setup_logger
from .cache_manager import PromptCacheManager

logger = setup_logger(__name__)

SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


class ReviewAgent:
    """Core agent that reviews code diffs using Claude API.

    Usage:
        agent = ReviewAgent(client)
        report = agent.review(diff_text="...", repo_path=".")

    The agent handles:
    - Parsing raw diffs into structured chunks
    - Smart batching to stay within context windows
    - Parallel API calls for efficiency
    - Response parsing and deduplication
    - Report aggregation with severity categorization
    """

    def __init__(
        self,
        client: AnthropicClient,
        chunk_max_lines: int = 500,
        max_concurrent: int = 4,
        min_severity: str = "low",
        enabled_categories: Optional[list[str]] = None,
    ):
        self.client = client
        self.chunk_max_lines = chunk_max_lines
        self.max_concurrent = max_concurrent
        self.min_severity = min_severity
        self.enabled_categories = enabled_categories or [
            "bug", "security", "performance", "style", "typo"
        ]
        self.cache = PromptCacheManager(
            ttl_seconds=getattr(client, "cache_enabled", True) and 300 or 0
        )

    def review(
        self,
        diff_text: Optional[str] = None,
        repo_path: str = ".",
        commit_range: str = "",
    ) -> ReviewReport:
        """Run a full code review on a diff.

        Args:
            diff_text: Raw unified diff text. If None, raises ValueError.
            repo_path: Path to the git repository (for context reading).
            commit_range: Human-readable commit description for the report.

        Returns:
            ReviewReport with all found issues and metrics.
        """
        if not diff_text:
            raise ValueError(
                "No diff text provided. Use parse_diff_text() or pass diff_text directly."
            )

        start_time = time.time()

        # Parse diff
        chunks = parse_diff_text(diff_text)
        if not chunks:
            return ReviewReport(
                id=self._generate_id(),
                repo_path=repo_path,
                commit_range=commit_range,
            )

        # Group into API-call-sized batches
        groups = chunk_for_review(chunks, max_lines=self.chunk_max_lines)

        # Count diff stats
        lines_added = sum(len(c.lines_added) for c in chunks)
        lines_deleted = sum(len(c.lines_deleted) for c in chunks)
        files_changed = len(set(c.file for c in chunks))

        # Review each group (parallel for multiple groups)
        all_issues: list[Issue] = []

        if len(groups) == 1:
            issues = self._review_group(groups[0])
            all_issues.extend(issues)
        else:
            with ThreadPoolExecutor(max_workers=self.max_concurrent) as executor:
                futures = {
                    executor.submit(self._review_group, group): i
                    for i, group in enumerate(groups)
                }
                for future in as_completed(futures):
                    try:
                        issues = future.result()
                        all_issues.extend(issues)
                    except Exception as e:
                        logger.error(f"Review group failed: {e}")

        # Deduplicate and sort
        all_issues = self._deduplicate(all_issues)
        all_issues = self._filter_severity(all_issues)
        all_issues.sort(key=lambda i: (SEVERITY_ORDER.get(i.severity, 99), i.file))

        # Generate IDs
        for idx, issue in enumerate(all_issues):
            if not issue.id or issue.id.startswith("ISS-"):
                issue.id = f"ISS-{idx + 1:03d}"

        duration = time.time() - start_time
        cache_stats = self.client.cache_stats

        return ReviewReport(
            id=self._generate_id(),
            repo_path=repo_path,
            commit_range=commit_range,
            files_changed=files_changed,
            lines_added=lines_added,
            lines_deleted=lines_deleted,
            issues=all_issues,
            cache_hit_rate=cache_stats.get("hit_rate", 0.0),
            tokens_used=cache_stats.get("total_input_tokens", 0)
            + cache_stats.get("total_output_tokens", 0),
            tokens_saved_by_cache=cache_stats.get("cache_write_tokens", 0),
            duration_seconds=round(duration, 2),
        )

    def _review_group(self, group: list[DiffChunk]) -> list[Issue]:
        """Review a single group of diff chunks."""
        # Build the user message
        parts = [
            "Review the following code changes. For each issue, provide a JSON object as specified.",
        ]

        if len(group) > 1:
            parts.append(f"Reviewing {len(group)} changed files:\n")
        else:
            parts.append("Reviewing the following change:\n")

        for chunk in group:
            parts.append(chunk.to_text())
            parts.append("")

        user_content = "\n".join(parts)

        # Call the API
        response = self.client.send_message(
            system_prompt=REVIEW_SYSTEM_PROMPT,
            user_content=user_content,
            cache_system=True,
        )

        # Parse issues
        raw_issues = response.get("issues", [])
        if isinstance(raw_issues, str):
            logger.warning(f"Unexpected string response for issues: {raw_issues[:100]}")
            return []

        issues: list[Issue] = []
        for raw in raw_issues:
            try:
                # Ensure file is set from chunk if missing
                if not raw.get("file") and group:
                    raw["file"] = group[0].file
                issue = Issue(**raw)
                # Filter by enabled categories
                if issue.category.value in self.enabled_categories:
                    issues.append(issue)
            except Exception as e:
                logger.warning(f"Failed to parse issue: {e}, raw: {str(raw)[:200]}")

        return issues

    def _deduplicate(self, issues: list[Issue]) -> list[Issue]:
        """Remove duplicate issues (same file + same line range + same category)."""
        seen: set[tuple[str, int, int, str]] = set()
        unique: list[Issue] = []
        for issue in issues:
            key = (issue.file, issue.line_start, issue.line_end, issue.category.value)
            if key not in seen:
                seen.add(key)
                unique.append(issue)
            else:
                logger.debug(f"Dropped duplicate: {issue.id} -> {issue.title}")
        return unique

    def _filter_severity(self, issues: list[Issue]) -> list[Issue]:
        """Filter out issues below the minimum severity threshold."""
        min_order = SEVERITY_ORDER.get(Severity(self.min_severity), 99)
        return [i for i in issues if SEVERITY_ORDER.get(i.severity, 99) <= min_order]

    @staticmethod
    def _generate_id() -> str:
        return f"CG-{uuid.uuid4().hex[:8].upper()}"
