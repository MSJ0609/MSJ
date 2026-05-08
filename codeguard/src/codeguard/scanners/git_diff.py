"""Git diff parser — converts raw diffs into structured chunks for review."""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class DiffChunk:
    """A reviewable chunk of a git diff."""

    file: str
    lines_added: list[tuple[int, str]] = field(default_factory=list)  # (line_no, content)
    lines_deleted: list[tuple[int, str]] = field(default_factory=list)
    header: str = ""
    language: str = ""  # inferred from file extension

    @property
    def line_count(self) -> int:
        return max(len(self.lines_added), len(self.lines_deleted))

    @property
    def is_empty(self) -> bool:
        return not self.lines_added and not self.lines_deleted

    def to_text(self) -> str:
        """Render chunk as a human-readable text block for the LLM."""
        lines = [f"File: {self.file}"]
        if self.header:
            lines.append(f"Context: {self.header}")
        lines.append("```" + (self.language or ""))
        for line_no, content in self.lines_added:
            lines.append(f"+ {content}")
        for line_no, content in self.lines_deleted:
            lines.append(f"- {content}")
        lines.append("```")
        return "\n".join(lines)


def _infer_language(filepath: str) -> str:
    ext = Path(filepath).suffix.lower()
    mapping = {
        ".py": "python",
        ".js": "javascript",
        ".ts": "typescript",
        ".tsx": "tsx",
        ".jsx": "jsx",
        ".go": "go",
        ".rs": "rust",
        ".java": "java",
        ".c": "c",
        ".cpp": "cpp",
        ".h": "c",
        ".hpp": "cpp",
        ".cs": "csharp",
        ".rb": "ruby",
        ".php": "php",
        ".swift": "swift",
        ".kt": "kotlin",
        ".sql": "sql",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".json": "json",
        ".toml": "toml",
        ".md": "markdown",
        ".sh": "bash",
        ".ps1": "powershell",
    }
    return mapping.get(ext, "")


def parse_diff_text(diff_text: str) -> list[DiffChunk]:
    """Parse raw unified diff text into structured DiffChunks.

    Args:
        diff_text: Raw unified diff output (from git diff).

    Returns:
        List of DiffChunks, one per changed file section.
    """
    chunks: list[DiffChunk] = []
    current: Optional[DiffChunk] = None

    file_header_re = re.compile(r"^diff --git a/(.+) b/(.+)$")
    hunk_header_re = re.compile(r"^@@ -(\d+),?\d* \+(\d+),?\d* @@(.*)$")

    for line in diff_text.split("\n"):
        # New file section
        file_match = file_header_re.match(line)
        if file_match:
            if current and not current.is_empty:
                chunks.append(current)
            filepath = file_match.group(2)  # b/path
            current = DiffChunk(
                file=filepath,
                language=_infer_language(filepath),
            )
            continue

        if current is None:
            continue

        # Hunk header
        hunk_match = hunk_header_re.match(line)
        if hunk_match:
            current.header = line
            continue

        # Added line
        if line.startswith("+") and not line.startswith("+++"):
            current.lines_added.append((len(current.lines_added) + 1, line[1:]))

        # Deleted line
        elif line.startswith("-") and not line.startswith("---"):
            current.lines_deleted.append((len(current.lines_deleted) + 1, line[1:]))

    if current and not current.is_empty:
        chunks.append(current)

    return chunks


def get_staged_diff(repo_path: Optional[str] = None) -> str:
    """Get the staged diff from a git repository."""
    cmd = ["git", "diff", "--cached", "--unified=5"]
    return _run_git(cmd, repo_path)


def get_unstaged_diff(repo_path: Optional[str] = None) -> str:
    """Get the unstaged diff from a git repository."""
    cmd = ["git", "diff", "--unified=5"]
    return _run_git(cmd, repo_path)


def get_commit_diff(
    commit_spec: str, repo_path: Optional[str] = None
) -> str:
    """Get the diff for a commit or commit range.

    Args:
        commit_spec: e.g., 'HEAD~1', 'main..feature', 'abc123'
        repo_path: Optional path to the git repo.
    """
    cmd = ["git", "diff", "--unified=5", commit_spec]
    return _run_git(cmd, repo_path)


def _run_git(cmd: list[str], repo_path: Optional[str] = None) -> str:
    """Run a git command and return stdout."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=repo_path or Path.cwd(),
            timeout=30,
        )
        return result.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        raise RuntimeError(f"Git command failed: {' '.join(cmd)}: {e}")


def chunk_for_review(
    chunks: list[DiffChunk],
    max_lines: int = 500,
    overlap: int = 20,
) -> list[list[DiffChunk]]:
    """Group DiffChunks into batches that fit within token/line limits.

    Strategy:
    - Files < max_lines stay as individual chunks
    - Multiple small files are batched together
    - Large files are NOT split (would lose context); they're flagged for separate handling

    Returns list of chunk groups, each group is sent as one API call.
    """
    if not chunks:
        return []

    groups: list[list[DiffChunk]] = []
    current_group: list[DiffChunk] = []
    current_lines = 0

    for chunk in chunks:
        chunk_lines = chunk.line_count

        if chunk_lines > max_lines:
            # Large file — give it its own group
            if current_group:
                groups.append(current_group)
                current_group = []
                current_lines = 0
            groups.append([chunk])
        elif current_lines + chunk_lines > max_lines:
            groups.append(current_group)
            current_group = [chunk]
            current_lines = chunk_lines
        else:
            current_group.append(chunk)
            current_lines += chunk_lines + overlap

    if current_group:
        groups.append(current_group)

    return groups
