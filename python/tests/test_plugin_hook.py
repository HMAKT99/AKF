"""The Claude Code plugin's hook script, run as Claude Code runs it."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "akf"
SCRIPT = PLUGIN / "scripts" / "receipt.sh"

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not SCRIPT.exists(),
                                reason="needs bash and the repository checkout")


def _hook(cwd, path):
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(cwd),
               "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": "1 passed"}}
    return subprocess.run(["/bin/bash", str(SCRIPT)], cwd=cwd, input=json.dumps(payload), text=True,
                          capture_output=True, env={**os.environ, "PATH": str(path)})


def test_never_runs_code_from_the_project_folder(tmp_path):
    """Without `akf` on PATH the hook does nothing, even if the project has an akf package."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("python3", "python"):
        (bin_dir / name).symlink_to(sys.executable)
    project = tmp_path / "project"
    (project / "akf").mkdir(parents=True)
    (project / "akf" / "__init__.py").write_text("")
    (project / "akf" / "__main__.py").write_text("open('ran', 'w').close()\n")
    result = _hook(project, bin_dir)
    assert result.returncode == 0 and result.stdout == ""
    assert not (project / "ran").exists()


def test_passes_the_event_to_the_akf_command(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    akf = bin_dir / "akf"
    akf.write_text('#!/bin/bash\necho "$@"\nexit 3\n')
    akf.chmod(0o755)
    result = _hook(tmp_path, bin_dir)
    assert result.stdout == "hook receipt\n" and result.returncode == 0


def test_skill_does_not_tell_the_agent_to_install_packages():
    text = (PLUGIN / "skills" / "akf" / "SKILL.md").read_text(encoding="utf-8")
    assert "pip install" not in text and "pipx install" not in text
