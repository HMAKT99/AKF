"""`akf receipts --share` and `--all`: aggregate audit, dedupe, shareable card."""

import json
from pathlib import Path

from click.testing import CliRunner

from akf import receipts as rc
from akf import receipts_card as card
from akf.cli import main


def _session(path: Path, runs, start="2026-12-01T10:00:00Z"):
    """Write a Claude Code-style session log with (id, command, output) runs."""
    lines = []
    for i, (tid, cmd, out) in enumerate(runs):
        ts = start.replace("10:00:00", f"10:{i:02d}:00")
        lines.append({"type": "assistant", "timestamp": ts, "message": {"content": [
            {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd}}]}})
        lines.append({"type": "user", "timestamp": ts, "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": out}]}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def _projects(tmp_path):
    base = tmp_path / "projects"
    _session(base / "-a" / "s1.jsonl", [
        ("t1", "pytest -q | tail -3", "3 failed, 9 passed"),
        ("t2", "pytest -q", "12 passed"),
    ])
    _session(base / "-b" / "s2.jsonl", [("t3", "npm test 2>&1 | tail", "Tests: 2 passed")])
    # a forked session that carries a copy of t1
    _session(base / "-b" / "fork.jsonl", [("t1", "pytest -q | tail -3", "3 failed, 9 passed")])
    (base / "-empty").mkdir()
    return base


def test_audit_all_merges_and_dedupes_forks(tmp_path):
    report, projects = rc.audit_all(_projects(tmp_path))
    assert projects == 2
    assert report.runs == 3            # t1 counted once despite the fork copy
    assert report.masked == 2
    assert len(report.printed_failures_exit_0) == 1
    assert report.sessions == 3


def test_share_text_and_card_have_counts_only(tmp_path):
    report, projects = rc.audit_all(_projects(tmp_path))
    st = card.card_stats(report, projects)
    assert st["masked_pct"] == 66      # floor, same as the table
    text = card.share_text(st)
    assert "across 2 projects" in text and "3 test/build runs" in text
    assert "1 printed failures but exited 0" in text
    page = card.render_html(st)
    assert "pytest" not in page and "-a" not in json.dumps(st)
    assert "x.com/intent/tweet" in page and "pipx run akf receipts --share" in page


def test_cli_share_writes_card(tmp_path, monkeypatch):
    base = _projects(tmp_path)
    monkeypatch.setattr(rc, "claude_projects_dir", lambda: base)
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    res = CliRunner().invoke(main, ["receipts", "--share", "--no-open"])
    assert res.exit_code == 0, res.output
    assert "3 test/build runs" in res.output
    assert (tmp_path / "akf-receipts-card.html").exists()


def test_cli_share_with_no_logs_exits_2(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "claude_projects_dir", lambda: tmp_path / "none")
    res = CliRunner().invoke(main, ["receipts", "--share", "--no-open"])
    assert res.exit_code == 2
    assert "No test/build runs" in res.output


def test_cli_all_reports_scope(tmp_path, monkeypatch):
    base = _projects(tmp_path)
    monkeypatch.setattr(rc, "claude_projects_dir", lambda: base)
    res = CliRunner().invoke(main, ["receipts", "--all"])
    assert res.exit_code == 0, res.output
    assert "all projects (2)" in res.output
