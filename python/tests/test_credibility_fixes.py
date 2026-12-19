"""Regression tests for the credibility fixes found in the Dec 2026 audit.

Each test pins a defect a careful first user would hit:
- an edit seconds after stamping was reported OK forever (10 s mtime gate)
- unreadable metadata crashed `akf check` with a traceback
- a stamp with no evidence could read OK
- stamped JSON had no content hash, so every clone read STALE
- a top-level JSON array crashed `akf stamp`
- replay reported "command not found" as REFUTED
- `akf init` installed an auto-stamp hook whose stamps are always LOW
"""

import json
import os
import time

from click.testing import CliRunner

from akf.check import check_file
from akf.cli import main
from akf.stamp import stamp_file
from akf.verify import verify_file


def _stamp_with_tests(path, **kw):
    return stamp_file(str(path), agent="t", evidence=["3/3 tests passed"], **kw)


class TestFastEditIsStale:
    def test_markdown_edit_right_after_stamp(self, tmp_path):
        p = tmp_path / "note.md"
        p.write_text("# Note\nbody\n")
        _stamp_with_tests(p)
        assert check_file(str(p)).status == "OK"
        with open(p, "a") as fh:  # same second as the stamp
            fh.write("edited\n")
        r = check_file(str(p))
        assert r.status == "STALE"
        assert r.reason == "modified_after_stamp"

    def test_sidecar_edit_right_after_stamp(self, tmp_path):
        p = tmp_path / "mod.py"
        p.write_text("x = 1\n")
        _stamp_with_tests(p)
        assert check_file(str(p)).status == "OK"
        p.write_text("x = 2\n")
        assert check_file(str(p)).status == "STALE"

    def test_mtime_only_change_stays_ok(self, tmp_path):
        p = tmp_path / "note.md"
        p.write_text("# Note\n")
        _stamp_with_tests(p)
        future = time.time() + 3600
        os.utime(p, (future, future))
        assert check_file(str(p)).status == "OK"


class TestInvalidNeverCrashes:
    def test_missing_version_is_invalid(self, tmp_path):
        p = tmp_path / "bad.md"
        p.write_text('---\n_akf: {"claims":[{"c":"x","t":0.9}]}\n---\nhi\n')
        r = check_file(str(p))
        assert r.status == "INVALID"
        assert r.exit_code == 2
        assert r.reason.startswith("invalid_metadata:")

    def test_cli_prints_one_line_no_traceback(self, tmp_path):
        p = tmp_path / "bad.md"
        p.write_text('---\n_akf: {"claims":[{"c":"x","t":0.9}]}\n---\nhi\n')
        result = CliRunner().invoke(main, ["check", str(p)])
        assert result.exit_code == 2
        assert result.output.startswith("INVALID")
        assert "Traceback" not in result.output
        assert len(result.output.strip().splitlines()) == 1


class TestOkRequiresEvidence:
    def test_no_evidence_is_never_ok(self, tmp_path):
        p = tmp_path / "f.md"
        p.write_text("# F\n")
        stamp_file(str(p), agent="t", trust_score=1.0, authority_tier=1)
        r = check_file(str(p))
        assert r.status == "LOW"
        assert r.reason == "no_evidence"

    def test_hand_written_high_confidence_stamp_is_low(self, tmp_path):
        p = tmp_path / "f.md"
        unit = {"v": "1.0", "claims": [{"c": "all good", "t": 0.95, "tier": 1}]}
        p.write_text("---\n_akf: " + json.dumps(unit) + "\n---\nbody\n")
        assert check_file(str(p)).status == "LOW"


class TestJson:
    def test_json_survives_fresh_checkout(self, tmp_path):
        p = tmp_path / "d.json"
        p.write_text('{"a": 1}\n')
        _stamp_with_tests(p)
        future = time.time() + 3600
        os.utime(p, (future, future))
        assert check_file(str(p)).status == "OK"

    def test_json_real_edit_is_stale(self, tmp_path):
        p = tmp_path / "d.json"
        p.write_text('{"a": 1}\n')
        _stamp_with_tests(p)
        doc = json.loads(p.read_text())
        doc["a"] = 2
        p.write_text(json.dumps(doc))
        assert check_file(str(p)).status == "STALE"

    def test_top_level_array_uses_sidecar(self, tmp_path):
        p = tmp_path / "arr.json"
        p.write_text("[1, 2]\n")
        _stamp_with_tests(p)
        assert json.loads(p.read_text()) == [1, 2]
        assert check_file(str(p)).status == "OK"


class TestReplayCommandNotFound:
    def test_missing_command_is_unreplayable_not_refuted(self, tmp_path):
        p = tmp_path / "f.md"
        p.write_text("# F\n")
        stamp_file(str(p), agent="t", evidence=["tests pass"],
                   replay="definitely-not-a-real-command-akf-xyz")
        r = verify_file(str(p), run=True)
        assert r.verdict == "UNREPLAYABLE"
        assert "command_not_runnable" in r.detail


class TestInitNoEvidenceFreeHook:
    def test_default_init_skips_claude_autostamp(self, tmp_path):
        result = CliRunner().invoke(main, ["init", "--path", str(tmp_path)])
        assert result.exit_code == 0
        assert not (tmp_path / ".claude").exists()

    def test_help_leads_with_core_commands(self):
        out = CliRunner().invoke(main, ["--help"]).output
        assert out.index("Core commands") < out.index("More commands")
        core = out[out.index("Core commands"):out.index("More commands")]
        for name in ("check", "stamp", "replay", "read", "init"):
            assert name in core


# --- An agent's review is not a human review ---------------------------------

import pytest as _pytest

from akf.stamp import parse_evidence_string


@_pytest.mark.parametrize("text", [
    "reviewed by claude-code",
    "Reviewed by @codex-bot",
    "approved by gpt-5 agent",
    "agent review: looks good",
    "AI review passed",
    "self-check: reviewed by copilot",
])
def test_agent_attributed_review_is_not_human_review(text):
    assert parse_evidence_string(text).type != "human_review"


@_pytest.mark.parametrize("text", [
    "reviewed by @HMAKT99",
    "human review by Dana",
    "peer review approved",
    "code review by @alice",
])
def test_human_review_still_classified(text):
    assert parse_evidence_string(text).type == "human_review"


def test_agent_review_alone_does_not_reach_ok(tmp_path):
    from akf.check import check_file
    from akf.stamp import stamp_file

    f = tmp_path / "notes.md"
    f.write_text("# notes\n")
    stamp_file(str(f), agent="claude-code", evidence=["reviewed by claude-code"])
    assert check_file(str(f)).status == "LOW"
