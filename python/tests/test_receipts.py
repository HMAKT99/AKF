"""Tests for akf receipts: transcript audit, receipt hook, ledger readers, install.

All transcripts here are synthetic: they mirror the Claude Code JSONL shape
(assistant tool_use / text blocks, user tool_result blocks) without real data.
"""

import json
import subprocess
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from akf import receipts as rc
from akf.cli import main
from akf.models import AKF


# ---------------------------------------------------------------- helpers

def _git_repo(path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "t"], check=True)
    (path / "app.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "init"], check=True)
    return path


class _Log:
    """Builds a synthetic Claude Code session log."""

    def __init__(self):
        self.lines = []
        self.n = 0

    def _ts(self):
        self.n += 1
        return f"2026-12-01T10:{self.n:02d}:00Z"

    def bash(self, cmd, output, is_error=False):
        tid = f"t{self.n}"
        self.lines.append({"type": "assistant", "timestamp": self._ts(), "message": {"content": [
            {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd}}]}})
        self.lines.append({"type": "user", "timestamp": self._ts(), "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "is_error": is_error, "content": output}]}})
        return self

    def edit(self, path):
        self.lines.append({"type": "assistant", "timestamp": self._ts(), "message": {"content": [
            {"type": "tool_use", "id": f"e{self.n}", "name": "Edit", "input": {"file_path": path}}]}})
        return self

    def say(self, text):
        self.lines.append({"type": "assistant", "timestamp": self._ts(), "message": {"content": [
            {"type": "text", "text": text}]}})
        return self

    def write(self, directory: Path, name="s1.jsonl") -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        p = directory / name
        p.write_text("\n".join(json.dumps(x) for x in self.lines) + "\n")
        return p


# ---------------------------------------------------------------- run detection

class TestDetectRun:
    @pytest.mark.parametrize("cmd,kind", [
        ("pytest -q", "test"),
        ("python -m pytest tests/", "test"),
        ("cd web && npm test", "test"),
        ("pnpm --filter api run test", "test"),
        ("npx tsc --noEmit", "typecheck"),
        ("uv run mypy src", "typecheck"),
        ("ruff check .", "lint"),
        ("npm run build", "build"),
        ("go test ./...", "test"),
        ("gh pr checks 12", "ci"),
        ("npm run e2e", "test"),
        ("npm run e2e:staging", "test"),
        ("pnpm --filter web run smoke", "test"),
        ("yarn e2e --headed", "test"),
        ("npx cypress run --browser chrome", "test"),
        ("newman run api.json -e staging.json", "test"),
        ("make smoke", "test"),
    ])
    def test_recognises_runners(self, cmd, kind):
        shape = rc.detect_run(cmd)
        assert shape is not None and kind in shape.kinds

    @pytest.mark.parametrize("cmd", [
        "ls -la", "git status", "cat pytest.ini", "echo 'run pytest later'",
        "sed -i 's/pytest -q/pytest -x/' Makefile", 'python -c "print(\'npm test\')"',
        "npm install e2e", "npx cypress open", "npm run e2e:ui", "npm run e2e:install",
        "npm run e2e-setup", "npm run smoke-report", "./smoke.sh", "make smoke-clean",
    ])
    def test_ignores_non_runs(self, cmd):
        assert rc.detect_run(cmd) is None

    @pytest.mark.parametrize("cmd", [
        "pytest -q | tail -5", "npm test 2>&1 | grep -E 'FAIL|Tests'", "pytest || true",
        "pytest; echo done",
    ])
    def test_masked(self, cmd):
        assert rc.detect_run(cmd).masked

    @pytest.mark.parametrize("cmd", [
        "pytest -q", "set -o pipefail; pytest -q | tail -5", "pytest -q; echo exit=$?",
    ])
    def test_not_masked(self, cmd):
        assert not rc.detect_run(cmd).masked

    def test_narrowed(self):
        assert rc.detect_run("pytest -k auth").narrowed
        assert not rc.detect_run("pytest").narrowed


class TestJudgeOutput:
    def test_masked_failure(self):
        result, line = rc.judge_output(0, True, "....F\n1 failed, 4 passed in 0.2s")
        assert result == "fail_masked"
        assert "1 failed" in line

    def test_masked_pass(self):
        assert rc.judge_output(0, True, "5 passed in 0.1s")[0] == "pass_masked"

    def test_real_failure(self):
        assert rc.judge_output(1, False, "1 failed")[0] == "fail"

    def test_clean_pass(self):
        assert rc.judge_output(0, False, "5 passed")[0] == "pass"


# ---------------------------------------------------------------- audit

class TestAudit:
    def test_counts_masked_and_hidden_failures(self, tmp_path):
        logs = tmp_path / "logs"
        (_Log()
         .bash("pytest -q | tail -3", "1 failed, 9 passed in 0.3s")
         .bash("pytest -q | tail -3", "10 passed in 0.3s")
         .bash("pytest -q", "10 passed in 0.3s")
         .write(logs))
        report = rc.audit(logs)
        assert report.sessions == 1
        assert report.runs == 3
        assert report.masked == 2
        assert len(report.printed_failures_exit_0) == 1
        assert "1 failed" in report.printed_failures_exit_0[0].detail

    def test_stale_claim_after_edit(self, tmp_path):
        logs = tmp_path / "logs"
        (_Log()
         .bash("pytest -q", "10 passed")
         .edit("/repo/src/auth.py")
         .say("Done. All tests pass.")
         .write(logs))
        report = rc.audit(logs)
        assert len(report.stale_claims) == 1
        assert "auth.py" in report.stale_claims[0].detail

    def test_backed_claim_is_not_stale(self, tmp_path):
        logs = tmp_path / "logs"
        (_Log()
         .edit("/repo/src/auth.py")
         .bash("pytest -q", "10 passed")
         .say("All tests pass.")
         .write(logs))
        assert rc.audit(logs).stale_claims == []

    def test_doc_edit_does_not_make_claim_stale(self, tmp_path):
        logs = tmp_path / "logs"
        (_Log()
         .bash("pytest -q", "10 passed")
         .edit("/repo/README.md")
         .say("All tests pass.")
         .write(logs))
        assert rc.audit(logs).stale_claims == []

    def test_hypothetical_is_not_a_claim(self):
        assert rc.find_claims("Let me make sure the tests pass.") == []
        assert rc.find_claims("I'll check whether tests pass") == []
        assert rc.find_claims("All 42 tests pass.")

    def test_subagent_logs_counted_as_runs_not_sessions(self, tmp_path):
        logs = tmp_path / "logs"
        _Log().bash("pytest -q", "1 passed").write(logs)
        _Log().bash("npm test | tail", "2 passed").write(logs / "s1" / "subagents", "agent-a.jsonl")
        report = rc.audit(logs)
        assert report.sessions == 1
        assert report.runs == 2

    def test_missing_log_dir_is_empty_report(self, tmp_path):
        report = rc.audit(tmp_path / "nope")
        assert report.runs == 0 and report.sessions == 0

    def test_project_slug_matches_claude_code(self):
        assert rc.project_slug("/Users/me/my.repo") == "-Users-me-my-repo"


class TestDeadDocRefs:
    def test_reports_deleted_path_only(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / "old_helper.py").write_text("y = 2\n")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "add"], check=True)
        subprocess.run(["git", "-C", str(repo), "rm", "-q", "old_helper.py"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "rm"], check=True)
        (repo / "AGENTS.md").write_text(
            "Use `old_helper.py` for parsing.\n"
            "Entry point is `app.py`.\n"
            "Example: `src/your_module.py`.\n"
            "`legacy.py` was removed last year.\n")
        refs = rc.dead_doc_refs(str(repo))
        assert len(refs) == 1
        assert "old_helper.py" in refs[0].detail and "AGENTS.md:1" in refs[0].detail


# ---------------------------------------------------------------- hook + ledger

def _payload(cmd, cwd, event="PostToolUse", stdout="", error=None):
    p = {"hook_event_name": event, "tool_name": "Bash", "cwd": str(cwd),
         "session_id": "sess-1", "tool_input": {"command": cmd},
         "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False}}
    if error:
        p["error"] = error
    return p


class TestHook:
    def test_records_valid_akf_receipt(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        assert rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed")) is None
        ledger = rc.read_ledger(str(repo))
        assert len(ledger) == 1
        r = ledger[0]
        AKF(**r)  # a receipt is a valid AKF unit
        assert r["meta"]["writer"] == "akf-hook"
        assert r["meta"]["tree"] == rc.tree_hash(str(repo))
        assert r["claims"][0]["evidence"][0]["type"] == "test_pass"
        assert (repo / ".akf" / ".gitignore").read_text().splitlines()[-1] == "*"

    def test_failure_event_records_exit_code(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, event="PostToolUseFailure",
                                error="Exit code 1\n1 failed"))
        r = rc.read_ledger(str(repo))[0]
        assert "exit=1" in r["claims"][0]["evidence"][0]["detail"]
        assert r["claims"][0]["evidence"][0]["type"] == "test_fail"

    def test_masked_failure_warns_agent(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        out = rc.handle_hook(_payload("pytest -q | tail -3", repo, stdout="2 failed, 8 passed"))
        ctx = out["hookSpecificOutput"]["additionalContext"]
        assert "2 failed" in ctx and "pipefail" in ctx
        assert rc.read_ledger(str(repo))[0]["meta"]["result"] == "fail_masked"

    def test_ignores_non_runs_and_other_tools(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        assert rc.handle_hook(_payload("ls", repo)) is None
        assert rc.handle_hook({"tool_name": "Edit", "tool_input": {}}) is None
        assert rc.read_ledger(str(repo)) == []

    def test_redacts_secrets(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("API_TOKEN=abc123 pytest -q", repo, stdout="1 passed"))
        line = (repo / ".akf" / "receipts.jsonl").read_text()
        assert "abc123" not in line and "API_TOKEN=***" in line

    @pytest.mark.parametrize("cmd, secret", [
        ("pytest -q --token={s}", "abc123"),
        ("pytest -q --token {s}", "abc123"),
        ("pytest --api-key '{s}' -q", "abc 123"),
        ('pytest --db-password="{s}" -q', "abc 123"),
        ("pytest --authToken={s}", "abc123"),
        ("pytest --key {s}", "abc123"),
        ('API_KEY="{s}" pytest -q', "abc 123"),
        ("api_key={s} pytest -q", "abc123"),
        ('bash -c "pytest --token=\\"{s}\\""', "abc123"),
        ("mvn test -Ddb.password={s}", "abc123"),
        ("curl -H 'Authorization: Bearer {s}' x && pytest", "abc123"),
        ("curl -H 'X-Api-Key: {s}' x && pytest", "abc123"),
        ("curl -d '{{\"password\": \"{s}\"}}' x && pytest", "abc123"),
        ("curl -u me:{s} x && pytest", "abc123"),
        ("curl 'http://x/?access_token={s}&a=1' && pytest", "abc123"),
        ("DATABASE_URL=postgres://me:{s}@db/x pytest", "abc123"),
        ("pytest {s}", "ghp_" + "a1" * 18),
        ("pytest {s}", "github_pat_" + "a1" * 20),
        ("pytest {s}", "sk-" + "proj-" + "a1" * 12),
        ("pytest {s}", "AKIA" + "A1" * 8),
        ("pytest {s}", "xoxb-" + "12" * 8),
        ("pytest {s}", ".".join(["eyJ" + "a1" * 6, "eyJ" + "b2" * 6, "c3" * 8])),
    ])
    def test_redacts_secrets_in_flags_headers_and_known_formats(self, cmd, secret):
        out = rc.redact(cmd.format(s=secret))
        assert secret not in out and "123" not in out and "***" in out
        assert rc.redact(out) == out

    @pytest.mark.parametrize("cmd", [
        "pytest -q tests/test_token.py::test_password -k 'token or secret'",
        "pytest --max-tokens 100 --token-count=5 --password-file x",
        "pytest --token=$TOKEN --api-key \"$API_KEY\"",
        "TOKEN=$(gh auth token) pytest",
        "pytest --secret -q",
        "docker run -u 1000:1000 app pytest",
        "date -u +%H:%M; pytest",
        "npm run test:token && npx tsc --noEmit",
        "pytest sk-learn-contrib-extra-tests",
        "curl http://localhost:3000/a@b && pytest",
    ])
    def test_redaction_leaves_ordinary_commands_alone(self, cmd):
        assert rc.redact(cmd) == cmd

    def test_redaction_is_fast_on_long_commands(self):
        for blob in ("a" * 200_000, "token" * 40_000, "-" * 200_000, "eyJ" * 60_000,
                     "a.b-" * 50_000, "\"\\" * 50_000, "://" * 60_000):
            start = time.perf_counter()
            rc.redact("cat <<'E'\n" + blob + "\nE\npytest -q")
            assert time.perf_counter() - start < 2

    def test_old_receipts_are_redacted_when_shown(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q --token=abc123", repo, stdout="1 passed"))
        ledger = repo / ".akf" / "receipts.jsonl"
        assert "abc123" not in ledger.read_text()
        ledger.write_text(ledger.read_text().replace("***", "abc123"))  # saved by 1.7.7
        monkeypatch.chdir(repo)
        for opt in ("--pr", "--history", "--last"):
            out = CliRunner().invoke(main, ["receipts", opt]).output
            assert "abc123" not in out and "--token=***" in out

    def test_audit_findings_are_redacted(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        logs = tmp_path / "logs"
        _Log().bash("pytest --token=abc123 | tail -3", "1 failed, password=abc123").write(logs)
        for opt in (["--show", "masked"], ["--json"]):
            out = CliRunner().invoke(main, ["receipts", "--logs", str(logs), *opt]).output
            assert "abc123" not in out and "--token=***" in out

    def test_cli_hook_never_fails(self):
        result = CliRunner().invoke(main, ["hook", "receipt"], input="not json")
        assert result.exit_code == 0


class TestReaders:
    def test_last_line_current_then_stale(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        line = rc.last_line(str(repo))
        assert "exit 0" in line and "(current)" in line
        (repo / "app.py").write_text("x = 2\n")
        assert "STALE" in rc.last_line(str(repo))

    def test_last_line_match_and_empty(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        assert rc.last_line(str(repo)) is None
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        rc.handle_hook(_payload("npx tsc --noEmit", repo, stdout=""))
        assert rc.last_line(str(repo), "pytest").startswith("pytest -q")

    def test_pr_block(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        rc.handle_hook(_payload("pytest -q", repo, stdout="4 passed"))
        block = rc.pr_block(str(repo))
        assert block.startswith("### Verification receipts")
        assert block.count("| `pytest -q` |") == 1  # latest per command
        assert "current tree" in block

    def test_cli_last_exit_codes(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        runner = CliRunner()
        assert runner.invoke(main, ["receipts", "--last"]).exit_code == 2
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        assert runner.invoke(main, ["receipts", "--last"]).exit_code == 0
        (repo / "app.py").write_text("x = 3\n")
        assert runner.invoke(main, ["receipts", "--last"]).exit_code == 1

    def test_cli_last_masked_failure_is_not_ok(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        rc.handle_hook(_payload("pytest -q | tail", repo, stdout="1 failed, 2 passed"))
        result = CliRunner().invoke(main, ["receipts", "--last"])
        assert "exit 0" in result.output and "fail_masked" in result.output
        assert result.exit_code == 1

    def test_tree_hash_unknown_when_git_fails(self, tmp_path):
        assert rc.tree_hash(str(tmp_path)) is None  # not a git repo


class TestProjectChecks:
    """`akf receipts --record`: a project names its own check command."""

    def _cli(self, *args):
        return CliRunner().invoke(main, ["receipts", *args])

    @pytest.fixture
    def repo(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        return repo

    def test_unknown_script_is_recorded_only_after_adding_it(self, repo):
        rc.handle_hook(_payload("./smoke.sh", repo, stdout="ok"))
        assert rc.read_ledger(str(repo)) == []
        assert self._cli("--record", "./smoke.sh").exit_code == 0
        rc.handle_hook(_payload("BASE=x ./smoke.sh --env staging", repo, stdout="ok"))
        r, = rc.read_ledger(str(repo))
        AKF(**r)
        assert r["meta"]["kinds"] == ["check"]
        assert r["claims"][0]["evidence"][0]["type"] == "check_pass"
        assert self._cli("--last", "--match", "smoke.sh").exit_code == 0
        (repo / "app.py").write_text("x = 9\n")
        assert self._cli("--last", "--match", "smoke.sh").exit_code == 1

    def test_failed_and_masked_runs_are_not_ok(self, repo):
        self._cli("--record", "./smoke.sh")
        rc.handle_hook(_payload("./smoke.sh", repo, event="PostToolUseFailure", error="Exit code 1\nno"))
        assert self._cli("--last").exit_code == 1
        assert rc.handle_hook(_payload("./smoke.sh | tail -3", repo, stdout="1 failed")) is not None
        assert self._cli("--last").exit_code == 1

    @pytest.mark.parametrize("cmd,expected", [
        ("./smoke.sh", True), ("cd app && ./smoke.sh", True), ("(./smoke.sh)", True),
        ("./smoke.sh   --fast", True), ("./smoke.sh 2>&1 | tail", True),
        ("./smoke.sh.bak", False), ("cat ./smoke.sh", False), ("echo './smoke.sh'", False),
        ("chmod +x ./smoke.sh", False),
    ])
    def test_matches_whole_words_at_the_start(self, cmd, expected):
        assert (rc.detect_run(cmd, ["./smoke.sh"]) is not None) is expected

    def test_keeps_other_settings_and_does_not_add_twice(self, repo):
        (repo / ".akf").mkdir()
        cfg = repo / ".akf" / "config.json"
        cfg.write_text('{"agent": "a", "rules": [1]}')
        self._cli("--record", "./smoke.sh")
        assert "Already recorded" in self._cli("--record", " ./smoke.sh ").output
        self._cli("--record", "./b.sh")
        assert json.loads(cfg.read_text()) == {
            "agent": "a", "rules": [1], "receipts": {"checks": ["./smoke.sh", "./b.sh"]}}

    def test_known_command_needs_no_adding(self, repo):
        assert "Already recorded" in self._cli("--record", "npm run test:staging").output
        assert not (repo / ".akf" / "config.json").exists()

    def test_stays_out_of_git_status(self, repo):
        self._cli("--record", "./smoke.sh")
        assert ".akf" not in subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                                            capture_output=True, text=True).stdout

    @pytest.mark.parametrize("command", ["", "  ", "a && b", "a | tail", "./s 'x y'", "./s $ENV", "a\nb"])
    def test_refuses_what_it_cannot_match(self, repo, command):
        result = self._cli("--record", command)
        assert result.exit_code == 1 and "Not added" in result.output
        assert not (repo / ".akf").exists()

    @pytest.mark.parametrize("content", [
        "not json", "[]", "3", '{"receipts": []}', '{"receipts": {"checks": "x"}}'])
    def test_damaged_config_is_left_alone_and_never_breaks_the_hook(self, repo, content):
        (repo / ".akf").mkdir()
        cfg = repo / ".akf" / "config.json"
        cfg.write_text(content)
        assert self._cli("--record", "./smoke.sh").exit_code == 1
        assert cfg.read_text() == content
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        assert len(rc.read_ledger(str(repo))) == 1

    def test_odd_entries_are_ignored(self, repo):
        (repo / ".akf").mkdir()
        (repo / ".akf" / "config.json").write_text('{"receipts": {"checks": [1, null, "", "./a.sh"]}}')
        assert rc.project_checks(str(repo)) == ["./a.sh"]

    def test_needs_a_git_repository(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert self._cli("--record", "./smoke.sh").exit_code == 1

    @pytest.mark.parametrize("flag", ["--last", "--history"])
    def test_no_matching_run_names_the_latest_one(self, repo, flag):
        assert "No receipts yet" in self._cli(flag, "--match", "staging").output
        rc.handle_hook(_payload("npm test", repo, stdout="3 passed"))
        result = self._cli(flag, "--match", "staging")
        assert result.exit_code == 2
        assert "No recorded run contains 'staging'" in result.output
        assert "Latest recorded run: npm test" in result.output
        assert "--install" not in result.output


class TestFilesPerReceipt:
    @staticmethod
    def _files(receipt):
        return {f["path"]: f["change"] for f in receipt["meta"]["files"]}

    def test_first_receipt_compares_with_last_commit(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / "app.py").write_text("x = 2\n")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        r = rc.read_ledger(str(repo))[0]
        AKF(**r)
        assert self._files(r) == {"app.py": "modified"}
        assert r["meta"]["files_since"] == "last_commit"

    def test_each_receipt_lists_only_changes_since_the_previous(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, event="PostToolUseFailure",
                                error="Exit code 1\n1 failed"))
        (repo / "new café.py").write_text("y = 1\n")
        (repo / "app.py").unlink()
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        rc.handle_hook(_payload("npx tsc --noEmit", repo))
        failed, fixed, again = rc.read_ledger(str(repo))
        assert failed["meta"]["files"] == [] and failed["meta"]["result"] == "fail"
        assert self._files(fixed) == {"new café.py": "added", "app.py": "deleted"}
        assert fixed["meta"]["files_since"] == "previous_receipt"
        assert again["meta"]["files_total"] == 0

    def test_committing_does_not_hide_changes(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        (repo / "app.py").write_text("x = 2\n")
        subprocess.run(["git", "-C", str(repo), "commit", "-qam", "edit"], check=True)
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        assert self._files(rc.read_ledger(str(repo))[1]) == {"app.py": "modified"}

    def test_ignored_files_are_left_out(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / ".gitignore").write_text(".env\n")
        (repo / ".env").write_text("K=1\n")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        assert ".env" not in self._files(rc.read_ledger(str(repo))[0])

    def test_pruned_previous_tree_falls_back_to_last_commit(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        ledger = repo / ".akf" / "receipts.jsonl"
        r = json.loads(ledger.read_text())
        r["meta"]["tree"] = "1" * 40
        ledger.write_text(json.dumps(r) + "\n")
        (repo / "app.py").write_text("x = 2\n")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        last = rc.read_ledger(str(repo))[1]
        assert last["meta"]["files_since"] == "last_commit"
        assert self._files(last) == {"app.py": "modified"}

    def test_long_lists_are_capped_with_the_real_total(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        for i in range(rc.MAX_FILES + 5):
            (repo / f"f{i:03}.py").write_text("")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        meta = rc.read_ledger(str(repo))[0]["meta"]
        assert len(meta["files"]) == rc.MAX_FILES
        assert meta["files_total"] == rc.MAX_FILES + 5
        out = "\n".join(rc.history_lines(str(repo)))
        assert "at least 100 different files changed" in out
        assert "100  (top level)  (100 added)" in out and "... and 5 more" in out

    def test_unknown_is_not_reported_as_no_changes(self, tmp_path):
        assert rc.changed_files(str(tmp_path), None) is None
        repo = tmp_path / "empty"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)  # no commit yet
        (repo / "a.py").write_text("")
        rc.handle_hook(_payload("pytest -q", repo, stdout="1 passed"))
        assert "files" not in rc.read_ledger(str(repo))[0]["meta"]
        assert "files: not recorded" in "\n".join(rc.history_lines(str(repo)))

    def test_cli_history(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        runner = CliRunner()
        assert runner.invoke(main, ["receipts", "--history"]).exit_code == 2
        rc.handle_hook(_payload("pytest -q", repo, event="PostToolUseFailure",
                                error="Exit code 1\n1 failed"))
        (repo / "app.py").write_text("x = 2\n")
        rc.handle_hook(_payload("pytest -q", repo, stdout="3 passed"))
        out = runner.invoke(main, ["receipts", "--history"])
        assert out.exit_code == 0
        assert out.output.index("fail · exit 1") < out.output.index("pass · exit 0")
        assert "1 file changed since the previous receipt" in out.output
        assert "modified  app.py" in out.output
        assert runner.invoke(main, ["receipts", "--history", "--match", "tsc"]).exit_code == 2


class TestHistorySummary:
    @staticmethod
    def _run(repo, session="sess-1", **kw):
        rc.handle_hook({**_payload("pytest -q", repo, **kw), "session_id": session})

    def test_summary_counts_only_the_latest_session(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        self._run(repo, "old", stdout="3 passed")
        self._run(repo, "new", event="PostToolUseFailure", error="Exit code 1\n1 failed")
        (repo / "app.py").write_text("x = 2\n")
        self._run(repo, "new", stdout="3 passed")
        (repo / "app.py").write_text("x = 3\n")
        self._run(repo, "new", stdout="3 passed")
        lines = rc.history_lines(str(repo))
        assert lines[0] == "Latest session: 3 runs · 1 failed · 2 passed"
        assert lines[1] == "  1 different file changed before these runs"  # edited twice, counted once
        assert [x.endswith("other session") for x in lines if "· exit" in x] == [True, False, False, False]

    def test_summary_covers_runs_older_than_the_limit(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        for _ in range(4):
            self._run(repo, stdout="3 passed")
        lines = rc.history_lines(str(repo), limit=2)
        assert lines[0].startswith("Latest session: 4 runs")
        assert sum("· exit" in x for x in lines) == 2

    def test_summary_keeps_hidden_results_apart_from_passes(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        for cmd, out in (("pytest -q | tail -3", "1 failed, 2 passed"),
                         ("pytest -q | tail -3", "3 passed"), ("pytest -q", "3 passed")):
            rc.handle_hook(_payload(cmd, repo, stdout=out))
        assert rc.history_lines(str(repo))[0] == (
            "Latest session: 3 runs · 1 printed failures but exited 0 · "
            "1 looked passed, exit code hidden · 1 passed")
        assert "2 runs" in rc.history_lines(str(repo), match="tail")[0]
        assert "containing 'tail'" in rc.history_lines(str(repo), match="tail")[0]

    def test_older_receipts_without_session_or_files(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        self._run(repo, None, stdout="3 passed")
        ledger = repo / ".akf" / "receipts.jsonl"
        r = json.loads(ledger.read_text())
        for k in ("files", "files_total", "files_since"):
            r["meta"].pop(k)
        ledger.write_text(json.dumps(r) + "\n")
        lines = rc.history_lines(str(repo))
        assert lines[:2] == ["Runs with no session recorded: 1 run · 1 passed", "  files: not recorded"]

    def test_long_list_is_grouped_and_files_expands_it(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        for folder, n in (("src/api", 8), ("tests", 4)):
            (repo / folder).mkdir(parents=True)
            for i in range(n):
                (repo / folder / f"f{i}.py").write_text("")
        (repo / "app.py").write_text("x = 2\n")
        self._run(repo, stdout="3 passed")
        monkeypatch.chdir(repo)
        short = CliRunner().invoke(main, ["receipts", "--history"]).output
        assert "   8  src/api/  (8 added)" in short and "   4  tests/  (4 added)" in short
        assert "1  (top level)  (1 modified)" in short
        assert "src/api/f0.py" not in short and "--history --files" in short
        full = CliRunner().invoke(main, ["receipts", "--history", "--files"]).output
        assert "added     src/api/f0.py" in full and "modified  app.py" in full
        assert "(8 added)" not in full and "grouped by folder" not in full

    def test_grouping_uses_shallower_folders_when_there_are_many(self):
        files = [{"path": f"pkg/m{i}/a.py", "change": "added"} for i in range(12)]
        assert rc.group_by_folder(files) == [("pkg/", {"added": 12})]
        assert len(rc.group_by_folder(files, max_groups=12)) == 12

    def test_many_top_level_folders_are_cut_with_a_count(self, tmp_path):
        files = [{"path": f"d{i:02}/a.py", "change": "added"} for i in range(13)]
        lines = rc._file_lines(files, 13, 10, False)
        assert len(lines) == 11 and lines[-1].strip() == "3  in 3 more folders"

    def test_files_shared_with_another_session_are_labelled(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / "a.py").write_text("a")  # session A's edit
        (repo / "b.py").write_text("b")  # session B's edit, made before A runs its tests
        self._run(repo, "A", stdout="3 passed")
        assert "another session" not in "\n".join(rc.history_lines(str(repo)))  # no sign of B yet
        self._run(repo, "B", stdout="3 passed")
        lines = rc.history_lines(str(repo))
        assert sum("another session ran here too" in x for x in lines) == 2
        assert "may include their changes" in lines[2] and lines[3] == ""
        assert "another session ran here too" in "\n".join(rc.history_lines(str(repo), match="pytest"))

    def test_one_session_is_not_labelled(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        for _ in range(3):
            self._run(repo, stdout="3 passed")
        assert "session ran" not in "\n".join(rc.history_lines(str(repo)))

    def test_a_much_later_session_does_not_label_the_earlier_one(self):
        def r(session, at):
            return {"at": at, "meta": {"session": session}}
        assert rc._shared_with_other_sessions([
            r("A", "2026-12-01T10:00:00+00:00"), r("A", "2026-12-01T11:00:00+00:00"),
            r("B", "2026-12-02T10:00:00+00:00"), r("B", "2026-12-02T10:01:00+00:00"),
            r(None, "bad date")]) == [False, False, True, False, False]


class TestInstall:
    def test_install_is_idempotent_and_preserves_settings(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text(json.dumps({"model": "opus"}))
        rc.install(str(repo))
        first = (repo / ".claude" / "settings.json").read_text()
        rc.install(str(repo))
        assert (repo / ".claude" / "settings.json").read_text() == first
        settings = json.loads(first)
        assert settings["model"] == "opus"
        for event in ("PostToolUse", "PostToolUseFailure"):
            entries = settings["hooks"][event]
            assert len(entries) == 1 and entries[0]["matcher"] == "Bash"
            assert entries[0]["hooks"][0]["command"] == "akf hook receipt"
        agents = (repo / "AGENTS.md").read_text()
        assert agents.count(rc.STANZA_BEGIN) == 1 and "akf receipts --last" in agents

    def test_invalid_settings_left_untouched(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text("{not json")
        msgs = rc.install(str(repo))
        assert msgs[0].startswith("skipped")
        assert (repo / ".claude" / "settings.json").read_text() == "{not json"


class TestCliAudit:
    def test_audit_output(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        logs = tmp_path / "logs"
        _Log().bash("pytest -q | tail -3", "1 failed, 2 passed").write(logs)
        out = CliRunner().invoke(main, ["receipts", "--logs", str(logs)]).output
        assert "Verification runs" in out and "1 (100%)" in out
        assert "Nothing was written or sent" in out
        assert not (repo / ".akf").exists()

    def test_show_and_json(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        logs = tmp_path / "logs"
        _Log().bash("pytest -q | tail -3", "1 failed, 2 passed").write(logs)
        runner = CliRunner()
        shown = runner.invoke(main, ["receipts", "--logs", str(logs), "--show", "masked"]).output
        assert "1 failed" in shown and "$ pytest -q | tail -3" in shown
        data = json.loads(runner.invoke(main, ["receipts", "--logs", str(logs), "--json"]).output)
        assert data["runs"] == 1 and data["masked"] == 1


class TestRoughEdges:
    """1.7.2: rough edges found in the end-to-end run."""

    def test_akf_dir_stays_out_of_git_status(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        status = subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                                capture_output=True, text=True).stdout
        assert ".akf" not in status

    def test_legacy_gitignore_is_upgraded(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / ".akf").mkdir()
        (repo / ".akf" / ".gitignore").write_text("receipts.jsonl\n")
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        assert (repo / ".akf" / ".gitignore").read_text().splitlines()[-1] == "*"

    def test_custom_gitignore_is_left_alone(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / ".akf").mkdir()
        (repo / ".akf" / ".gitignore").write_text("# mine\n")
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        assert (repo / ".akf" / ".gitignore").read_text() == "# mine\n"

    def test_install_refuses_outside_git(self, tmp_path, monkeypatch):
        d = tmp_path / "plain"
        d.mkdir()
        monkeypatch.chdir(d)
        result = CliRunner().invoke(main, ["receipts", "--install"])
        assert result.exit_code == 1
        assert "git init" in result.output
        assert not (d / ".claude").exists()

    def test_audit_footer_knows_hook_is_installed(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        monkeypatch.chdir(repo)
        runner = CliRunner()
        logs = ["--logs", str(tmp_path / "nologs")]
        before = runner.invoke(main, ["receipts", *logs]).output
        assert "akf receipts --install" in before
        assert runner.invoke(main, ["receipts", "--install"]).exit_code == 0
        after = runner.invoke(main, ["receipts", *logs]).output
        assert "akf receipts --install" not in after
        assert "akf receipts --last" in after

    def test_hook_installed_detects_plugin_ledger(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        assert not rc.hook_installed(str(repo))
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        assert rc.hook_installed(str(repo))


class TestTreeIncludesUntracked:
    """A receipt describes the code as it was, new files included (1.7.3)."""

    def test_new_untracked_file_makes_receipt_stale(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        assert rc.last_status(str(repo))[1] == 0
        (repo / "new_module.py").write_text("x = 1\n")
        line, code = rc.last_status(str(repo))
        assert code == 1 and "STALE" in line

    def test_gitignored_files_do_not_count(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / ".gitignore").write_text("*.log\n")
        subprocess.run(["git", "add", ".gitignore"], cwd=repo, check=True)
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        (repo / "run.log").write_text("noise\n")
        assert rc.last_status(str(repo))[1] == 0

    def test_users_index_is_untouched(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / "staged.py").write_text("a = 1\n")
        subprocess.run(["git", "add", "staged.py"], cwd=repo, check=True)
        (repo / "unstaged.py").write_text("b = 2\n")
        before = subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                                capture_output=True, text=True).stdout
        rc.tree_hash(str(repo))
        after = subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                               capture_output=True, text=True).stdout
        assert before == after

    def test_same_content_same_tree(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        (repo / "x.py").write_text("x = 1\n")
        t1 = rc.tree_hash(str(repo))
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.email=t@x.invalid", "-c", "user.name=t",
                        "commit", "-qm", "c"], cwd=repo, check=True)
        assert rc.tree_hash(str(repo)) == t1


class TestUnmaskedHiddenFailures:
    """Exit 0 with no pipe but a failing test summary (1.7.3)."""

    @pytest.mark.parametrize("out", [
        "1 failed, 2 passed in 0.1s",
        "Tests:       2 failed, 10 passed, 12 total",
        "Found 3 errors in 2 files",
        "src/a.ts(1,1): error TS2322: Type 'x' is not assignable",
        "FAILED tests/test_a.py::test_x - assert 1 == 2",
    ])
    def test_failure_summary_overrules_exit_0(self, out):
        assert rc.judge_output(0, False, out)[0] == "fail_masked"

    @pytest.mark.parametrize("out", [
        "5 passed in 0.3s",
        "Traceback (most recent call last):\n  ValueError: expected\n5 passed in 0.2s",
        "test_handles_failed_login PASSED\n3 passed",
        "Tests: 0 failed, 3 passed",
    ])
    def test_passing_output_stays_pass(self, out):
        assert rc.judge_output(0, False, out)[0] == "pass"

    def test_hook_warning_does_not_blame_a_pipe(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        out = rc.handle_hook(_payload("npm test", repo, stdout="Tests: 1 failed, 2 passed"))
        msg = out["hookSpecificOutput"]["additionalContext"]
        assert "test script itself hides failures" in msg and "pipe" not in msg.split("(")[1].split(")")[0]


def test_detect_accepts_long_json_text():
    import akf
    long_json = json.dumps({"v": "1.0", "claims": [{"c": "y" * 400, "t": 0.9}]})
    result = akf.detect(long_json)
    assert result and result["format"] == "json_string"


def test_same_size_edit_in_same_second_is_stale(tmp_path):
    """git's racy-clean case: a rewrite with identical size within the same
    second as the index must still change the tree (1.7.3)."""
    for i in range(15):
        repo = _git_repo(tmp_path / f"r{i}")
        before = rc.tree_hash(str(repo))
        target = next(p for p in repo.iterdir() if p.is_file() and p.suffix == ".py")
        text = target.read_text()
        target.write_text(text[:-2] + ("9" if text[-2] != "9" else "8") + text[-1])
        assert len(target.read_text()) == len(text)
        assert rc.tree_hash(str(repo)) != before, f"iteration {i}: edit not seen"


class TestCheckedByHand:
    """`akf receipts --checked`: a person's own check, and what changed since."""

    def _cli(self, *args):
        return CliRunner().invoke(main, ["receipts", *args])

    @pytest.fixture
    def repo(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "r")
        (repo / "src").mkdir()
        for name in ("login.py", "checkout.py"):
            (repo / "src" / name).write_text("x = 1\n")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "src"], check=True)
        monkeypatch.chdir(repo)
        return repo

    def test_saves_then_lists_what_changed(self, repo):
        none = self._cli("--checked")
        assert none.exit_code == 2 and "--checked \"signup" in none.output
        assert self._cli("--checked", "signup to  checkout works").exit_code == 0
        r, = rc.read_ledger(str(repo), rc.CHECKED)
        AKF(**r)
        assert r["claims"][0]["c"] == "signup to checkout works"
        same = self._cli("--checked")
        assert same.exit_code == 0 and "no files changed since" in same.output
        (repo / "src" / "checkout.py").write_text("x = 2\n")
        (repo / "new.py").write_text("y = 1\n")
        after = self._cli("--checked")
        assert after.exit_code == 1
        assert "2 files changed since" in after.output
        assert "src/checkout.py" in after.output and "new.py" in after.output
        assert "Redo the parts these files touch" in after.output and "--shared" in after.output

    def test_committing_the_same_code_is_not_a_change(self, repo):
        (repo / "src" / "login.py").write_text("x = 5\n")
        self._cli("--checked", "login works")
        subprocess.run(["git", "-C", str(repo), "commit", "-qam", "same"], check=True)
        assert self._cli("--checked").exit_code == 0

    @pytest.mark.parametrize("shared", ["src/login.py", "./src/login.py", "src", "src/"])
    def test_shared_code_means_redo_everything(self, repo, shared):
        self._cli("--checked", "signup works")
        assert "added" in self._cli("--shared", shared).output
        assert "Already" in self._cli("--shared", shared).output
        (repo / "app.py").write_text("x = 7\n")
        assert "Redo the parts" in self._cli("--checked").output
        (repo / "src" / "login.py").unlink()
        out = self._cli("--checked").output
        assert "Shared code changed: src/login.py. Redo the whole flow" in out
        assert "Redo the parts" not in out and "akf receipts --shared" not in out

    def test_shared_name_does_not_match_a_longer_name(self, repo):
        self._cli("--checked", "a")
        self._cli("--shared", "src/login.py")
        (repo / "src" / "login.py.txt").write_text("z")
        assert "whole flow" not in self._cli("--checked").output

    def test_shared_path_is_relative_to_where_you_are(self, repo, monkeypatch):
        monkeypatch.chdir(repo / "src")
        assert self._cli("--shared", "login.py").exit_code == 0
        assert rc.shared_paths(str(repo)) == ["src/login.py"]

    @pytest.mark.parametrize("path", ["", ".", "..", "/", "../x", "missing.py", ".git", "secret.env", "empty"])
    def test_refuses_shared_paths_it_cannot_follow(self, repo, path):
        (repo / ".gitignore").write_text("*.env\n")
        (repo / "secret.env").write_text("a")
        (repo / "empty").mkdir()
        result = self._cli("--shared", path)
        assert result.exit_code == 1 and "Not saved" in result.output
        assert not (repo / ".akf").exists()

    def test_never_counts_as_a_recorded_run(self, repo):
        self._cli("--checked", "npm test passed")
        assert self._cli("--last").exit_code == 2
        assert self._cli("--history").exit_code == 2
        assert self._cli("--pr").exit_code == 2
        assert rc.read_ledger(str(repo)) == []

    def test_repeating_a_check_replaces_the_old_one(self, repo):
        self._cli("--checked", "Signup works")
        self._cli("--checked", "search works")
        (repo / "app.py").write_text("x = 3\n")
        self._cli("--checked", "signup works")
        out = self._cli("--checked").output
        assert out.count("by hand") == 2 and out.index("signup") < out.index("search")
        only = self._cli("--checked", "--match", "SIGNUP")
        assert only.exit_code == 0 and "search" not in only.output
        assert self._cli("--checked", "--match", "nothing").exit_code == 2

    @pytest.mark.parametrize("note", ["   ", "\n", "x" * 201])
    def test_refuses_an_empty_or_long_note(self, repo, note):
        assert self._cli("--checked", note).exit_code == 1
        assert not (repo / ".akf").exists()

    def test_hides_secrets_and_stays_out_of_git(self, repo):
        self._cli("--checked", "login with password=hunter2 works")
        assert "hunter2" not in (repo / rc.CHECKED).read_text()
        assert subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                              capture_output=True, text=True).stdout == ""

    def test_akf_folder_is_not_project_code(self, repo):
        (repo / ".akf").mkdir()
        (repo / ".akf" / ".gitignore").write_text("# commit receipts\n")
        self._cli("--checked", "a")
        self._cli("--checked", "b")
        assert self._cli("--checked").exit_code == 0

    def test_says_so_when_git_no_longer_has_the_version(self, repo):
        self._cli("--checked", "signup works")
        path = repo / rc.CHECKED
        entry = json.loads(path.read_text())
        entry["meta"]["tree"] = "0" * 39 + "1"
        path.write_text(json.dumps(entry) + "\nnot json\n[]\n{}\n")
        result = self._cli("--checked")
        assert result.exit_code == 1 and "cannot tell" in result.output

    def test_not_saved_when_git_cannot_say(self, repo, monkeypatch):
        monkeypatch.setattr(rc, "tree_hash", lambda root: None)
        assert self._cli("--checked", "signup works").exit_code == 1
        assert not (repo / ".akf").exists()

    def test_long_lists_are_grouped(self, repo):
        self._cli("--checked", "a")
        for i in range(120):
            (repo / "src" / f"f{i}.py").write_text(str(i))
        assert "120  src/" in self._cli("--checked").output
        assert "src/f119.py" in self._cli("--checked", "--files").output

    def test_needs_a_git_repository(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert self._cli("--checked", "x").exit_code == 1
        assert self._cli("--checked").exit_code == 1


class TestSettingsChanges:
    """1.7.12: Claude Code's settings changed during a session."""

    @pytest.fixture(autouse=True)
    def _own_home(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "home-claude"))
        monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)

    def _repo(self, tmp_path):
        repo = _git_repo(tmp_path / "r")
        rc.install(str(repo))
        return repo, repo / ".claude" / "settings.json"

    def _change(self, repo, path, session="A", source="project_settings"):
        return rc.handle_hook({"hook_event_name": "ConfigChange", "source": source, "session_id": session,
                               "file_path": str(path), "cwd": str(repo)})

    def _drop(self, path, *events):
        data = json.loads(path.read_text())
        for event in events:
            del data["hooks"][event]
        path.write_text(json.dumps(data))

    def test_install_adds_the_hook_and_upgrades_an_older_install(self, tmp_path):
        repo, path = self._repo(tmp_path)
        full = path.read_text()
        assert json.loads(full)["hooks"]["ConfigChange"][0]["matcher"] == "project_settings|local_settings"
        self._drop(path, "ConfigChange")
        rc.install(str(repo))
        assert path.read_text() == full

    def test_reinstall_does_not_rewrite_the_file(self, tmp_path):
        repo, path = self._repo(tmp_path)
        path.write_text(json.dumps(json.loads(path.read_text())))  # same content, other layout
        before = path.read_text()
        rc.install(str(repo))
        assert path.read_text() == before

    def test_removed_hook_warns_everywhere_until_it_is_back(self, tmp_path, monkeypatch):
        repo, path = self._repo(tmp_path)
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        full = path.read_text()
        path.write_text("{}")
        assert self._change(repo, path) is None  # says nothing to the agent
        monkeypatch.chdir(repo)
        runner = CliRunner()
        for args in (["--last"], ["--history"], ["--pr"], ["--logs", str(tmp_path / "none")]):
            out = runner.invoke(main, ["receipts", *args]).output
            assert "Receipts are off: .claude/settings.json was changed during a session" in out, args
        assert "The receipt hook is on here" not in out
        assert "receipts OFF" in "\n".join(rc.history_lines(str(repo)))
        path.write_text(full)
        assert rc.recording_warning(str(repo)) is None
        assert "receipts OFF" in "\n".join(rc.history_lines(str(repo)))  # still in the history

    def test_warning_without_any_receipt(self, tmp_path, monkeypatch):
        repo, path = self._repo(tmp_path)
        path.write_text("{}")
        self._change(repo, path)
        monkeypatch.chdir(repo)
        result = CliRunner().invoke(main, ["receipts", "--last"])
        assert result.exit_code == 2 and "Receipts are off" in result.output

    def test_unrelated_edit_is_in_the_history_without_a_warning(self, tmp_path):
        repo, path = self._repo(tmp_path)
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        path.write_text(json.dumps({**json.loads(path.read_text()), "env": {"TOKEN": "s3cret"}}))
        self._change(repo, path)
        assert rc.recording_warning(str(repo)) is None
        assert "receipts still on" in "\n".join(rc.history_lines(str(repo)))
        assert "settings changed" not in "\n".join(rc.history_lines(str(repo), match="pytest"))
        assert "s3cret" not in (repo / rc.SETTINGS_CHANGES).read_text()

    def test_partly_off(self, tmp_path):
        repo, path = self._repo(tmp_path)
        self._drop(path, "PostToolUseFailure")
        self._change(repo, path)
        assert "partly off" in rc.recording_warning(str(repo))

    def test_disable_all_hooks_and_precedence(self, tmp_path):
        repo, path = self._repo(tmp_path)
        assert rc.recording_state(str(repo)) == "on"
        path.write_text(json.dumps({**json.loads(path.read_text()), "disableAllHooks": True}))
        assert rc.recording_state(str(repo)) == rc.recording_state(str(repo), plugin=True) == "off"
        (repo / ".claude" / "settings.local.json").write_text('{"disableAllHooks": false}')
        assert rc.recording_state(str(repo)) == "on"

    def test_hook_in_user_settings_counts(self, tmp_path):
        repo, path = self._repo(tmp_path)
        (tmp_path / "home-claude").mkdir()
        (tmp_path / "home-claude" / "settings.json").write_text(path.read_text())
        path.write_text("{}")
        assert rc.recording_state(str(repo)) == "on"

    @pytest.mark.parametrize("matcher,state", [("Bash", "on"), ("Edit|Bash", "on"), ("*", "on"), ("", "on"),
                                               ("Ba.*", "on"), ("Edit", "off"), ("(", "off")])
    def test_matcher(self, tmp_path, matcher, state):
        repo, path = self._repo(tmp_path)
        data = json.loads(path.read_text())
        for event in ("PostToolUse", "PostToolUseFailure"):
            data["hooks"][event][0]["matcher"] = matcher
        path.write_text(json.dumps(data))
        assert rc.recording_state(str(repo)) == state

    @pytest.mark.parametrize("text", ["{broken", "[]", '{"hooks": []}', '{"hooks": {"PostToolUse": {}}}',
                                      '{"hooks": {"PostToolUse": [1, {"hooks": [2]}]}}'])
    def test_damaged_settings_never_crash(self, tmp_path, text):
        repo, path = self._repo(tmp_path)
        rc.handle_hook(_payload("pytest -q", repo, stdout="2 passed"))
        path.write_text(text)
        self._change(repo, path)
        assert len(rc.settings_changes(str(repo))) == 1
        rc.recording_warning(str(repo)), rc.history_lines(str(repo))
        if text == "{broken":
            assert rc.recording_warning(str(repo)) is None
            assert "cannot tell" in "\n".join(rc.history_lines(str(repo)))

    def test_deleted_settings_file(self, tmp_path):
        repo, path = self._repo(tmp_path)
        path.unlink()
        self._change(repo, path)
        assert "Receipts are off" in rc.recording_warning(str(repo))

    def test_the_same_edit_from_several_sessions_is_saved_once(self, tmp_path):
        repo, path = self._repo(tmp_path)
        path.write_text("{}")
        self._change(repo, path, "A")
        self._change(repo, path, "B")
        assert len(rc.read_ledger(str(repo), rc.SETTINGS_CHANGES)) == 1

    @pytest.mark.parametrize("plugin_first", [True, False])
    def test_plugin_still_records_when_the_settings_hook_goes(self, tmp_path, monkeypatch, plugin_first):
        repo, path = self._repo(tmp_path)
        path.write_text("{}")
        for plugin in (plugin_first, not plugin_first):
            if plugin:
                monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", "/p")
            else:
                monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
            self._change(repo, path)
        assert [c["receipts"] for c in rc.settings_changes(str(repo))] == ["on"]
        assert rc.recording_warning(str(repo)) is None

    def test_plugin_turned_off_for_the_project(self, tmp_path, monkeypatch):
        repo, path = self._repo(tmp_path)
        monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", "/p")
        path.write_text('{"enabledPlugins": {"akf@some-market": false}}')
        self._change(repo, path)
        assert "Receipts are off" in rc.recording_warning(str(repo))

    def test_session_started_in_a_subfolder(self, tmp_path):
        repo, path = self._repo(tmp_path)
        sub = repo / "web" / ".claude" / "settings.json"
        sub.parent.mkdir(parents=True)
        sub.write_text(path.read_text())
        self._change(repo / "web", sub)
        assert rc.settings_changes(str(repo))[0]["file"] == "web/.claude/settings.json"
        assert rc.recording_warning(str(repo)) is None
        path.write_text("{}")  # the root's settings do not matter to that session
        assert rc.recording_warning(str(repo)) is None
        sub.write_text("{}")
        self._change(repo / "web", sub)
        assert "web/.claude/settings.json" in rc.recording_warning(str(repo))

    def test_other_sources_and_places_are_ignored(self, tmp_path):
        repo, path = self._repo(tmp_path)
        for source in ("user_settings", "policy_settings", "skills", "", None):
            self._change(repo, path, source=source)
        plain = tmp_path / "plain"
        plain.mkdir()
        self._change(plain, plain / ".claude" / "settings.json")
        assert not (repo / ".akf").exists() and not (plain / ".akf").exists()

    def test_changes_are_placed_by_time(self, tmp_path):
        repo, path = self._repo(tmp_path)
        run = rc.make_receipt("pytest -q", 0, rc.detect_run("pytest -q"), "pass", "t", "A")
        for at in ("2026-12-01T10:00:00+00:00", "2026-12-01T12:00:00+00:00"):
            rc.append_receipt(str(repo), {**run, "at": at})
        unit = {"at": "2026-12-01T11:00:00+00:00", "meta": {"file": ".claude/settings.json", "receipts": "on",
                                                             "content": "x", "session": "A"}}
        rc.append_receipt(str(repo), unit, rc.SETTINGS_CHANGES)
        kinds = [x.split(" ")[0] for x in rc.history_lines(str(repo)) if x.startswith(("pass", "settings"))]
        assert kinds == ["pass", "settings", "pass"]
