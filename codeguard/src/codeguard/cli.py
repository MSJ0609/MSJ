"""CodeGuard CLI — AI-powered code review from your terminal."""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from . import __version__
from .agent.fixer import FixAgent
from .agent.reviewer import ReviewAgent
from .api.client import AnthropicClient
from .models.issue import Category, Issue, Severity
from .models.report import ReviewReport
from .scanners.git_diff import (
    get_commit_diff,
    get_staged_diff,
    get_unstaged_diff,
    parse_diff_text,
)
from .utils.config import get_config
from .utils.logger import setup_logger

console = Console()
logger = setup_logger(__name__)

SEVERITY_COLORS = {
    "critical": "bold red",
    "high": "red",
    "medium": "yellow",
    "low": "dim",
    "info": "blue",
}

SEVERITY_ICONS = {
    "critical": "[bold red]■[/]",
    "high": "[red]▲[/]",
    "medium": "[yellow]●[/]",
    "low": "[dim]○[/]",
    "info": "[blue]◌[/]",
}


def _create_client() -> AnthropicClient:
    """Create an AnthropicClient from config or env vars."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    config = get_config()

    return AnthropicClient(
        model=config.get("api.model", "claude-sonnet-4-6"),
        max_tokens=config.get("api.max_tokens", 4096),
        temperature=config.get("api.temperature", 0.2),
        timeout=config.get("api.timeout", 120),
        max_retries=config.get("api.max_retries", 3),
        retry_base_delay=config.get("api.retry_base_delay", 2.0),
        cache_enabled=config.get("cache.enabled", True),
        api_key=api_key,
    )


def _check_api_key() -> bool:
    """Check if an API key is configured. Warn if not."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True
    console.print(
        "[yellow]⚠[/] No ANTHROPIC_API_KEY found in environment. "
        "Set it in .env or export it. "
        "[dim](CodeGuard will fall back to mock mode for testing.)[/]"
    )
    return False


def _print_report_summary(report: ReviewReport) -> None:
    """Print a formatted report summary using Rich."""
    # Header
    console.print()
    title = Text("CodeGuard Review Report", style="bold")
    console.print(
        Panel(
            f"[dim]ID:[/] {report.id}  |  "
            f"[dim]Files:[/] {report.files_changed}  |  "
            f"[dim]+{report.lines_added}[/] "
            f"[dim]-{report.lines_deleted}[/]  |  "
            f"[dim]Time:[/] {report.duration_seconds:.1f}s  |  "
            f"[dim]Tokens:[/] {report.tokens_used:,}",
            title=title,
            border_style="blue",
        )
    )

    # Severity breakdown
    sev_table = Table(title="Issues by Severity", show_header=True, header_style="bold")
    sev_table.add_column("Severity", style="dim")
    sev_table.add_column("Count", justify="right")
    sev_table.add_column("Bar", min_width=20)

    max_count = max(report.by_severity.values()) or 1
    for sev in ["critical", "high", "medium", "low", "info"]:
        count = report.by_severity.get(sev, 0)
        bar_width = int(count / max_count * 20) if count else 0
        bar = "█" * bar_width
        color = SEVERITY_COLORS.get(sev, "")
        sev_table.add_row(
            f"[{color}]{sev}[/]",
            str(count),
            f"[{color}]{bar}[/]",
        )
    sev_table.add_row("[bold]Total[/]", f"[bold]{report.total_issues}[/]", "")
    console.print(sev_table)

    # Category breakdown
    if report.total_issues > 0:
        cat_table = Table(title="Issues by Category", show_header=True, header_style="bold")
        cat_table.add_column("Category")
        cat_table.add_column("Count", justify="right")
        for cat in ["bug", "security", "performance", "style", "typo"]:
            count = report.by_category.get(cat, 0)
            if count > 0:
                cat_table.add_row(cat, str(count))
        console.print(cat_table)

    # Cache stats
    console.print(
        f"[dim]Cache hit rate: {report.cache_hit_rate:.0%}  |  "
        f"Tokens saved: {report.tokens_saved_by_cache:,}[/]"
    )


def _print_issues_table(issues: list[Issue], limit: int = 50) -> None:
    """Print issues as a Rich table."""
    if not issues:
        console.print("[green]✓ No issues found![/]")
        return

    table = Table(
        title=f"Issues ({len(issues)} found, showing {min(limit, len(issues))})",
        show_header=True,
        header_style="bold",
        min_width=120,
    )
    table.add_column("ID", style="dim", width=8)
    table.add_column("Sev", width=5)
    table.add_column("Cat", width=8)
    table.add_column("File:Line", width=30)
    table.add_column("Title", width=50)
    table.add_column("Conf", width=5, justify="right")

    for issue in issues[:limit]:
        icon = SEVERITY_ICONS.get(issue.severity.value, "?")
        sev_style = SEVERITY_COLORS.get(issue.severity.value, "")
        table.add_row(
            issue.id,
            f"[{sev_style}]{issue.severity.value[:3]}[/]",
            issue.category.value,
            f"{issue.file}:{issue.line_start}",
            issue.title[:50],
            f"{issue.confidence:.0%}",
        )

    console.print(table)


def _print_issue_detail(issue: Issue) -> None:
    """Print a single issue in detail."""
    color = SEVERITY_COLORS.get(issue.severity.value, "")
    icon = SEVERITY_ICONS.get(issue.severity.value, "?")

    console.print(
        Panel(
            f"[bold]{issue.title}[/]\n\n"
            f"{issue.description}\n\n"
            f"[bold {color}]Suggestion:[/] {issue.suggestion or 'N/A'}\n\n"
            f"[dim]Category: {issue.category.value}  |  "
            f"Severity: [{color}]{issue.severity.value}[/]  |  "
            f"Confidence: {issue.confidence:.0%}  |  "
            f"Auto-fixable: {'[green]yes[/]' if issue.is_eligible_for_auto_fix() else '[dim]no[/]'}[/]",
            title=f"{icon} {issue.id} — {issue.file}:{issue.line_start}-{issue.line_end}",
            border_style=color,
        )
    )

    if issue.code_snippet:
        lang = Path(issue.file).suffix.lstrip(".")
        console.print(
            Syntax(issue.code_snippet, lang or "text", theme="monokai", line_numbers=True)
        )


def _save_report(report: ReviewReport, fmt: str = "json") -> Optional[Path]:
    """Save the report to a file."""
    config = get_config()
    if not config.get("output.save_report", True):
        return None

    report_dir = Path(config.get("output.report_dir", "./reports"))
    report_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"codeguard_report_{timestamp}.{fmt}"
    filepath = report_dir / filename

    if fmt == "json":
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(report.model_dump_json(indent=2))
    elif fmt == "markdown":
        lines = [
            f"# CodeGuard Review Report — {report.id}",
            f"",
            f"- **Files changed**: {report.files_changed}",
            f"- **Lines**: +{report.lines_added} / -{report.lines_deleted}",
            f"- **Issues found**: {report.total_issues}",
            f"- **Duration**: {report.duration_seconds:.1f}s",
            f"- **Tokens**: {report.tokens_used:,}",
            f"",
            f"## Issues",
            f"",
        ]
        for issue in report.issues:
            lines.append(
                f"### {issue.id}: {issue.title} "
                f"`{issue.severity.value}` `{issue.category.value}`"
            )
            lines.append(f"- **File**: `{issue.file}:{issue.line_start}`")
            lines.append(f"- **Description**: {issue.description}")
            if issue.suggestion:
                lines.append(f"- **Suggestion**: {issue.suggestion}")
            lines.append("")
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    return filepath


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

@click.group()
@click.version_option(version=__version__, prog_name="CodeGuard")
@click.pass_context
def main(ctx: click.Context) -> None:
    """CodeGuard — AI-Powered Code Review & Auto-Fix Agent.

    Uses Claude API to analyze git diffs for bugs, security issues,
    performance problems, style violations, and typos.

    \b
    Quickstart:
      1. Set ANTHROPIC_API_KEY in your environment
      2. Run: codeguard review
      3. Or review a specific commit: codeguard review --commit HEAD~1
    """
    ctx.ensure_object(dict)


@main.command()
@click.option(
    "--staged", is_flag=True, help="Review staged changes (git diff --cached)."
)
@click.option(
    "--unstaged", is_flag=True, help="Review unstaged changes (git diff)."
)
@click.option(
    "--commit", "-c", default="", help="Review a specific commit or range."
)
@click.option(
    "--diff-file", "-f", type=click.Path(exists=True), help="Review a diff/patch file."
)
@click.option(
    "--diff-text", "-d", default="", help="Review raw diff text from stdin/argument."
)
@click.option(
    "--repo", "-r", default=".", type=click.Path(exists=True), help="Repository path."
)
@click.option(
    "--output", "-o", type=click.Choice(["json", "markdown", "rich"]),
    default="rich", help="Output format."
)
@click.option(
    "--save/--no-save", default=True, help="Save report to file."
)
@click.option(
    "--detail/--summary", default=False, help="Show full detail for each issue."
)
@click.option(
    "--limit", "-l", default=50, help="Max issues to display."
)
@click.pass_context
def review(
    ctx: click.Context,
    staged: bool,
    unstaged: bool,
    commit: str,
    diff_file: Optional[str],
    diff_text: str,
    repo: str,
    output: str,
    save: bool,
    detail: bool,
    limit: int,
) -> None:
    """Review code changes for bugs, security issues, and more.

    By default, reviews staged changes. Use --unstaged for working tree changes,
    --commit for a specific commit, or --diff-file for a patch file.
    """
    _check_api_key()

    # Collect diff
    diff = ""
    commit_desc = ""

    if diff_file:
        diff = Path(diff_file).read_text(encoding="utf-8")
        commit_desc = f"file: {diff_file}"
    elif diff_text:
        diff = diff_text
        commit_desc = "stdin"
    elif commit:
        diff = get_commit_diff(commit, repo)
        commit_desc = commit
    elif unstaged:
        diff = get_unstaged_diff(repo)
        commit_desc = "unstaged changes"
    else:
        # Default: staged changes
        diff = get_staged_diff(repo)
        commit_desc = "staged changes"

    if not diff.strip():
        console.print("[yellow]No changes to review.[/]")
        return

    # Initialize client & agent
    client = _create_client()
    config = get_config()

    agent = ReviewAgent(
        client=client,
        chunk_max_lines=config.get("review.chunk_max_lines", 500),
        max_concurrent=config.get("review.max_concurrent_requests", 4),
        min_severity=config.get("review.min_severity", "low"),
        enabled_categories=config.get("review.categories", None),
    )

    # Run review with progress
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task(
            f"[blue]Reviewing {commit_desc}...[/]", total=None
        )
        try:
            report = agent.review(
                diff_text=diff,
                repo_path=repo,
                commit_range=commit_desc,
            )
        except Exception as e:
            progress.stop()
            console.print(f"[red]Error:[/] {e}")
            sys.exit(1)
        progress.update(task, completed=True)

    # Output
    if output == "rich":
        _print_report_summary(report)
        _print_issues_table(report.issues, limit=limit)
        if detail:
            for issue in report.issues[:limit]:
                console.print()
                _print_issue_detail(issue)
    elif output == "json":
        console.print_json(report.model_dump_json(indent=2))
    elif output == "markdown":
        md = report.model_dump_json(indent=2)
        console.print(md)

    # Save to file
    if save:
        fmt = "json" if output != "rich" else "json"
        saved_path = _save_report(report, fmt=fmt)
        if saved_path:
            console.print(f"\n[dim]Report saved to: {saved_path}[/]")


@main.command()
@click.option(
    "--report-file", "-f", type=click.Path(exists=True),
    help="JSON report file from a previous review."
)
@click.option(
    "--repo", "-r", default=".", type=click.Path(exists=True), help="Repository path."
)
@click.option(
    "--dry-run/--apply", default=True,
    help="Dry run (show what would be fixed) or actually apply fixes."
)
@click.option(
    "--yes", "-y", is_flag=True, help="Skip confirmation prompt."
)
@click.pass_context
def fix(
    ctx: click.Context,
    report_file: Optional[str],
    repo: str,
    dry_run: bool,
    yes: bool,
) -> None:
    """Auto-fix simple issues (typos, style) from a review report."""
    _check_api_key()

    if not report_file:
        console.print("[red]Error:[/] --report-file is required. Run a review first.")
        sys.exit(1)

    # Load report
    report_data = json.loads(Path(report_file).read_text(encoding="utf-8"))
    issues = [Issue(**i) for i in report_data.get("issues", [])]

    eligible = [i for i in issues if i.is_eligible_for_auto_fix()]
    if not eligible:
        console.print("[yellow]No auto-fixable issues found in this report.[/]")
        return

    console.print(f"Found [green]{len(eligible)}[/] auto-fixable issues:")

    for issue in eligible:
        console.print(
            f"  {SEVERITY_ICONS.get(issue.severity.value, '?')} "
            f"{issue.id}: {issue.title} [dim]({issue.file}:{issue.line_start})[/]"
        )

    if not dry_run and not yes:
        if not click.confirm("\nApply these fixes?"):
            console.print("Aborted.")
            return

    # Initialize fixer
    client = _create_client()
    fixer = FixAgent(client)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("[blue]Generating fixes...[/]", total=None)
        try:
            results = fixer.auto_fix(eligible, repo_path=repo)
        except Exception as e:
            progress.stop()
            console.print(f"[red]Error:[/] {e}")
            sys.exit(1)
        progress.update(task, completed=True)

    # Show results
    success_count = sum(1 for r in results if r.success)
    fail_count = len(results) - success_count

    console.print(f"\n[green]✓ {success_count} fixes generated[/]", end="")
    if fail_count:
        console.print(f"  [red]✗ {fail_count} failed[/]")

    for result in results:
        if result.success:
            if result.diff:
                console.print(
                    Syntax(result.diff, "diff", theme="monokai")
                )
            if not dry_run:
                fixer.apply_fix(result, repo_path=repo)
        else:
            console.print(f"  [red]✗ {result.issue_id}:[/] {result.error}")


@main.command()
@click.option(
    "--validate", is_flag=True, help="Validate the configuration."
)
@click.pass_context
def config_cmd(ctx: click.Context, validate: bool) -> None:
    """Show or validate the current configuration."""
    config = get_config()

    if validate:
        errors = []
        model = config.get("api.model")
        if not model:
            errors.append("api.model is not set")

        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            errors.append("ANTHROPIC_API_KEY is not set (set in .env)")

        if errors:
            console.print("[red]Configuration errors:[/]")
            for e in errors:
                console.print(f"  ✗ {e}")
        else:
            console.print("[green]✓ Configuration is valid[/]")
            console.print(f"  Model: {model}")
            console.print(f"  API Key: {'[green]set[/]' if key else '[red]not set[/]'}")
            console.print(f"  Cache: {'[green]enabled[/]' if config.get('cache.enabled') else '[dim]disabled[/]'}")
    else:
        console.print("[bold]Current Configuration:[/]")
        console.print_json(json.dumps(config.data, indent=2))


@main.command()
@click.pass_context
def stats(ctx: click.Context) -> None:
    """Show prompt cache statistics and estimated savings."""
    config = get_config()

    table = Table(title="Prompt Cache Configuration", show_header=False)
    table.add_column("Setting", style="bold")
    table.add_column("Value")
    table.add_row("Cache Enabled", str(config.get("cache.enabled", True)))
    table.add_row("TTL", f"{config.get('cache.ttl_seconds', 300)}s")
    table.add_row("Cache System Prompt", str(config.get("cache.cache_system_prompt", True)))
    table.add_row("Cache Few-Shot Examples", str(config.get("cache.cache_few_shot_examples", True)))
    console.print(table)

    console.print()
    console.print(
        "[dim]Cache stats are collected during review sessions. "
        "Run 'codeguard review' to populate them.[/]"
    )
    console.print()
    console.print("[bold]Estimated Cost Savings with Prompt Caching:[/]")
    console.print("  System prompt + few-shot examples: ~2,000 tokens")
    console.print("  Cache read cost: 90% cheaper than base input")
    console.print("  Expected savings: ~$0.005 per request at scale")


@main.command()
@click.argument("diff_file", type=click.Path(exists=True), required=False)
@click.pass_context
def demo(ctx: click.Context, diff_file: Optional[str]) -> None:
    """Run a demo review using a sample diff (no API key required)."""
    console.print("[bold blue]CodeGuard Demo Mode[/]\n")

    # Use sample diff or provided file
    if diff_file:
        diff_text = Path(diff_file).read_text(encoding="utf-8")
    else:
        # Built-in sample diff
        diff_text = """diff --git a/src/auth.py b/src/auth.py
index 1234567..abcdefg 100644
--- a/src/auth.py
+++ b/src/auth.py
@@ -10,6 +10,8 @@ def login(username, password):
     user = db.query("SELECT * FROM users WHERE name = '" + username + "'")
     if user and user.password == password:
         return generate_token(user)
+    else:
+        log_attempt(username, "failed")
     return None

@@ -25,7 +27,7 @@ def generate_token(user):
     payload = {"id": user.id, "role": user.role}
     return jwt.encode(payload, SECRET_KEY, algorithm="HS256")

-def log_attempt(user):
+def log_attempt(username, status):
-    print(f"Login: {user}")
+    print(f"Login: {username} status={status}")
diff --git a/src/utils.py b/src/utils.py
index abcdef0..1234567 100644
--- a/src/utils.py
+++ b/src/utils.py
@@ -1,3 +1,5 @@
+def caluclate_discount(price, rate):
+    retrun price * (1 - rate)
+
 def format_currency(amount):
     return f"${amount:.2f}"
"""

    console.print("[dim]Sample diff being reviewed:[/]")
    console.print(Syntax(diff_text, "diff", theme="monokai"))
    console.print()

    # Parse and show what would be sent
    chunks = parse_diff_text(diff_text)
    console.print(f"[green]Parsed {len(chunks)} diff chunks:[/]")
    for chunk in chunks:
        console.print(f"  • {chunk.file} ({chunk.line_count} lines, lang={chunk.language})")

    # Show mock issues
    console.print()
    mock_issues = [
        Issue(
            id="ISS-001",
            file="src/auth.py",
            line_start=10,
            line_end=10,
            severity=Severity.HIGH,
            category=Category.SECURITY,
            title="SQL injection vulnerability in login query",
            description=(
                "The username is concatenated directly into the SQL query string. "
                "This allows an attacker to inject arbitrary SQL. For example, "
                "username = \"admin' OR '1'='1\" would bypass authentication."
            ),
            suggestion=(
                "Use parameterized queries: "
                "db.query('SELECT * FROM users WHERE name = ?', (username,))"
            ),
            code_snippet='db.query("SELECT * FROM users WHERE name = \'" + username + "\'")',
            confidence=0.95,
            is_auto_fixable=False,
        ),
        Issue(
            id="ISS-002",
            file="src/utils.py",
            line_start=1,
            line_end=2,
            severity=Severity.LOW,
            category=Category.TYPO,
            title="Typos in function name and return keyword",
            description="'caluclate' should be 'calculate' and 'retrun' should be 'return'.",
            suggestion="Rename to 'calculate_discount' and fix 'retrun' -> 'return'.",
            code_snippet="def caluclate_discount(price, rate):\n    retrun price * (1 - rate)",
            confidence=0.98,
            is_auto_fixable=True,
        ),
    ]

    _print_issues_table(mock_issues)
    console.print()
    _print_issue_detail(mock_issues[1])

    console.print()
    console.print("[bold green]Demo complete![/]")
    console.print(
        "[dim]This shows what CodeGuard finds. Run with a real API key to review "
        "your actual code. See README.md for setup instructions.[/]"
    )


if __name__ == "__main__":
    main()
