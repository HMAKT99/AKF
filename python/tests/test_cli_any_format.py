"""Read-only CLI commands work on any stamped file, and never print a traceback."""

import json

import pytest
from click.testing import CliRunner

from akf.cli import main
from akf.stamp import stamp_file

READ_ONLY = ["inspect", "trust", "provenance", "security", "explain", "freshness"]
AKF_ONLY = ["hash", "calibrate"]


def _stamped(tmp_path, name, body):
    f = tmp_path / name
    f.write_text(body)
    stamp_file(str(f), agent="t", evidence=["2/2 tests passed"])
    return f


@pytest.fixture
def files(tmp_path):
    return {
        "md": _stamped(tmp_path, "notes.md", "# Notes\n\nText.\n"),
        "json": _stamped(tmp_path, "data.json", json.dumps({"a": 1})),
        "py": _stamped(tmp_path, "app.py", "x = 1\n"),
        "csv": _stamped(tmp_path, "rows.csv", "a,b\n1,2\n"),
    }


@pytest.mark.parametrize("cmd", READ_ONLY)
@pytest.mark.parametrize("kind", ["md", "json", "py", "csv"])
def test_read_only_commands_accept_stamped_files(files, cmd, kind):
    result = CliRunner().invoke(main, [cmd, str(files[kind])])
    assert result.exit_code == 0, result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


@pytest.mark.parametrize("cmd", READ_ONLY)
def test_unstamped_file_is_a_clean_error(tmp_path, cmd):
    f = tmp_path / "plain.md"
    f.write_text("# nothing\n")
    result = CliRunner().invoke(main, [cmd, str(f)])
    assert result.exit_code == 1
    assert "No AKF metadata found" in result.output
    assert "akf stamp" in result.output
    assert not isinstance(result.exception, (ValueError, TypeError, UnicodeDecodeError))


@pytest.mark.parametrize("cmd", AKF_ONLY)
def test_akf_only_commands_explain_themselves(files, cmd):
    result = CliRunner().invoke(main, [cmd, str(files["md"])])
    assert result.exit_code != 0
    assert "works on .akf files" in result.output or "unreadable" in result.output
    assert "Traceback" not in result.output


def test_binary_file_without_metadata_is_clean(tmp_path):
    f = tmp_path / "blob.bin"
    f.write_bytes(bytes(range(256)))
    for cmd in READ_ONLY:
        result = CliRunner().invoke(main, [cmd, str(f)])
        assert result.exit_code == 1, (cmd, result.output)
        assert not isinstance(result.exception, UnicodeDecodeError)


# --- akf embed writes a complete unit and keeps an existing stamp -------------

from akf import universal
from akf.check import check_file
from akf.models import AKF


def test_embed_fresh_file_is_valid_akf(tmp_path):
    f = tmp_path / "notes.md"
    f.write_text("# n\n")
    r = CliRunner().invoke(main, ["embed", str(f), "-c", "A claim", "-t", "0.8", "--agent", "a"])
    assert r.exit_code == 0, r.output
    AKF(**universal.extract(str(f)))            # parses: has v, id, at
    assert check_file(str(f)).status != "INVALID"


def test_embed_into_stamped_file_keeps_stamp(tmp_path):
    f = _stamped(tmp_path, "notes.md", "# n\n")
    before = universal.extract(str(f))
    r = CliRunner().invoke(main, ["embed", str(f), "-c", "Extra", "-t", "0.8", "--ai"])
    assert r.exit_code == 0, r.output
    after = universal.extract(str(f))
    assert len(after["claims"]) == len(before["claims"]) + 1
    assert after["claims"][0]["evidence"] == before["claims"][0]["evidence"]
    assert after.get("id") == before.get("id")
    assert check_file(str(f)).status != "INVALID"


def test_embed_api_with_claims_only_is_valid(tmp_path):
    f = tmp_path / "data.md"
    f.write_text("x\n")
    universal.embed(str(f), claims=[{"c": "API claim", "t": 0.9}])
    AKF(**universal.extract(str(f)))


def test_check_missing_file_is_not_invalid(tmp_path):
    r = check_file(str(tmp_path / "nope.md"))
    assert (r.status, r.reason, r.exit_code) == ("UNSTAMPED", "file_not_found", 2)
