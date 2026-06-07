#!/usr/bin/env python3
"""cc-log-viewer: View Claude Code ~/.claude/projects JSONL history files."""

import argparse
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.rule import Rule

PROJECTS_DIR = Path.home() / ".claude" / "projects"

_XML_TAG_RE = re.compile(r"<[^>]+>")


def format_timestamp(ts: str, fmt: str = "%Y-%m-%d %H:%M") -> str:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.strftime(fmt)
    except (ValueError, AttributeError):
        return ts[:16] if len(ts) >= 16 else ts

SKIP_TYPES = {
    "system",
    "permission-mode",
    "file-history-snapshot",
    "ai-title",
    "attachment",
    "mode",
    "last-prompt",
}


def get_project_display_path(project_dir: Path) -> str:
    """Get the real project path by reading cwd from a session file.

    Falls back to a naive decode of the directory name if no cwd is found.
    """
    for f in project_dir.glob("*.jsonl"):
        try:
            with open(f, "r") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    cwd = entry.get("cwd")
                    if cwd:
                        return cwd
        except (OSError, IOError):
            continue

    # Fallback: naive decode (won't be perfect for paths with hyphens)
    name = project_dir.name
    if name.startswith("-"):
        return "/" + name[1:].replace("-", "/")
    return name


def get_session_info(filepath: Path) -> dict | None:
    """Extract summary info from a session JSONL file."""
    first_timestamp = None
    first_user_message = None
    message_count = 0

    try:
        with open(filepath, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                entry_type = entry.get("type")
                if entry_type not in ("user", "assistant"):
                    continue

                if entry.get("isMeta"):
                    continue

                message_count += 1

                ts = entry.get("timestamp")
                if ts and first_timestamp is None:
                    first_timestamp = ts

                if entry_type == "user" and first_user_message is None:
                    content = entry.get("message", {}).get("content", "")
                    if isinstance(content, list):
                        texts = [
                            b.get("text", "")
                            for b in content
                            if isinstance(b, dict) and b.get("type") == "text"
                        ]
                        content = " ".join(texts)
                    if isinstance(content, str):
                        # Strip XML-like tags from slash command messages
                        clean = _XML_TAG_RE.sub("", content).strip()
                        # Collapse whitespace
                        clean = " ".join(clean.split())
                        first_user_message = clean
    except (OSError, IOError) as e:
        print(f"Warning: Could not read {filepath}: {e}", file=sys.stderr)
        return None

    if message_count == 0:
        return None

    return {
        "path": filepath,
        "timestamp": first_timestamp,
        "first_message": first_user_message or "(no message)",
        "message_count": message_count,
    }


def get_file_latest_timestamp(filepath: Path) -> str:
    """Get the latest timestamp from a JSONL file by reading its last lines."""
    latest = ""
    try:
        with open(filepath, "rb") as fh:
            # Seek to end, read last chunk to find the last valid line
            fh.seek(0, 2)
            size = fh.tell()
            chunk_size = min(size, 4096)
            fh.seek(size - chunk_size)
            chunk = fh.read(chunk_size).decode("utf-8", errors="replace")
            # Process lines in reverse to find the last timestamp
            for line in reversed(chunk.strip().splitlines()):
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = entry.get("timestamp")
                if ts:
                    return ts
    except (OSError, IOError):
        pass
    return latest


def get_project_latest_timestamp(project_dir: Path) -> str:
    """Get the most recent session timestamp for a project (for sorting)."""
    latest = ""
    for f in project_dir.glob("*.jsonl"):
        ts = get_file_latest_timestamp(f)
        if ts > latest:
            latest = ts
    return latest


def list_projects():
    """List all projects with session counts, sorted by most recent."""
    if not PROJECTS_DIR.exists():
        print(f"No projects directory found at {PROJECTS_DIR}")
        sys.exit(1)

    projects = []
    for d in PROJECTS_DIR.iterdir():
        if not d.is_dir():
            continue
        session_files = list(d.glob("*.jsonl"))
        if not session_files:
            continue
        latest = get_project_latest_timestamp(d)
        projects.append(
            {
                "dirname": d.name,
                "path": get_project_display_path(d),
                "session_count": len(session_files),
                "latest": latest,
            }
        )

    projects.sort(key=lambda p: p["latest"], reverse=True)

    if not projects:
        print(f"No projects with sessions found in {PROJECTS_DIR}")
        return

    console = Console()
    console.print()
    console.print("[bold]Claude Code Projects[/bold]")
    console.print()

    for i, proj in enumerate(projects, 1):
        ts_display = format_timestamp(proj["latest"]) if proj["latest"] else ""

        console.print(
            f"  [bold cyan]{i:>3}[/bold cyan]  "
            f"[green]{proj['path']}[/green]  "
            f"[dim]({proj['session_count']} session{'s' if proj['session_count'] != 1 else ''})"
            f"  {ts_display}[/dim]"
        )

    console.print()


def find_project(query: str) -> Path:
    """Find a project by number or partial name match."""
    if not PROJECTS_DIR.exists():
        print(f"No projects directory found at {PROJECTS_DIR}")
        sys.exit(1)

    projects = []
    for d in sorted(PROJECTS_DIR.iterdir()):
        if not d.is_dir():
            continue
        session_files = list(d.glob("*.jsonl"))
        if not session_files:
            continue
        latest = get_project_latest_timestamp(d)
        projects.append({"dir": d, "latest": latest})

    projects.sort(key=lambda p: p["latest"], reverse=True)

    # Try as a number first
    try:
        idx = int(query)
        if 1 <= idx <= len(projects):
            return projects[idx - 1]["dir"]
        print(f"Project number {idx} out of range (1-{len(projects)})")
        sys.exit(1)
    except ValueError:
        pass

    # Try partial name match (case-insensitive)
    query_lower = query.lower()
    matches = [
        p
        for p in projects
        if query_lower in p["dir"].name.lower()
        or query_lower in get_project_display_path(p["dir"]).lower()
    ]

    if len(matches) == 1:
        return matches[0]["dir"]
    elif len(matches) == 0:
        print(f"No project matching '{query}'")
        sys.exit(1)
    else:
        console = Console()
        console.print(f"[yellow]Multiple projects match '{query}':[/yellow]")
        for m in matches:
            console.print(f"  {get_project_display_path(m['dir'])}")
        sys.exit(1)


def list_sessions(project_dir: Path):
    """List all sessions in a project."""
    session_files = sorted(project_dir.glob("*.jsonl"))
    if not session_files:
        print(f"No sessions found in {get_project_display_path(project_dir)}")
        sys.exit(1)

    sessions = []
    for f in session_files:
        info = get_session_info(f)
        if info:
            sessions.append(info)

    # Sort by timestamp, most recent first
    sessions.sort(key=lambda s: s["timestamp"] or "", reverse=True)

    if not sessions:
        print(f"No displayable sessions found in {get_project_display_path(project_dir)}")
        sys.exit(1)

    console = Console()
    console.print()
    console.print(f"[bold]Sessions for {get_project_display_path(project_dir)}[/bold]")
    console.print()

    for i, sess in enumerate(sessions, 1):
        ts_display = format_timestamp(sess["timestamp"]) if sess["timestamp"] else ""

        preview = sess["first_message"]
        if len(preview) > 80:
            preview = preview[:77] + "..."

        console.print(
            f"  [bold cyan]{i:>3}[/bold cyan]  "
            f"[dim]{ts_display}[/dim]  "
            f"[yellow]({sess['message_count']} msgs)[/yellow]  "
            f"{preview}"
        )

    console.print()


def extract_text_from_content(content) -> str:
    """Extract displayable text from message content."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(parts)
    return ""


def extract_tool_uses(content) -> list[str]:
    """Extract tool use summaries from message content."""
    tools = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                name = block.get("name", "Unknown")
                tools.append(name)
    return tools


def render_session(project_dir: Path, session_idx: int):
    """Render a full session conversation and pipe through less."""
    session_files = sorted(project_dir.glob("*.jsonl"))
    if not session_files:
        print(f"No sessions found in {get_project_display_path(project_dir)}")
        sys.exit(1)

    sessions = []
    for f in session_files:
        info = get_session_info(f)
        if info:
            sessions.append(info)

    sessions.sort(key=lambda s: s["timestamp"] or "", reverse=True)

    if not sessions:
        print(f"No displayable sessions in {get_project_display_path(project_dir)}")
        sys.exit(1)

    if session_idx < 1 or session_idx > len(sessions):
        print(f"Session number {session_idx} out of range (1-{len(sessions)})")
        sys.exit(1)

    session = sessions[session_idx - 1]
    filepath = session["path"]

    # Read and render all messages
    entries = []
    with open(filepath, "r") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                print(
                    f"Warning: Skipping malformed JSON at line {line_num}",
                    file=sys.stderr,
                )
                continue
            entries.append(entry)

    # Use a file-backed console for piping to less
    output = io.StringIO()
    try:
        term_width = os.get_terminal_size().columns
    except OSError:
        term_width = 120
    console = Console(file=output, force_terminal=True, width=min(120, term_width))

    # Header
    console.print()
    ts_display = format_timestamp(session["timestamp"], "%Y-%m-%d %H:%M:%S") if session["timestamp"] else ""
    console.print(
        f"[bold]Session from {ts_display}[/bold]  "
        f"[dim]({session['message_count']} messages)[/dim]"
    )
    console.print(f"[dim]{get_project_display_path(project_dir)}[/dim]")
    console.print(Rule())

    for entry in entries:
        entry_type = entry.get("type")

        if entry_type in SKIP_TYPES:
            continue

        if entry.get("isMeta"):
            continue

        if entry_type not in ("user", "assistant"):
            continue

        message = entry.get("message", {})
        content = message.get("content", "")
        timestamp = entry.get("timestamp", "")

        ts_short = format_timestamp(timestamp, "%H:%M:%S") if timestamp else ""

        if entry_type == "user":
            # Check if this is a tool_result message (skip it)
            if isinstance(content, list):
                has_only_tool_results = all(
                    isinstance(b, dict) and b.get("type") == "tool_result"
                    for b in content
                    if isinstance(b, dict)
                )
                if has_only_tool_results:
                    continue

            text = extract_text_from_content(content)
            if not text.strip():
                continue

            console.print()
            console.print(f"[bold green]You[/bold green]  [dim]{ts_short}[/dim]")
            console.print()
            try:
                console.print(Markdown(text))
            except Exception:
                console.print(text)
            console.print(Rule(style="dim"))

        elif entry_type == "assistant":
            text = extract_text_from_content(content)
            tools = extract_tool_uses(content)

            has_output = bool(text.strip()) or bool(tools)
            if not has_output:
                continue

            console.print()
            console.print(f"[bold blue]Claude[/bold blue]  [dim]{ts_short}[/dim]")
            console.print()

            if text.strip():
                try:
                    console.print(Markdown(text))
                except Exception:
                    console.print(text)

            for tool_name in tools:
                console.print(f"  [dim italic][Used: {tool_name}][/dim italic]")

            console.print(Rule(style="dim"))

    rendered = output.getvalue()

    # Pipe through less -R for scrolling
    try:
        proc = subprocess.Popen(
            ["less", "-R"],
            stdin=subprocess.PIPE,
        )
        try:
            proc.communicate(input=rendered.encode("utf-8", errors="replace"))
        except KeyboardInterrupt:
            proc.terminate()
            proc.wait()
    except FileNotFoundError:
        print(rendered)
    except BrokenPipeError:
        pass


def main():
    parser = argparse.ArgumentParser(
        description="View Claude Code conversation history",
        epilog=(
            "Examples:\n"
            "  cc_log_viewer.py                  List all projects\n"
            "  cc_log_viewer.py 3                List sessions in project #3\n"
            "  cc_log_viewer.py migration         List sessions matching 'migration'\n"
            "  cc_log_viewer.py 3 1              View session #1 of project #3\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "project",
        nargs="?",
        help="Project number (from list) or partial name match",
    )
    parser.add_argument(
        "session",
        nargs="?",
        type=int,
        help="Session number to view",
    )
    args = parser.parse_args()

    if args.project is None:
        list_projects()
    elif args.session is None:
        project_dir = find_project(args.project)
        list_sessions(project_dir)
    else:
        project_dir = find_project(args.project)
        render_session(project_dir, args.session)


if __name__ == "__main__":
    main()
