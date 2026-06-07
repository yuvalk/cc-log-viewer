# cc-log-viewer

A CLI tool to browse Claude Code conversation history stored in `~/.claude/projects/`.

Parses the JSONL session files and displays them with rich formatting and scrollable output via `less`.

## Install

```bash
pip install rich
```

## Usage

```bash
# List all projects (sorted by most recent activity)
./cc_log_viewer.py

# List sessions in a project (by number or name)
./cc_log_viewer.py 3
./cc_log_viewer.py migration

# View a session conversation (scrollable, formatted)
./cc_log_viewer.py 3 1
```

## What it shows

- **User messages** in green with timestamps
- **Claude responses** in blue with markdown rendering and syntax-highlighted code blocks
- **Tool usage** as dim `[Used: ToolName]` lines
- System messages, metadata, and tool results are filtered out

## Requirements

- Python 3.10+
- [rich](https://github.com/Textualize/rich)
