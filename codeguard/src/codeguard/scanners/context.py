"""File context collector — reads surrounding code for richer diff context."""

from pathlib import Path
from typing import Optional


def read_file_context(
    filepath: str,
    base_path: str = ".",
    context_lines: int = 10,
) -> str:
    """Read a file and return its full content as context.

    For very large files (>2000 lines), returns a summary instead.
    """
    full_path = Path(base_path) / filepath
    if not full_path.exists():
        return f"[File not found: {filepath}]"

    try:
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except (OSError, PermissionError):
        return f"[Cannot read file: {filepath}]"

    if len(lines) <= 2000:
        return "".join(lines)

    # For large files, return first + last 500 lines
    head = "".join(lines[:500])
    tail = "".join(lines[-500:])
    return (
        f"[Large file ({len(lines)} lines total) — showing first and last 500 lines]\n"
        f"{head}\n... [{len(lines) - 1000} lines omitted] ...\n{tail}"
    )


def get_file_summary(filepath: str, base_path: str = ".") -> Optional[dict]:
    """Get basic stats about a file for context."""
    full_path = Path(base_path) / filepath
    if not full_path.exists():
        return None

    try:
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        lines = content.split("\n")
        return {
            "path": filepath,
            "lines": len(lines),
            "size_bytes": len(content),
            "extension": full_path.suffix,
            "has_shebang": lines[0].startswith("#!") if lines else False,
        }
    except (OSError, PermissionError):
        return None
