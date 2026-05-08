"""Issue model — the core unit of a code review finding."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class Category(str, Enum):
    BUG = "bug"
    SECURITY = "security"
    PERFORMANCE = "performance"
    STYLE = "style"
    TYPO = "typo"


class Issue(BaseModel):
    """A single issue found during code review."""

    id: str = Field(description="Unique ID, e.g. 'ISS-001'")
    file: str = Field(description="Relative file path")
    line_start: int = Field(description="Start line of the issue")
    line_end: int = Field(description="End line of the issue")
    severity: Severity = Field(description="How severe this issue is")
    category: Category = Field(description="Type of issue")
    title: str = Field(description="One-line summary")
    description: str = Field(description="Detailed explanation of the problem")
    suggestion: str = Field(default="", description="Suggested fix or remediation")
    code_snippet: str = Field(default="", description="Relevant code excerpt")
    confidence: float = Field(
        default=0.0, ge=0.0, le=1.0, description="Confidence score 0-1"
    )
    is_auto_fixable: bool = Field(
        default=False, description="Whether this issue can be auto-fixed"
    )

    def is_eligible_for_auto_fix(self) -> bool:
        """Check if this issue meets auto-fix criteria."""
        return (
            self.is_auto_fixable
            and self.severity in (Severity.LOW, Severity.INFO)
            and self.category in (Category.STYLE, Category.TYPO)
        )
