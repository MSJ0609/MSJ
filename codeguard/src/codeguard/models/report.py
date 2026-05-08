"""Report models — aggregated review results and fix tracking."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from .issue import Category, Issue, Severity


class ReviewReport(BaseModel):
    """Aggregated report from a code review session."""

    id: str = Field(description="Unique report ID (timestamp-based)")
    created_at: str = Field(
        default_factory=lambda: datetime.now().isoformat(), description="ISO timestamp"
    )
    repo_path: str = Field(default="", description="Git repository path")
    commit_range: str = Field(default="", description="Reviewed commit range")
    files_changed: int = Field(default=0, description="Number of files in the diff")
    lines_added: int = Field(default=0)
    lines_deleted: int = Field(default=0)
    issues: list[Issue] = Field(default_factory=list)

    # Cache & cost metrics
    cache_hit_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    tokens_used: int = Field(default=0, description="Total tokens consumed")
    tokens_saved_by_cache: int = Field(default=0)
    duration_seconds: float = Field(default=0.0)

    @property
    def total_issues(self) -> int:
        return len(self.issues)

    @property
    def by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {s.value: 0 for s in Severity}
        for issue in self.issues:
            counts[issue.severity.value] += 1
        return counts

    @property
    def by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {c.value: 0 for c in Category}
        for issue in self.issues:
            counts[issue.category.value] += 1
        return counts

    @property
    def auto_fixable_count(self) -> int:
        return sum(1 for i in self.issues if i.is_eligible_for_auto_fix())


class FixResult(BaseModel):
    """Result of an auto-fix attempt for a single issue."""

    issue_id: str
    file: str
    success: bool
    original_lines: str = Field(default="")
    fixed_lines: str = Field(default="")
    diff: str = Field(default="", description="Unified diff of the fix")
    validation_notes: str = Field(default="")
    error: str = Field(default="")


class CacheStats(BaseModel):
    """Cache performance statistics."""

    hits: int = Field(default=0)
    misses: int = Field(default=0)
    ttl_seconds: int = Field(default=300)
    estimated_tokens_saved: int = Field(default=0)
    estimated_cost_saved_usd: float = Field(default=0.0)

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        if total == 0:
            return 0.0
        return self.hits / total

    @property
    def total_requests(self) -> int:
        return self.hits + self.misses
