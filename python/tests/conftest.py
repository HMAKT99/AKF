"""Keep the coding-agent log readers away from the real home directory.

``akf receipts`` reads every supported agent's local history. Tests must only
see the fixtures they create, never the developer's real Cursor/Codex/... logs.
"""

import pytest


@pytest.fixture(autouse=True)
def _isolated_agent_homes(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("agent-home")
    from akf import agent_logs

    monkeypatch.setattr(agent_logs, "_home", lambda: home)
    for var in ("CODEX_HOME", "GEMINI_CLI_HOME", "QWEN_HOME", "COPILOT_HOME", "CLINE_DIR",
                "CLINE_DATA_DIR", "CLINE_SESSION_DATA_DIR", "OPENCODE_DB", "XDG_DATA_HOME",
                "XDG_CONFIG_HOME", "APPDATA", "DEVIN_PROJECT_DIR", "KIMI_SHARE_DIR",
                "KIMI_CODE_HOME", "IFLOW_HOME", "AUGMENT_CACHE_DIR", "AUGGIE_CODING_AGENT_DIR",
                "CONTINUE_GLOBAL_DIR", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setattr(agent_logs, "_crush_dbs", lambda: [])
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    yield home
