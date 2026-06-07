"""Tests for cc_log_viewer."""

import json
import os
import tempfile
from pathlib import Path

import pytest

import cc_log_viewer


@pytest.fixture
def tmp_projects(tmp_path, monkeypatch):
    """Create a temporary projects directory with sample JSONL data."""
    projects_dir = tmp_path / "projects"
    projects_dir.mkdir()
    monkeypatch.setattr(cc_log_viewer, "PROJECTS_DIR", projects_dir)
    return projects_dir


def write_jsonl(filepath, entries):
    with open(filepath, "w") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")


def make_session(project_dir, name, entries):
    filepath = project_dir / f"{name}.jsonl"
    write_jsonl(filepath, entries)
    return filepath


SAMPLE_USER_MSG = {
    "type": "user",
    "message": {"role": "user", "content": "Hello Claude"},
    "timestamp": "2026-01-15T10:30:00Z",
    "isMeta": False,
    "cwd": "/home/user/myproject",
    "sessionId": "abc-123",
}

SAMPLE_ASSISTANT_MSG = {
    "type": "assistant",
    "message": {"role": "assistant", "content": "Hello! How can I help?"},
    "timestamp": "2026-01-15T10:30:05Z",
}

SAMPLE_META_MSG = {
    "type": "user",
    "message": {"role": "user", "content": "meta caveat"},
    "timestamp": "2026-01-15T10:30:00Z",
    "isMeta": True,
}

SAMPLE_SYSTEM_MSG = {
    "type": "system",
    "message": {"role": "system", "content": "system prompt"},
}

SAMPLE_PERMISSION_MSG = {
    "type": "permission-mode",
    "permissionMode": "default",
    "sessionId": "abc-123",
}

SAMPLE_TOOL_USE_MSG = {
    "type": "assistant",
    "message": {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "Let me check."},
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}},
        ],
    },
    "timestamp": "2026-01-15T10:31:00Z",
}

SAMPLE_TOOL_RESULT_MSG = {
    "type": "user",
    "message": {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "tool_1", "content": "file.txt"},
        ],
    },
    "timestamp": "2026-01-15T10:31:01Z",
}

SAMPLE_LIST_CONTENT_MSG = {
    "type": "user",
    "message": {
        "role": "user",
        "content": [
            {"type": "text", "text": "part one"},
            {"type": "text", "text": "part two"},
        ],
    },
    "timestamp": "2026-01-15T10:32:00Z",
    "isMeta": False,
}


# --- format_timestamp ---


class TestFormatTimestamp:
    def test_iso_z(self):
        assert cc_log_viewer.format_timestamp("2026-01-15T10:30:00Z") == "2026-01-15 10:30"

    def test_iso_offset(self):
        assert cc_log_viewer.format_timestamp("2026-01-15T10:30:00+00:00") == "2026-01-15 10:30"

    def test_custom_format(self):
        result = cc_log_viewer.format_timestamp("2026-01-15T10:30:05Z", "%H:%M:%S")
        assert result == "10:30:05"

    def test_invalid_timestamp(self):
        result = cc_log_viewer.format_timestamp("not-a-timestamp-at-all")
        assert result == "not-a-timestamp-"

    def test_short_invalid(self):
        result = cc_log_viewer.format_timestamp("short")
        assert result == "short"


# --- extract_text_from_content ---


class TestExtractTextFromContent:
    def test_string_content(self):
        assert cc_log_viewer.extract_text_from_content("hello") == "hello"

    def test_list_with_text_blocks(self):
        content = [
            {"type": "text", "text": "first"},
            {"type": "text", "text": "second"},
        ]
        assert cc_log_viewer.extract_text_from_content(content) == "first\nsecond"

    def test_list_with_mixed_blocks(self):
        content = [
            {"type": "text", "text": "hello"},
            {"type": "tool_use", "name": "Bash"},
        ]
        assert cc_log_viewer.extract_text_from_content(content) == "hello"

    def test_list_with_only_tool_blocks(self):
        content = [{"type": "tool_use", "name": "Bash"}]
        assert cc_log_viewer.extract_text_from_content(content) == ""

    def test_empty_list(self):
        assert cc_log_viewer.extract_text_from_content([]) == ""

    def test_non_string_non_list(self):
        assert cc_log_viewer.extract_text_from_content(42) == ""

    def test_none(self):
        assert cc_log_viewer.extract_text_from_content(None) == ""


# --- extract_tool_uses ---


class TestExtractToolUses:
    def test_no_tools(self):
        assert cc_log_viewer.extract_tool_uses("just text") == []

    def test_tool_uses_in_list(self):
        content = [
            {"type": "text", "text": "hi"},
            {"type": "tool_use", "name": "Bash"},
            {"type": "tool_use", "name": "Read"},
        ]
        assert cc_log_viewer.extract_tool_uses(content) == ["Bash", "Read"]

    def test_missing_name(self):
        content = [{"type": "tool_use"}]
        assert cc_log_viewer.extract_tool_uses(content) == ["Unknown"]


# --- get_session_info ---


class TestGetSessionInfo:
    def test_basic_session(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        write_jsonl(fp, [SAMPLE_PERMISSION_MSG, SAMPLE_USER_MSG, SAMPLE_ASSISTANT_MSG])
        info = cc_log_viewer.get_session_info(fp)
        assert info is not None
        assert info["message_count"] == 2
        assert info["first_message"] == "Hello Claude"
        assert info["timestamp"] == "2026-01-15T10:30:00Z"

    def test_skips_meta_messages(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        write_jsonl(fp, [SAMPLE_META_MSG, SAMPLE_USER_MSG])
        info = cc_log_viewer.get_session_info(fp)
        assert info["message_count"] == 1

    def test_skips_system_messages(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        write_jsonl(fp, [SAMPLE_SYSTEM_MSG, SAMPLE_USER_MSG])
        info = cc_log_viewer.get_session_info(fp)
        assert info["message_count"] == 1

    def test_empty_file_returns_none(self, tmp_path):
        fp = tmp_path / "empty.jsonl"
        fp.write_text("")
        assert cc_log_viewer.get_session_info(fp) is None

    def test_no_messages_returns_none(self, tmp_path):
        fp = tmp_path / "meta_only.jsonl"
        write_jsonl(fp, [SAMPLE_PERMISSION_MSG, SAMPLE_SYSTEM_MSG])
        assert cc_log_viewer.get_session_info(fp) is None

    def test_list_content_extraction(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        write_jsonl(fp, [SAMPLE_LIST_CONTENT_MSG])
        info = cc_log_viewer.get_session_info(fp)
        assert info["first_message"] == "part one part two"

    def test_xml_tag_stripping(self, tmp_path):
        msg = {
            "type": "user",
            "message": {
                "role": "user",
                "content": "<command-name>/review</command-name>\n<command-args>PR #42</command-args>",
            },
            "timestamp": "2026-01-15T10:30:00Z",
            "isMeta": False,
        }
        fp = tmp_path / "session.jsonl"
        write_jsonl(fp, [msg])
        info = cc_log_viewer.get_session_info(fp)
        assert info["first_message"] == "/review PR #42"

    def test_malformed_json_skipped(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        with open(fp, "w") as f:
            f.write("not valid json\n")
            f.write(json.dumps(SAMPLE_USER_MSG) + "\n")
        info = cc_log_viewer.get_session_info(fp)
        assert info is not None
        assert info["message_count"] == 1


# --- get_file_latest_timestamp ---


class TestGetFileLatestTimestamp:
    def test_gets_last_timestamp(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        entries = [
            {"type": "user", "timestamp": "2026-01-15T10:00:00Z"},
            {"type": "assistant", "timestamp": "2026-01-15T10:05:00Z"},
            {"type": "user", "timestamp": "2026-01-15T10:10:00Z"},
        ]
        write_jsonl(fp, entries)
        assert cc_log_viewer.get_file_latest_timestamp(fp) == "2026-01-15T10:10:00Z"

    def test_empty_file(self, tmp_path):
        fp = tmp_path / "empty.jsonl"
        fp.write_text("")
        assert cc_log_viewer.get_file_latest_timestamp(fp) == ""

    def test_no_timestamps(self, tmp_path):
        fp = tmp_path / "session.jsonl"
        write_jsonl(fp, [{"type": "permission-mode"}])
        assert cc_log_viewer.get_file_latest_timestamp(fp) == ""


# --- get_project_display_path ---


class TestGetProjectDisplayPath:
    def test_reads_cwd_from_session(self, tmp_path):
        project_dir = tmp_path / "-home-user-myproject"
        project_dir.mkdir()
        make_session(project_dir, "abc", [SAMPLE_USER_MSG])
        assert cc_log_viewer.get_project_display_path(project_dir) == "/home/user/myproject"

    def test_fallback_to_name_decode(self, tmp_path):
        project_dir = tmp_path / "-home-user-project"
        project_dir.mkdir()
        # No JSONL files, so fallback
        assert cc_log_viewer.get_project_display_path(project_dir) == "/home/user/project"

    def test_no_leading_dash(self, tmp_path):
        project_dir = tmp_path / "some-project"
        project_dir.mkdir()
        assert cc_log_viewer.get_project_display_path(project_dir) == "some-project"


# --- list_projects ---


class TestListProjects:
    def test_lists_projects(self, tmp_projects, capsys):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG, SAMPLE_ASSISTANT_MSG])
        cc_log_viewer.list_projects()
        out = capsys.readouterr().out
        assert "/home/user/myproject" in out

    def test_no_projects_dir(self, monkeypatch, capsys):
        monkeypatch.setattr(cc_log_viewer, "PROJECTS_DIR", Path("/nonexistent/path"))
        with pytest.raises(SystemExit):
            cc_log_viewer.list_projects()

    def test_empty_projects_dir(self, tmp_projects, capsys):
        cc_log_viewer.list_projects()
        out = capsys.readouterr().out
        assert "No projects with sessions found" in out


# --- find_project ---


class TestFindProject:
    def test_find_by_number(self, tmp_projects):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG])
        result = cc_log_viewer.find_project("1")
        assert result == proj

    def test_find_by_name(self, tmp_projects):
        proj = tmp_projects / "my-cool-project"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG])
        result = cc_log_viewer.find_project("cool")
        assert result == proj

    def test_no_match(self, tmp_projects):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG])
        with pytest.raises(SystemExit):
            cc_log_viewer.find_project("nonexistent")

    def test_number_out_of_range(self, tmp_projects):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG])
        with pytest.raises(SystemExit):
            cc_log_viewer.find_project("99")

    def test_multiple_matches(self, tmp_projects):
        for name in ["project-alpha", "project-beta"]:
            p = tmp_projects / name
            p.mkdir()
            make_session(p, "s1", [SAMPLE_USER_MSG])
        with pytest.raises(SystemExit):
            cc_log_viewer.find_project("project")


# --- list_sessions ---


class TestListSessions:
    def test_lists_sessions(self, tmp_projects, capsys):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG, SAMPLE_ASSISTANT_MSG])
        make_session(
            proj,
            "s2",
            [
                {**SAMPLE_USER_MSG, "timestamp": "2026-02-01T12:00:00Z",
                 "message": {"role": "user", "content": "Second session"}},
                SAMPLE_ASSISTANT_MSG,
            ],
        )
        cc_log_viewer.list_sessions(proj)
        out = capsys.readouterr().out
        assert "2 msgs" in out
        assert "Hello Claude" in out or "Second session" in out

    def test_no_sessions(self, tmp_projects):
        proj = tmp_projects / "empty-proj"
        proj.mkdir()
        with pytest.raises(SystemExit):
            cc_log_viewer.list_sessions(proj)


# --- render_session ---


class TestRenderSession:
    def test_render_basic(self, tmp_projects, monkeypatch, capsys):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [
            SAMPLE_PERMISSION_MSG,
            SAMPLE_USER_MSG,
            SAMPLE_ASSISTANT_MSG,
            SAMPLE_TOOL_USE_MSG,
        ])
        # Bypass less pager — make FileNotFoundError trigger fallback to print
        monkeypatch.setattr(
            "subprocess.Popen",
            lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError),
        )
        cc_log_viewer.render_session(proj, 1)
        out = capsys.readouterr().out
        assert "You" in out
        assert "Claude" in out
        assert "Hello Claude" in out
        assert "Used: Bash" in out

    def test_skips_tool_result_messages(self, tmp_projects, monkeypatch, capsys):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [
            SAMPLE_USER_MSG,
            SAMPLE_TOOL_RESULT_MSG,
            SAMPLE_ASSISTANT_MSG,
        ])
        monkeypatch.setattr(
            "subprocess.Popen",
            lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError),
        )
        cc_log_viewer.render_session(proj, 1)
        out = capsys.readouterr().out
        assert "file.txt" not in out

    def test_skips_meta_messages(self, tmp_projects, monkeypatch, capsys):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_META_MSG, SAMPLE_USER_MSG, SAMPLE_ASSISTANT_MSG])
        monkeypatch.setattr(
            "subprocess.Popen",
            lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError),
        )
        cc_log_viewer.render_session(proj, 1)
        out = capsys.readouterr().out
        assert "meta caveat" not in out

    def test_session_out_of_range(self, tmp_projects):
        proj = tmp_projects / "project-a"
        proj.mkdir()
        make_session(proj, "s1", [SAMPLE_USER_MSG])
        with pytest.raises(SystemExit):
            cc_log_viewer.render_session(proj, 5)
