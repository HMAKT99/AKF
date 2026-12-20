"""Readers for coding agents other than Claude Code.

Each fixture follows the on-disk format read from that agent's source code
(see akf/agent_logs.py). conftest.py points every reader at an empty home.
"""

import json
import sqlite3

from akf import agent_logs as al
from akf import receipts as rc


def _runs(agent=None):
    out = []
    for s in al.sessions():
        if agent and s.agent != agent:
            continue
        out += [(s, p) for _, k, p in s.events if k == "run"]
    return out


def _w(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _jl(*objs):
    return "\n".join(json.dumps(o) for o in objs) + "\n"


# --- Codex -----------------------------------------------------------------

def test_codex_current_format(_isolated_agent_homes):
    home = _isolated_agent_homes
    _w(home / ".codex/sessions/2026/12/20/rollout-2026-12-20T10-00-00-abc.jsonl", _jl(
        {"timestamp": "2026-12-20T10:00:00Z", "type": "session_meta",
         "payload": {"id": "s1", "cwd": "/repo/p"}},
        {"timestamp": "2026-12-20T10:00:05Z", "type": "response_item",
         "payload": {"type": "function_call", "name": "exec_command",
                     "arguments": json.dumps({"cmd": "pytest -q | tail -3"}), "call_id": "c1"}},
        {"timestamp": "2026-12-20T10:00:09Z", "type": "response_item",
         "payload": {"type": "function_call_output", "call_id": "c1",
                     "output": "Chunk ID: 7f\nWall time: 4.7 seconds\nProcess exited with code 0\n"
                               "Output:\n2 failed, 40 passed"}},
        {"timestamp": "2026-12-20T10:00:10Z", "type": "response_item",
         "payload": {"type": "function_call", "name": "exec_command",
                     "arguments": json.dumps({"cmd": "npm test"}), "call_id": "c2"}},
        {"timestamp": "2026-12-20T10:00:12Z", "type": "response_item",
         "payload": {"type": "function_call_output", "call_id": "c2",
                     "output": "Process exited with code 1\nOutput:\n1 failing"}},
        {"timestamp": "2026-12-20T10:00:13Z", "type": "response_item",
         "payload": {"type": "custom_tool_call", "name": "apply_patch",
                     "input": "*** Begin Patch\n*** Update File: src/app.py\n@@\n*** End Patch"}},
        {"timestamp": "2026-12-20T10:00:14Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "All tests pass now."}]}},
    ))
    runs = _runs("Codex")
    assert [(p.cmd, p.result) for _, p in runs] == [
        ("pytest -q | tail -3", "fail_masked"), ("npm test", "fail")]
    s = runs[0][0]
    assert s.cwd == "/repo/p"
    assert ("edit", "src/app.py") in [(k, p) for _, k, p in s.events if k == "edit"]
    assert any(k == "claim" for _, k, _ in s.events)


def test_codex_legacy_shell_tool(_isolated_agent_homes):
    home = _isolated_agent_homes
    _w(home / ".codex/sessions/rollout-2025-08-01-old.jsonl", _jl(
        {"id": "s0", "timestamp": "2025-08-01T09:00:00Z", "instructions": ""},
        {"type": "message", "role": "user",
         "content": [{"type": "input_text", "text": "<environment_context><cwd>/old/repo</cwd>"}]},
        {"type": "function_call", "name": "shell", "call_id": "x",
         "arguments": json.dumps({"command": ["bash", "-lc", "cargo test"]})},
        {"type": "function_call_output", "call_id": "x",
         "output": json.dumps({"output": "test result: FAILED. 1 failed",
                               "metadata": {"exit_code": 101}})},
    ))
    (s, p), = _runs("Codex")
    assert p.cmd == "cargo test" and p.result == "fail" and s.cwd == "/old/repo"


# --- Gemini CLI / Qwen Code ---------------------------------------------------

def test_gemini_cli_jsonl_with_rewind(_isolated_agent_homes):
    home = _isolated_agent_homes
    _w(home / ".gemini/tmp/proj/.project_root", "/repo/gem")
    call = lambda cid, cmd, out, status="success": {
        "id": cid, "name": "run_shell_command", "args": {"command": cmd}, "status": status,
        "timestamp": "2026-12-20T10:00:05Z",
        "result": [{"functionResponse": {"id": cid, "name": "run_shell_command",
                                         "response": {"output": out}}}]}
    _w(home / ".gemini/tmp/proj/chats/session-2026-12-20T10-00-abcd1234.jsonl", _jl(
        {"sessionId": "s", "projectHash": "h", "startTime": "2026-12-20T10:00:00Z"},
        {"id": "g1", "timestamp": "2026-12-20T10:00:03Z", "type": "gemini", "content": "",
         "toolCalls": [call("c1", "npm test", "<untrusted_context>\nOutput: 1 failing\n"
                                              "Exit Code: 1\n</untrusted_context>")]},
        {"id": "g2", "timestamp": "2026-12-20T10:00:04Z", "type": "gemini", "content": "",
         "toolCalls": [call("c2", "pytest", "Output: 3 passed")]},
        {"id": "g3", "timestamp": "2026-12-20T10:00:05Z", "type": "gemini", "content": "",
         "toolCalls": [call("c3", "tsc", "Output: ok")]},
        {"$rewindTo": "g3"},
        {"$set": {"lastUpdated": "2026-12-20T10:00:06Z"}},
    ))
    runs = _runs("Gemini CLI")
    assert [(p.cmd, p.result) for _, p in runs] == [("npm test", "fail"), ("pytest", "pass")]
    assert runs[0][0].cwd == "/repo/gem"


def test_qwen_code(_isolated_agent_homes):
    home = _isolated_agent_homes
    _w(home / ".qwen/projects/-repo-q/chats/s1.jsonl", _jl(
        {"type": "assistant", "timestamp": "2026-12-20T10:00:00Z", "cwd": "/repo/q",
         "message": {"role": "model", "parts": [
             {"functionCall": {"id": "f1", "name": "run_shell_command", "args": {"command": "go test ./..."}}}]}},
        {"type": "tool_result", "timestamp": "2026-12-20T10:00:02Z", "cwd": "/repo/q",
         "message": {"role": "user", "parts": [{"functionResponse": {
             "id": "f1", "name": "run_shell_command",
             "response": {"output": "Directory: (root)\nOutput (stdout and stderr combined): FAIL\nExit Code: 1"}}}]}},
    ))
    (s, p), = _runs("Qwen Code")
    assert p.cmd == "go test ./..." and p.result == "fail" and s.cwd == "/repo/q"


# --- Cursor -----------------------------------------------------------------

def _cursor_db(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
    con.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value BLOB)")
    for k, v in rows:
        con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (k, json.dumps(v)))
    con.commit()
    con.close()


def test_cursor_ide(_isolated_agent_homes, monkeypatch):
    import sys
    monkeypatch.setattr(sys, "platform", "darwin")
    user = _isolated_agent_homes / "Library/Application Support/Cursor/User"
    tool = lambda cmd, res: {"name": "run_terminal_cmd", "toolCallId": cmd,
                             "params": json.dumps({"command": cmd}), "result": json.dumps(res)}
    _cursor_db(user / "globalStorage/state.vscdb", [
        ("composerData:c1", {"createdAt": 1766224800000,
                             "fullConversationHeadersOnly": [{"bubbleId": "b1"}, {"bubbleId": "b2"}, {"bubbleId": "b3"}]}),
        ("bubbleId:c1:b1", {"type": 2, "createdAt": "2026-12-20T10:00:01Z",
                            "toolFormerData": tool("npm run build", {"output": "Build failed", "exitCodeV2": 1})}),
        ("bubbleId:c1:b2", {"type": 2, "createdAt": "2026-12-20T10:00:02Z",
                            "toolFormerData": tool("npm test 2>&1 | tail", {"output": "2 failed", "exitCodeV2": 0,
                                                   "resultingWorkingDirectory": "/repo/cur"})}),
        ("bubbleId:c1:b3", {"type": 2, "createdAt": "2026-12-20T10:00:03Z",
                            "toolFormerData": tool("npm test", {"rejected": True})}),
    ])
    runs = _runs("Cursor")
    assert [(p.cmd, p.result) for _, p in runs] == [
        ("npm run build", "fail"), ("npm test 2>&1 | tail", "fail_masked")]
    assert runs[0][0].cwd == "/repo/cur"


# --- Copilot ----------------------------------------------------------------

def test_copilot_vscode_mutation_log(_isolated_agent_homes, monkeypatch):
    import sys
    monkeypatch.setattr(sys, "platform", "darwin")
    ws = _isolated_agent_homes / "Library/Application Support/Code/User/workspaceStorage/w1"
    _w(ws / "workspace.json", json.dumps({"folder": "file:///repo/vs"}))
    term = {"kind": "toolInvocationSerialized", "toolId": "run_in_terminal", "toolCallId": "t1",
            "toolSpecificData": {"kind": "terminal", "commandLine": {"original": "npm test"},
                                 "terminalCommandOutput": {"text": "1 failing"},
                                 "terminalCommandState": {"exitCode": 1}}}
    _w(ws / "chatSessions/s1.jsonl", _jl(
        {"kind": 0, "v": {"requests": []}},
        {"kind": 2, "k": ["requests"], "v": [{"requestId": "r1", "timestamp": 1766224800000, "response": []}]},
        {"kind": 2, "k": ["requests", 0, "response"], "v": [term, {"value": "Done."}]},
    ))
    (s, p), = _runs("Copilot")
    assert p.cmd == "npm test" and p.result == "fail" and s.cwd == "/repo/vs"


def test_copilot_cli(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".copilot/session-state/s1/events.jsonl", _jl(
        {"type": "session.start", "timestamp": "2026-12-20T10:00:00Z",
         "data": {"context": {"cwd": "/repo/cli"}}},
        {"type": "tool.execution_start", "timestamp": "2026-12-20T10:00:01Z",
         "data": {"toolCallId": "t", "toolName": "bash", "arguments": {"command": "pytest"}}},
        {"type": "tool.execution_complete", "timestamp": "2026-12-20T10:00:03Z",
         "data": {"toolCallId": "t", "success": False,
                  "result": {"content": "1 failed\n<exited with exit code 1>"}}},
    ))
    (s, p), = _runs("Copilot CLI")
    assert p.result == "fail" and s.cwd == "/repo/cli"


# --- Cline / Roo Code ---------------------------------------------------------

def test_cline_sdk_session(_isolated_agent_homes):
    d = _isolated_agent_homes / ".cline/data/sessions/s1"
    _w(d / "s1.json", json.dumps({"cwd": "/repo/cline"}))
    _w(d / "s1.messages.json", json.dumps({"messages": [
        {"role": "assistant", "ts": 1766224800000, "content": [
            {"type": "tool_use", "id": "u1", "name": "run_commands", "input": {"commands": ["npm test"]}}]},
        {"role": "user", "ts": 1766224804000, "content": [
            {"type": "tool_result", "tool_use_id": "u1", "content": [
                {"query": "npm test", "result": "[Command exited with code 1]\nFAIL",
                 "error": "Command exited with code 1", "success": False}]}]},
    ]}))
    (s, p), = _runs("Cline")
    assert p.cmd == "npm test" and p.result == "fail" and s.cwd == "/repo/cline"


def test_roo_code_task(_isolated_agent_homes, monkeypatch):
    import sys
    monkeypatch.setattr(sys, "platform", "darwin")
    ext = _isolated_agent_homes / "Library/Application Support/Code/User/globalStorage/rooveterinaryinc.roo-cline"
    _w(ext / "tasks/_index.json", json.dumps([{"id": "1766224800000", "workspace": "/repo/roo"}]))
    _w(ext / "tasks/1766224800000/api_conversation_history.json", json.dumps([
        {"role": "assistant", "ts": 1766224800000, "content": [
            {"type": "tool_use", "id": "u", "name": "execute_command", "input": {"command": "pytest | tail -5"}}]},
        {"role": "user", "ts": 1766224801000, "content": [
            {"type": "tool_result", "tool_use_id": "u",
             "content": "Command executed in terminal within working directory '/repo/roo'.\n"
                        "Exit code: 0\nOutput:\n3 failed, 1 passed"}]},
    ]))
    (s, p), = _runs("Roo Code")
    assert p.result == "fail_masked" and s.cwd == "/repo/roo"


# --- OpenCode / Goose ---------------------------------------------------------

def test_opencode_v1_db(_isolated_agent_homes):
    root = _isolated_agent_homes / ".local/share/opencode"
    root.mkdir(parents=True)
    con = sqlite3.connect(root / "opencode.db")
    con.execute("CREATE TABLE session (id TEXT, project_id TEXT, directory TEXT)")
    con.execute("CREATE TABLE message (id TEXT, session_id TEXT, data TEXT)")
    con.execute("CREATE TABLE part (id TEXT, message_id TEXT, session_id TEXT, data TEXT)")
    con.execute("INSERT INTO session VALUES ('s', 'p', '/repo/oc')")
    con.execute("INSERT INTO message VALUES ('m', 's', ?)",
                (json.dumps({"role": "assistant", "time": {"created": 1766224800000}}),))
    con.execute("INSERT INTO part VALUES ('p1', 'm', 's', ?)", (json.dumps(
        {"type": "tool", "callID": "c", "tool": "bash",
         "state": {"status": "completed", "input": {"command": "npm test"}, "output": "1 failing",
                   "metadata": {"exit": 1}, "time": {"start": 1766224801000}}}),))
    con.commit()
    con.close()
    (s, p), = _runs("OpenCode")
    assert p.result == "fail" and s.cwd == "/repo/oc"


def test_goose_db(_isolated_agent_homes):
    d = _isolated_agent_homes / ".local/share/goose/sessions"
    d.mkdir(parents=True)
    con = sqlite3.connect(d / "sessions.db")
    con.execute("CREATE TABLE sessions (id TEXT, working_dir TEXT)")
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, "
                "content_json TEXT, created_timestamp INTEGER)")
    con.execute("INSERT INTO sessions VALUES ('s', '/repo/goose')")
    con.execute("INSERT INTO messages (session_id, role, content_json, created_timestamp) VALUES (?,?,?,?)",
                ("s", "assistant", json.dumps([{"type": "toolRequest", "id": "c", "toolCall": {
                    "status": "success", "value": {"name": "developer__shell",
                                                   "arguments": {"command": "cargo test"}}}}]), 1766224800))
    con.execute("INSERT INTO messages (session_id, role, content_json, created_timestamp) VALUES (?,?,?,?)",
                ("s", "user", json.dumps([{"type": "toolResponse", "id": "c", "toolResult": {
                    "status": "success", "value": {"content": [{"type": "text",
                                                                "text": "failed\nCommand exited with code 101"}],
                                                   "isError": True}}}]), 1766224802))
    con.commit()
    con.close()
    (s, p), = _runs("Goose")
    assert p.result == "fail" and s.cwd == "/repo/goose"


# --- Robustness and the merged audit -----------------------------------------

def test_broken_files_never_break_the_audit(_isolated_agent_homes):
    home = _isolated_agent_homes
    _w(home / ".codex/sessions/2026/01/01/rollout-bad.jsonl", "{not json\n[1,2]\n")
    _w(home / ".gemini/tmp/x/chats/session-bad.json", "{")
    _w(home / ".local/share/opencode/opencode.db", "not a database")
    assert _runs() == []


def test_audit_repo_and_all_include_other_agents(_isolated_agent_homes, tmp_path, monkeypatch):
    repo = tmp_path / "myrepo"
    repo.mkdir()
    monkeypatch.setattr(rc, "claude_projects_dir", lambda: tmp_path / "no-claude")
    monkeypatch.setattr(rc, "default_log_dir", lambda root: tmp_path / "no-claude" / "x")
    _w(_isolated_agent_homes / ".codex/sessions/2026/12/20/rollout-a.jsonl", _jl(
        {"timestamp": "2026-12-20T10:00:00Z", "type": "session_meta", "payload": {"cwd": str(repo / "sub")}},
        {"timestamp": "2026-12-20T10:00:01Z", "type": "response_item",
         "payload": {"type": "function_call", "name": "exec_command",
                     "arguments": json.dumps({"cmd": "pytest | tail"}), "call_id": "a"}},
        {"timestamp": "2026-12-20T10:00:02Z", "type": "response_item",
         "payload": {"type": "function_call_output", "call_id": "a",
                     "output": "Process exited with code 0\nOutput:\n1 failed"}},
    ))
    r = rc.audit_repo(str(repo))
    assert (r.runs, r.masked, len(r.printed_failures_exit_0), r.agents) == (1, 1, 1, {"Codex": 1})
    assert rc.agents_label(r) == "Codex"
    merged, projects = rc.audit_all()
    assert merged.runs == 1 and projects == 1


# --- Live hooks from each agent ------------------------------------------------

def test_hook_payloads_from_each_agent(tmp_path):
    n = al.normalize_hook
    assert n({"tool_name": "Bash", "tool_input": {"command": "pytest"},
              "tool_response": {"stdout": "ok", "stderr": ""}}).exit_code == 0
    assert n({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
              "tool_input": {"command": "pytest"}, "error": "Exit code 2"}).exit_code == 2
    cur = n({"hook_event_name": "postToolUse", "tool_name": "Shell", "workspace_roots": ["/w"],
             "tool_input": {"command": "npm test"}, "tool_output": {"exitCode": 1, "output": "x"}})
    assert (cur.agent, cur.exit_code, cur.cwd) == ("cursor", 1, "/w")
    gem = n({"hook_event_name": "AfterTool", "tool_name": "run_shell_command",
             "tool_input": {"command": "npm test"},
             "tool_response": {"llmContent": "Output: x\nExit Code: 3", "error": None}})
    assert (gem.agent, gem.exit_code) == ("gemini-cli", 3)
    rollout = _w(tmp_path / "r.jsonl", _jl(
        {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "k",
                                              "output": "Process exited with code 4\nOutput:\nboom"}}))
    cx = n({"hook_event_name": "PostToolUse", "tool_name": "Bash", "turn_id": "t",
            "tool_input": {"command": "pytest"}, "tool_response": "boom",
            "transcript_path": str(rollout), "tool_use_id": "k"})
    assert (cx.agent, cx.exit_code) == ("codex", 4)
    cl = n({"hookName": "PostToolUse", "taskId": "t", "workspaceRoots": ["/c"],
            "postToolUse": {"toolName": "run_commands", "parameters": {"commands": ["npm test"]},
                            "result": "[Command exited with code 1]", "success": False}})
    assert (cl.agent, cl.exit_code, cl.cwd) == ("cline", 1, "/c")
    cp = n({"toolName": "bash", "toolArgs": json.dumps({"command": "pytest"}),
            "toolResult": {"resultType": "failure", "textResultForLlm": "x\n<exited with exit code 1>"}})
    assert (cp.agent, cp.exit_code) == ("copilot", 1)
    assert n({"tool_name": "Edit", "tool_input": {"file_path": "a"}}) is None


def test_install_adds_cursor_and_gemini_hooks_when_present(_isolated_agent_homes, tmp_path):
    import subprocess
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".cursor").mkdir()
    (_isolated_agent_homes / ".gemini").mkdir()
    msgs = rc.install(str(repo))
    assert any(m.startswith("cursor") and "(added)" in m for m in msgs)
    assert any(m.startswith("gemini") and "(added)" in m for m in msgs)
    cur = json.loads((repo / ".cursor/hooks.json").read_text())
    assert cur["hooks"]["postToolUse"] == [{"command": rc.HOOK_COMMAND}]
    gem = json.loads((repo / ".gemini/settings.json").read_text())
    assert gem["hooks"]["AfterTool"][0]["matcher"] == "run_shell_command"
    again = rc.install(str(repo))  # idempotent
    assert any("cursor" in m and "already installed" in m for m in again)


def test_install_skips_agents_that_are_absent(tmp_path):
    import subprocess
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    msgs = rc.install(str(repo))
    assert not any(m.startswith(("cursor", "gemini")) for m in msgs)
    assert not (repo / ".cursor").exists()


# --- Antigravity, Kiro, TRAE CLI, Qoder, CodeBuddy ------------------------------

def test_antigravity_brain_transcript(_isolated_agent_homes):
    root = _isolated_agent_homes / ".gemini/antigravity"
    t = root / "brain/conv1/.system_generated/logs/transcript.jsonl"
    _w(t, _jl(
        {"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "run tests",
         "created_at": "2026-12-20T10:00:00Z"},
        {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-20T10:00:01Z",
         "tool_calls": [{"name": "run_command", "args": {"CommandLine": "npm test", "Cwd": "/repo/ag"}}]},
        {"step_index": 3, "source": "MODEL", "type": "GENERIC", "created_at": "2026-12-20T10:00:04Z",
         "content": "Command exited with code 1.\n\nCommand output:\n1 failing"},
        {"step_index": 4, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-20T10:00:05Z",
         "tool_calls": [{"name": "run_command", "args": {"CommandLine": "npm test | tail -5"}}]},
        {"step_index": 5, "source": "MODEL", "type": "GENERIC", "created_at": "2026-12-20T10:00:07Z",
         "content": "Command exited with code 0.\n\nCommand output:\n2 failed"},
    ))
    runs = _runs("Antigravity")
    assert [(p.cmd, p.result) for _, p in runs] == [("npm test", "fail"), ("npm test | tail -5", "fail_masked")]
    assert runs[0][0].cwd == "/repo/ag"


def test_kiro_v2_session(_isolated_agent_homes):
    d = _isolated_agent_homes / ".kiro/sessions/h1/sess_1"
    _w(d / "session.json", json.dumps({"workspacePaths": ["/repo/kiro"]}))
    _w(d / "messages.jsonl", _jl(
        {"id": "1", "timestamp": "2026-12-20T10:00:00Z",
         "payload": {"type": "tool_call", "toolName": "executeBash", "toolCallId": "k1",
                     "input": {"command": "cargo test"}}},
        {"id": "2", "timestamp": "2026-12-20T10:00:03Z",
         "payload": {"type": "tool_result", "toolCallId": "k1",
                     "content": '{"exit_status": "101", "stdout": "test failed"}'}},
    ))
    (s, p), = _runs("Kiro")
    assert p.result == "fail" and s.cwd == "/repo/kiro"


def test_trae_cli_codex_format(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".trae/cli/sessions/2026/12/20/a.jsonl", _jl(
        {"timestamp": "2026-12-20T10:00:00Z", "type": "session_meta", "payload": {"cwd": "/repo/trae"}},
        {"timestamp": "2026-12-20T10:00:01Z", "type": "history_mutation", "payload": {"items": [
            {"type": "custom_tool_call", "name": "exec", "call_id": "x", "input": json.dumps({"cmd": "go test ./..."})},
            {"type": "custom_tool_call_output", "call_id": "x", "output": "Exit code: 1\nOutput:\nFAIL"}]}},
    ))
    (s, p), = _runs("TRAE CLI")
    assert (p.cmd, p.result, s.cwd) == ("go test ./...", "fail", "/repo/trae")


def test_qoder_uses_claude_format(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".qoder/projects/-repo-q/s.jsonl", _jl(
        {"type": "assistant", "timestamp": "2026-12-20T10:00:00Z", "cwd": "/repo/q",
         "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash",
                                  "input": {"command": "pytest | tail -2"}}]}},
        {"type": "user", "timestamp": "2026-12-20T10:00:02Z",
         "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "1 failed"}]}},
    ))
    (s, p), = _runs("Qoder")
    assert p.result == "fail_masked" and s.cwd == "/repo/q"


def test_codebuddy_items(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".codebuddy/projects/p/s.jsonl", _jl(
        {"id": "c1", "type": "function_call", "name": "Bash", "callId": "call-1", "cwd": "/repo/cb",
         "arguments": json.dumps({"command": "make test"}), "timestamp": 1766224800000},
        {"type": "function_call_result", "callId": "call-1", "output": "ok",
         "providerData": {"toolResult": {"exitCode": 2}}, "timestamp": 1766224801000},
    ))
    (s, p), = _runs("CodeBuddy")
    assert (p.result, s.cwd) == ("fail", "/repo/cb")


def test_hooks_antigravity_and_codebuddy():
    n = al.normalize_hook
    ag = n({"hookEventName": "PostToolUse", "conversationId": "c", "workspacePaths": ["/w"],
            "toolCall": {"id": "1", "name": "run_command", "args": {"CommandLine": "npm test"}},
            "result": "Command exited with code 1.\n\nCommand output:\nfail"})
    assert (ag.agent, ag.cmd, ag.exit_code, ag.cwd) == ("antigravity", "npm test", 1, "/w")
    cb = n({"hook_event_name": "PostToolUse", "tool_name": "execute_command", "cwd": "/c",
            "tool_input": {"command": "pytest"}, "tool_response": {"exitCode": 0, "stdout": "ok", "stderr": ""}})
    assert (cb.agent, cb.exit_code) == ("codebuddy", 0)


# --- Kimi CLI, Kimi Code, iFlow, Crush, Zed --------------------------------------

def test_kimi_cli_context(_isolated_agent_homes):
    import hashlib
    h = _isolated_agent_homes / ".kimi"
    _w(h / "kimi.json", json.dumps({"work_dirs": [{"path": "/repo/kimi", "kaos": "local"}]}))
    md5 = hashlib.md5(b"/repo/kimi").hexdigest()
    _w(h / f"sessions/{md5}/s1/context.jsonl", _jl(
        {"role": "_system_prompt", "content": "x"},
        {"role": "assistant", "content": [{"type": "text", "text": "running"}],
         "tool_calls": [{"type": "function", "id": "a", "function": {"name": "Shell", "arguments": json.dumps({"command": "pytest"})}}]},
        {"role": "tool", "tool_call_id": "a", "content": [
            {"type": "text", "text": "<system>ERROR: Command failed with exit code: 1.</system>"},
            {"type": "text", "text": "1 failed"}]},
        {"role": "assistant", "tool_calls": [{"type": "function", "id": "b", "function": {"name": "Shell", "arguments": json.dumps({"command": "pytest -x"})}}]},
        {"role": "tool", "tool_call_id": "b", "content": [{"type": "text", "text": "3 passed"}]},
    ))
    runs = _runs("Kimi CLI")
    assert [p.result for _, p in runs] == ["fail", "pass"] and runs[0][0].cwd == "/repo/kimi"


def test_kimi_code_wire(_isolated_agent_homes):
    root = _isolated_agent_homes / ".kimi-code"
    sd = root / "sessions/wd_repo_abc/s1"
    _w(root / "session_index.jsonl", _jl({"sessionId": "s1", "sessionDir": str(sd), "workDir": "/repo/kc"}))
    _w(sd / "agents/main/wire.jsonl", _jl(
        {"type": "context.append_message", "time": 1766224800000, "message": {
            "role": "assistant", "content": "", "toolCalls": [{"id": "t", "name": "Bash", "arguments": json.dumps({"command": "npm test"})}]}},
        {"type": "context.append_message", "time": 1766224801000, "message": {
            "role": "tool", "toolCallId": "t", "isError": True,
            "content": [{"type": "text", "text": "<system>ERROR: Command failed with exit code: 2.</system>"}]}},
    ))
    (s, p), = _runs("Kimi Code")
    assert (p.result, s.cwd) == ("fail", "/repo/kc")


def test_iflow_session(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".iflow/projects/-repo-if/s.jsonl", _jl(
        {"type": "assistant", "timestamp": "2026-12-20T10:00:00Z", "cwd": "/repo/if", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "c", "name": "run_shell_command", "input": {"command": "go test ./... | tail -3"}}]}},
        {"type": "user", "timestamp": "2026-12-20T10:00:02Z", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c", "content": {"callId": "c", "responseParts": {"functionResponse": {
                "id": "c", "name": "run_shell_command", "response": {"output":
                    "Command: go test ./... | tail -3\nDirectory: (root)\nStdout: --- FAIL: TestX\nFAIL\nStderr: (empty)\nError: (none)\nExit Code: 0"}}}}}]}},
    ))
    (s, p), = _runs("iFlow CLI")
    assert (p.result, s.cwd) == ("fail_masked", "/repo/if")


def test_crush_project_db(_isolated_agent_homes, monkeypatch):
    import sqlite3
    proj = _isolated_agent_homes / "proj"
    db = proj / ".crush/crush.db"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE messages (id TEXT, session_id TEXT, role TEXT, parts TEXT, created_at INTEGER)")
    con.execute("INSERT INTO messages VALUES ('1','s','assistant',?,1766224800)", (json.dumps([
        {"type": "tool_call", "data": {"id": "b1", "name": "bash", "input": json.dumps({"command": "cargo test"})}}]),))
    con.execute("INSERT INTO messages VALUES ('2','s','tool',?,1766224803)", (json.dumps([
        {"type": "tool_result", "data": {"tool_call_id": "b1", "name": "bash", "is_error": False,
                                         "content": "test result: FAILED\n\nExit code 101\n\n<cwd>/p</cwd>"}}]),))
    con.commit(); con.close()
    monkeypatch.setattr(al, "_crush_dbs", lambda: [(db, str(proj))])
    (s, p), = _runs("Crush")
    assert (p.cmd, p.result, s.cwd) == ("cargo test", "fail", str(proj))


def test_zed_threads_db(_isolated_agent_homes, monkeypatch):
    import sqlite3
    d = _isolated_agent_homes / "zed"
    (d / "threads").mkdir(parents=True)
    thread = {"version": "0.3.0", "messages": [{"Agent": {
        "content": [{"ToolUse": {"id": "u1", "name": "terminal", "input": {"command": "pytest", "cd": "."}}},
                    {"ToolUse": {"id": "u2", "name": "terminal", "input": {"command": "pytest | tail -1"}}}],
        "tool_results": {
            "u1": {"tool_use_id": "u1", "tool_name": "terminal", "is_error": False,
                   "content": {"Text": 'Command "pytest" failed with exit code 1.\n\n```\n1 failed\n```'}},
            "u2": {"tool_use_id": "u2", "tool_name": "terminal", "is_error": False,
                   "content": {"Text": "```\n1 failed\n```"}}}}}]}
    con = sqlite3.connect(d / "threads/threads.db")
    con.execute("CREATE TABLE threads (id TEXT, updated_at TEXT, data_type TEXT, data BLOB, folder_paths TEXT)")
    con.execute("INSERT INTO threads VALUES ('t','2026-12-20T10:00:00Z','json',?, '/repo/zed')",
                (json.dumps(thread).encode(),))
    con.commit(); con.close()
    monkeypatch.setattr(al, "_zed_data_dirs", lambda: [d])
    runs = _runs("Zed")
    assert [p.result for _, p in runs] == ["fail", "fail_masked"] and runs[0][0].cwd == "/repo/zed"


def test_hooks_kimi_and_crush():
    n = al.normalize_hook
    k = n({"hook_event_name": "PostToolUse", "session_id": "s", "cwd": "/k", "tool_name": "Shell",
           "tool_input": {"command": "pytest"}, "tool_call_id": "x",
           "tool_output": "ToolError(message='Command failed with exit code: 1.', output='1 failed')"})
    assert (k.agent, k.exit_code) == ("kimi-cli", 1)
    c = n({"event": "PostToolUse", "hook_event_name": "PostToolUse", "cwd": "/c", "tool_name": "bash",
           "tool_input": {"command": "go test"}, "tool_response": "ok"})
    assert (c.agent, c.exit_code) == ("crush", 0)


# --- Factory Droid, Auggie, Continue, Amp ----------------------------------------

def test_droid_session(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".factory/sessions/-repo-d/u.jsonl", _jl(
        {"type": "session_start", "id": "u", "cwd": "/repo/d"},
        {"type": "message", "id": "m1", "timestamp": "2026-12-20T10:00:00Z", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "Execute", "input": {"command": "npm test"}}]}},
        {"type": "message", "id": "m2", "timestamp": "2026-12-20T10:00:03Z", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "FAIL a.test.ts\n\n[Process exited with code 1]"}]}},
    ))
    (s, p), = _runs("Factory Droid")
    assert (p.result, s.cwd) == ("fail", "/repo/d")


def test_auggie_v2_session(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".augment/sessions-v2/--repo-a--/u.jsonl", _jl(
        {"type": "session", "version": 3, "id": "u", "timestamp": "2026-12-20T10:00:00Z", "cwd": "/repo/a"},
        {"type": "message", "timestamp": "2026-12-20T10:00:01Z", "message": {"role": "assistant", "content": [
            {"type": "toolCall", "id": "c1", "name": "bash", "arguments": {"command": "pytest | tail -1"}}]}},
        {"type": "message", "message": {"role": "toolResult", "toolCallId": "c1", "toolName": "bash",
                                        "content": [{"type": "text", "text": "1 failed"}], "isError": False,
                                        "timestamp": 1766224802000}},
    ))
    (s, p), = _runs("Auggie")
    assert (p.result, s.cwd) == ("fail_masked", "/repo/a")


def test_continue_session(_isolated_agent_homes):
    base = _isolated_agent_homes / ".continue/sessions"
    _w(base / "sessions.json", json.dumps([{"sessionId": "s1", "dateCreated": "1766224800000", "workspaceDirectory": "/repo/c"}]))
    _w(base / "s1.json", json.dumps({"sessionId": "s1", "workspaceDirectory": "/repo/c", "history": [
        {"message": {"role": "assistant", "content": ""}, "toolCallStates": [
            {"toolCallId": "x", "status": "done", "toolCall": {"function": {"name": "run_terminal_command",
                                                                            "arguments": json.dumps({"command": "npm test"})}},
             "output": [{"name": "Terminal", "content": "1 failing", "status": "Command failed with exit code 1"}]}]}]}))
    (s, p), = _runs("Continue")
    assert (p.result, s.cwd) == ("fail", "/repo/c")


def test_amp_legacy_thread(_isolated_agent_homes):
    _w(_isolated_agent_homes / ".local/share/amp/threads/T-1.json", json.dumps({
        "v": 1, "id": "T-1", "created": 1766224800000,
        "env": {"initial": {"trees": [{"displayName": "r", "uri": "file:///repo/amp"}]}},
        "messages": [
            {"role": "assistant", "content": [{"type": "tool_use", "id": "b", "name": "Bash", "input": {"cmd": "npm test"}}]},
            {"role": "user", "content": [{"type": "tool_result", "toolUseID": "b",
                                          "run": {"status": "done", "result": {"output": "x", "exitCode": 1}}}]}]}))
    (s, p), = _runs("Amp")
    assert (p.result, s.cwd) == ("fail", "/repo/amp")


def test_hooks_droid_and_auggie():
    n = al.normalize_hook
    d = n({"hook_event_name": "PostToolUse", "session_id": "s", "cwd": "/d", "tool_name": "Execute",
           "tool_input": {"command": "npm test"}, "tool_response": "boom\n\n[Process exited with code 2]"})
    assert (d.agent, d.exit_code) == ("droid", 2)
    a = n({"hook_event_name": "PostToolUse", "conversation_id": "c", "cwd": "/a", "tool_name": "bash",
           "tool_input": {"command": "pytest"}, "tool_output": "ok", "tool_is_error": False})
    assert (a.agent, a.exit_code) == ("auggie", 0)
