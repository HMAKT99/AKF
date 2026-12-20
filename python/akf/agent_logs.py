"""Read local session logs from coding agents other than Claude Code.

``akf receipts`` audits what a coding agent claimed against what it actually
ran. Claude Code's logs are read in :mod:`akf.receipts`; this module adds a
reader per agent that keeps its own local history. Every reader turns one
session into the same ordered events the audit already understands:

    (ts, "run",   Run)          a verification command, judged on exit code + output
    (ts, "edit",  path)         a file the agent changed
    (ts, "claim", (kind, text)) a "tests pass"-style claim in the agent's prose

Readers are read-only, local and standard library only. A reader that finds
nothing, or hits a file it can't parse, yields nothing: a format change in one
agent never breaks the audit for the others.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple


@dataclass
class Session:
    agent: str
    path: str
    cwd: str = ""
    events: list = field(default_factory=list)
    first: str = ""
    last: str = ""


class _Builder:
    """Collects one session's events and its time span."""

    def __init__(self) -> None:
        self.events: list = []
        self.first = ""
        self.last = ""

    def seen(self, ts: str) -> None:
        if ts:
            self.first = self.first or ts
            if ts > self.last:
                self.last = ts

    def text(self, ts: str, text: str) -> None:
        from .receipts import find_claims

        for kind, snip in find_claims(text or ""):
            self.events.append((ts, "claim", (kind, snip)))

    def edit(self, ts: str, path: str) -> None:
        if path:
            self.events.append((ts, "edit", path))

    def run(self, ts: str, cmd: str, exit_code: Optional[int], output: str,
            call_id: str = "") -> None:
        """Record a shell command; non-verification commands are ignored.

        ``exit_code`` None means the agent's log did not keep one: the run is
        counted (and its masking judged from the command) but its result stays
        unknown unless the output alone shows a failure.
        """
        from .receipts import Run, detect_run, judge_output

        cmd = (cmd or "").strip()
        shape = detect_run(cmd)
        if not shape:
            return
        run = Run(ts, cmd, shape, id=call_id or "")
        if exit_code is None:
            # No exit code in the log. A masked command (``| tail``) exits with
            # the last stage's status, effectively 0, so its output can still be
            # judged; for anything else the result stays unknown.
            if shape.masked:
                run.result, run.fail_line = judge_output(0, True, output or "")
        else:
            run.result, run.fail_line = judge_output(int(exit_code), shape.masked, output or "")
        self.events.append((ts, "run", run))

    def done(self, agent: str, path, cwd: str) -> Session:
        return Session(agent, str(path), cwd or "", self.events, self.first, self.last)


def _home() -> Path:
    return Path.home()


def _iso(value) -> str:
    """Normalise epoch seconds/ms or an ISO string to an ISO-8601 string."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        from datetime import datetime, timezone

        secs = value / 1000.0 if value > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(secs, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return ""
    return str(value)


def _jsonl(path: Path) -> Iterator[dict]:
    try:
        with open(path, errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _json(path: Path):
    try:
        with open(path, errors="replace") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# Registry: agent name -> function yielding Session objects. Readers are added
# below; each one is wrapped so a crash in one agent's reader is contained.
READERS: Dict[str, Callable[[], Iterable[Session]]] = {}


def reader(name: str):
    def wrap(fn: Callable[[], Iterable[Session]]):
        READERS[name] = fn
        return fn
    return wrap


def sessions(agents: Optional[List[str]] = None) -> Iterator[Session]:
    """Every readable session from every supported agent (except Claude Code)."""
    for name, fn in READERS.items():
        if agents and name not in agents:
            continue
        try:
            for s in fn():
                if s.events or s.first:
                    yield s
        except Exception:  # a broken reader must never break the audit
            continue


def _env_home(var: str, default: str) -> Path:
    v = os.environ.get(var)
    return Path(v).expanduser() if v else _home() / default


_EXIT_RXES = (
    re.compile(r"Process exited with code (-?\d+)"),
    re.compile(r"^Exit code: (-?\d+)", re.M),
    re.compile(r"^Exit Code: (-?\d+)", re.M),
)


def _exit_in(text: str) -> Optional[int]:
    for rx in _EXIT_RXES:
        m = rx.search(text or "")
        if m:
            return int(m.group(1))
    return None


_PATCH_PATHS = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)


def _patch_paths(patch: str) -> List[str]:
    return [(a or b).strip() for a, b in _PATCH_PATHS.findall(patch or "")]


# ---------------------------------------------------------------------------
# OpenAI Codex (CLI and IDE extension): $CODEX_HOME/sessions/**/rollout-*.jsonl
# ---------------------------------------------------------------------------

def _codex_cmd(name: str, args) -> str:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return ""
    if not isinstance(args, dict):
        return ""
    cmd = args.get("cmd") if name == "exec_command" else args.get("command")
    if isinstance(cmd, list):
        # ["bash", "-lc", "<script>"] -> the script; otherwise the argv joined
        if len(cmd) >= 3 and cmd[-2] in ("-lc", "-c"):
            return str(cmd[-1])
        return " ".join(str(c) for c in cmd)
    return cmd if isinstance(cmd, str) else ""


def _codex_output(raw) -> Tuple[Optional[int], str]:
    """(exit code, output text) from a function_call_output payload."""
    if isinstance(raw, list):
        raw = "\n".join(x.get("text", "") for x in raw if isinstance(x, dict))
    if isinstance(raw, dict):
        raw = raw.get("content") or raw.get("output") or ""
    if not isinstance(raw, str):
        return None, ""
    try:  # older `shell` tool: {"output": "...", "metadata": {"exit_code": N}}
        obj = json.loads(raw)
        if isinstance(obj, dict) and isinstance(obj.get("metadata"), dict):
            code = obj["metadata"].get("exit_code")
            return (int(code) if isinstance(code, int) else None), str(obj.get("output", ""))
    except ValueError:
        pass
    if "Process running with session ID" in raw[:300]:
        return None, ""
    code = _exit_in(raw[:600])
    i = raw.find("Output:\n")
    return code, raw[i + 8:] if i != -1 else raw


def _codex_session(path: Path) -> Session:
    b = _Builder()
    cwd = ""
    calls: Dict[str, Tuple[str, str]] = {}      # call_id -> (ts, cmd)
    done: Dict[str, list] = {}                  # call_id -> [ts, cmd, code, output]
    fallback_text: list = []
    saw_assistant_item = False
    for line in _jsonl(path):
        if "payload" in line and "type" in line:
            kind, p, ts = line.get("type"), line.get("payload") or {}, line.get("timestamp") or ""
        else:  # pre-0.34: bare items, first line {"id","timestamp","instructions"}
            kind, p, ts = "response_item", line, line.get("timestamp") or ""
        if not isinstance(p, dict):
            continue
        b.seen(ts)
        if kind in ("session_meta", "turn_context"):
            cwd = cwd or str(p.get("cwd") or (p.get("meta") or {}).get("cwd") or "")
            continue
        ptype = p.get("type")
        if kind == "response_item":
            if ptype == "message":
                text = "\n".join(c.get("text", "") for c in p.get("content") or []
                                 if isinstance(c, dict))
                if p.get("role") == "assistant":
                    saw_assistant_item = True
                    b.text(ts, text)
                elif not cwd and "<cwd>" in text:
                    m = re.search(r"<cwd>(.*?)</cwd>", text, re.S)
                    cwd = m.group(1).strip() if m else ""
            elif ptype == "function_call" and p.get("name") in ("exec_command", "shell", "shell_command"):
                cmd = _codex_cmd(p.get("name"), p.get("arguments"))
                cid = p.get("call_id") or p.get("id") or ""
                calls[cid] = (ts, cmd)
                for fp in _patch_paths(cmd) if "apply_patch" in cmd else []:
                    b.edit(ts, fp)
            elif ptype == "local_shell_call":
                action = p.get("action") or {}
                cmd = _codex_cmd("shell", {"command": action.get("command")})
                calls[p.get("call_id") or p.get("id") or ""] = (ts, cmd)
            elif ptype in ("function_call_output", "local_shell_call_output"):
                cid = p.get("call_id") or ""
                if cid in calls:
                    code, out = _codex_output(p.get("output"))
                    if code is not None or out:
                        done[cid] = [calls[cid][0], calls[cid][1], code, out]
            elif ptype == "custom_tool_call" and p.get("name") == "apply_patch":
                for fp in _patch_paths(p.get("input") or ""):
                    b.edit(ts, fp)
        elif kind == "event_msg":
            if ptype == "agent_message":
                fallback_text.append((ts, p.get("message") or ""))
            elif ptype == "exec_command_end":
                cid = p.get("call_id") or ""
                if cid in calls and isinstance(p.get("exit_code"), int):
                    done[cid] = [calls[cid][0], calls[cid][1], p["exit_code"],
                                 p.get("aggregated_output") or p.get("stdout") or ""]
            elif ptype == "patch_apply_end":
                for fp in (p.get("changes") or {}):
                    b.edit(ts, fp)
            elif ptype == "item_completed":
                item = p.get("item") or {}
                if item.get("type") == "CommandExecution":
                    cid = item.get("call_id") or item.get("id") or ""
                    cmd = item.get("command")
                    cmd = _codex_cmd("shell", {"command": cmd}) if isinstance(cmd, list) else (cmd or "")
                    if cid not in done:
                        calls.setdefault(cid, (ts, cmd))
                        done[cid] = [calls[cid][0], calls[cid][1], item.get("exit_code"),
                                     item.get("aggregated_output") or ""]
                    cwd = cwd or str(item.get("cwd") or "")
    if not saw_assistant_item:
        for ts, text in fallback_text:
            b.text(ts, text)
    for cid, (ts, cmd) in calls.items():
        if cid in done:
            _, _, code, out = done[cid]
            b.run(ts, cmd, code if isinstance(code, int) else None, out, cid)
        else:
            b.run(ts, cmd, None, "", cid)
    b.events.sort(key=lambda e: e[0])
    return b.done("Codex", path, cwd)


@reader("Codex")
def codex_sessions() -> Iterator[Session]:
    home = _env_home("CODEX_HOME", ".codex")
    for sub in ("sessions", "archived_sessions"):
        base = home / sub
        if base.is_dir():
            for path in sorted(base.rglob("rollout-*.jsonl")):
                yield _codex_session(path)


# ---------------------------------------------------------------------------
# Gemini CLI: ~/.gemini/tmp/<project>/chats/*.jsonl (older: *.json)
# ---------------------------------------------------------------------------

def _gemini_project_roots(base: Path) -> Dict[str, str]:
    """tmp folder name -> project path, from .project_root files and projects.json."""
    roots: Dict[str, str] = {}
    reg = _json(base.parent / "projects.json")
    if isinstance(reg, dict) and isinstance(reg.get("projects"), dict):
        for path, slug in reg["projects"].items():
            roots[str(slug)] = str(path)
            try:
                import hashlib
                roots[hashlib.sha256(str(path).encode()).hexdigest()] = str(path)
            except Exception:
                pass
    if base.is_dir():
        for d in base.iterdir():
            f = d / ".project_root"
            if f.is_file():
                try:
                    roots[d.name] = f.read_text(errors="replace").strip()
                except OSError:
                    pass
    return roots


def _gemini_messages(path: Path) -> List[dict]:
    """The session's final message list after appends, rewinds and patches."""
    if path.suffix == ".json":
        obj = _json(path)
        msgs = obj.get("messages") if isinstance(obj, dict) else None
        return [m for m in msgs or [] if isinstance(m, dict)]
    order: List[str] = []
    by_id: Dict[str, dict] = {}
    for line in _jsonl(path):
        if "$rewindTo" in line:
            rid = line.get("$rewindTo")
            if rid in order:
                cut = order.index(rid)
                for gone in order[cut:]:
                    by_id.pop(gone, None)
                order = order[:cut]
            continue
        if "$patch" in line:
            patch = line.get("$patch") or {}
            for rid in patch.get("removeIds") or []:
                by_id.pop(rid, None)
                if rid in order:
                    order.remove(rid)
            ups = patch.get("updates") or {}
            if isinstance(ups, dict):
                for uid, fields in ups.items():
                    if uid in by_id and isinstance(fields, dict):
                        by_id[uid] = {**by_id[uid], **fields}
            elif isinstance(ups, list):
                for u in ups:
                    if isinstance(u, dict) and u.get("id") in by_id:
                        by_id[u["id"]] = {**by_id[u["id"]], **u}
            if isinstance(patch.get("orderIds"), list):
                order = [i for i in patch["orderIds"] if i in by_id]
            continue
        if "$set" in line or "type" not in line or "id" not in line:
            continue
        mid = line["id"]
        if mid not in by_id:
            order.append(mid)
        by_id[mid] = line
    return [by_id[i] for i in order if i in by_id]


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def _tool_result_text(call: dict) -> str:
    parts = []
    for r in call.get("result") or []:
        if isinstance(r, dict):
            resp = (r.get("functionResponse") or {}).get("response") or {}
            out = resp.get("output") if isinstance(resp, dict) else None
            if isinstance(out, str):
                parts.append(out)
    if not parts and isinstance(call.get("resultDisplay"), str):
        parts.append(call["resultDisplay"])
    return "\n".join(parts)


def _gemini_session(path: Path, cwd: str) -> Session:
    b = _Builder()
    for m in _gemini_messages(path):
        ts = m.get("timestamp") or ""
        b.seen(ts)
        if m.get("type") != "gemini":
            continue
        b.text(ts, _content_text(m.get("content")))
        for call in m.get("toolCalls") or []:
            if not isinstance(call, dict):
                continue
            name, args = call.get("name"), call.get("args") or {}
            cts = call.get("timestamp") or ts
            if name == "run_shell_command" and isinstance(args, dict):
                text = _tool_result_text(call)
                code = _exit_in(text)
                if code is None and text and call.get("status") == "success" and "Output:" in text:
                    code = 0  # Gemini CLI prints "Exit Code:" only when non-zero
                b.run(cts, args.get("command", ""), code, text, call.get("id") or "")
            elif name in ("write_file", "replace", "edit") and isinstance(args, dict):
                b.edit(cts, args.get("file_path") or "")
    b.events.sort(key=lambda e: e[0])
    return b.done("Gemini CLI", path, cwd)


@reader("Gemini CLI")
def gemini_sessions() -> Iterator[Session]:
    for base in (_env_home("GEMINI_CLI_HOME", ".gemini") / "tmp", _home() / ".cache" / ".gemini" / "tmp"):
        if not base.is_dir():
            continue
        roots = _gemini_project_roots(base)
        for proj in sorted(d for d in base.iterdir() if d.is_dir()):
            chats = proj / "chats"
            if not chats.is_dir():
                continue
            for path in sorted(list(chats.rglob("*.jsonl")) + list(chats.glob("session-*.json"))):
                yield _gemini_session(path, roots.get(proj.name, ""))


# ---------------------------------------------------------------------------
# Qwen Code: ~/.qwen/projects/<sanitized-cwd>/chats/<session>.jsonl
# ---------------------------------------------------------------------------

def _qwen_session(path: Path) -> Session:
    b = _Builder()
    cwd = ""
    calls: Dict[str, Tuple[str, str]] = {}
    results: Dict[str, str] = {}
    for rec in _jsonl(path):
        ts = rec.get("timestamp") or ""
        b.seen(ts)
        cwd = cwd or str(rec.get("cwd") or "")
        parts = ((rec.get("message") or {}).get("parts") or []) if isinstance(rec.get("message"), dict) else []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if rec.get("type") == "assistant" and isinstance(part.get("text"), str) and not part.get("thought"):
                b.text(ts, part["text"])
            fc = part.get("functionCall")
            if isinstance(fc, dict):
                args = fc.get("args") or {}
                if fc.get("name") == "run_shell_command":
                    calls[fc.get("id") or ""] = (ts, args.get("command", ""))
                elif fc.get("name") in ("write_file", "edit", "replace"):
                    b.edit(ts, args.get("file_path") or "")
            fr = part.get("functionResponse")
            if isinstance(fr, dict) and fr.get("name") == "run_shell_command":
                resp = fr.get("response") or {}
                out = resp.get("output") if isinstance(resp, dict) else None
                results[fr.get("id") or ""] = out if isinstance(out, str) else json.dumps(resp)
    for cid, (ts, cmd) in calls.items():
        text = results.get(cid, "")
        b.run(ts, cmd, _exit_in(text) if text else None, text, cid)
    b.events.sort(key=lambda e: e[0])
    return b.done("Qwen Code", path, cwd)


@reader("Qwen Code")
def qwen_sessions() -> Iterator[Session]:
    base = _env_home("QWEN_HOME", ".qwen") / "projects"
    if base.is_dir():
        for path in sorted(base.glob("*/chats/*.jsonl")):
            yield _qwen_session(path)


# ---------------------------------------------------------------------------
# Cursor (IDE agent): <Cursor user dir>/globalStorage/state.vscdb, cursorDiskKV
# ---------------------------------------------------------------------------

def _cursor_user_dir() -> Optional[Path]:
    import sys

    if sys.platform == "darwin":
        d = _home() / "Library" / "Application Support" / "Cursor" / "User"
    elif sys.platform.startswith("win"):
        d = Path(os.environ.get("APPDATA", _home() / "AppData" / "Roaming")) / "Cursor" / "User"
    else:
        d = Path(os.environ.get("XDG_CONFIG_HOME", _home() / ".config")) / "Cursor" / "User"
    return d if d.is_dir() else None


def _sqlite_ro(path: Path):
    import sqlite3

    # immutable=1: never write, never touch the -wal/-shm files Cursor may hold
    return sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)


def _loads(v):
    if isinstance(v, (bytes, bytearray)):
        v = v.decode("utf-8", "replace")
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v if isinstance(v, (dict, list)) else None


def _cursor_workspaces(user: Path) -> Dict[str, str]:
    """composerId -> workspace folder, from each workspace's own state.vscdb."""
    out: Dict[str, str] = {}
    ws = user / "workspaceStorage"
    if not ws.is_dir():
        return out
    for d in ws.iterdir():
        meta = _json(d / "workspace.json")
        db = d / "state.vscdb"
        if not isinstance(meta, dict) or not db.is_file():
            continue
        folder = str(meta.get("folder") or "")
        if folder.startswith("file://"):
            from urllib.parse import unquote, urlparse
            folder = unquote(urlparse(folder).path)
        if not folder:
            continue
        try:
            con = _sqlite_ro(db)
            row = con.execute("SELECT value FROM ItemTable WHERE key='composer.composerData'").fetchone()
            con.close()
        except Exception:
            continue
        data = _loads(row[0]) if row else None
        if isinstance(data, dict):
            for c in data.get("allComposers") or []:
                if isinstance(c, dict) and c.get("composerId"):
                    out[c["composerId"]] = folder
            for cid in data.get("selectedComposerIds") or []:
                out.setdefault(cid, folder)
    return out


_CURSOR_EDIT_TOOLS = {"write", "search_replace", "apply_patch", "edit_file", "edit_file_v2", "delete_file"}


def _cursor_edit_path(params: dict) -> str:
    for k in ("file_path", "target_file", "relativeWorkspacePath", "targetFile", "path"):
        if isinstance(params.get(k), str):
            return params[k]
    return ""


@reader("Cursor")
def cursor_sessions() -> Iterator[Session]:
    user = _cursor_user_dir()
    db = user / "globalStorage" / "state.vscdb" if user else None
    if not db or not db.is_file():
        return
    folders = _cursor_workspaces(user)
    con = _sqlite_ro(db)
    try:
        composers = con.execute(
            "SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'").fetchall()
        for key, value in composers:
            comp = _loads(value)
            if not isinstance(comp, dict):
                continue
            cid = key.split(":", 1)[1]
            b = _Builder()
            cwd = folders.get(cid, "")
            created = _iso(comp.get("createdAt"))
            b.seen(created)
            b.seen(_iso(comp.get("lastUpdatedAt")))
            rows = con.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE ?",
                               (f"bubbleId:{cid}:%",)).fetchall()
            bubbles = {k.rsplit(":", 1)[1]: _loads(v) for k, v in rows}
            order = [h.get("bubbleId") for h in comp.get("fullConversationHeadersOnly") or []
                     if isinstance(h, dict)] or list(bubbles)
            for bid in order:
                bub = bubbles.get(bid)
                if not isinstance(bub, dict):
                    continue
                ts = _iso(bub.get("createdAt")) or created
                b.seen(ts)
                if bub.get("type") == 2 and isinstance(bub.get("text"), str):
                    b.text(ts, bub["text"])
                tool = bub.get("toolFormerData")
                if not isinstance(tool, dict):
                    continue
                name = tool.get("name") or ""
                params = _loads(tool.get("params")) or {}
                raw = _loads(tool.get("rawArgs")) or {}
                if name in ("run_terminal_cmd", "run_terminal_command_v2", "run_terminal_command"):
                    res = _loads(tool.get("result")) or {}
                    if not isinstance(res, dict) or res.get("rejected"):
                        continue
                    cmd = (params.get("command") if isinstance(params, dict) else None) or \
                          (raw.get("command") if isinstance(raw, dict) else "") or ""
                    code = res.get("exitCodeV2", res.get("exitCode"))
                    try:
                        code = int(code) if code is not None and code != "" else None
                    except (TypeError, ValueError):
                        code = None
                    out = res.get("output") or res.get("outputRaw") or ""
                    b.run(ts, cmd, code, out if isinstance(out, str) else "",
                          tool.get("toolCallId") or bid)
                    if not cwd:
                        cwd = str(res.get("resultingWorkingDirectory") or
                                  (params.get("cwd") if isinstance(params, dict) else "") or "")
                elif name in _CURSOR_EDIT_TOOLS:
                    p = params if isinstance(params, dict) else {}
                    b.edit(ts, _cursor_edit_path(p) or _cursor_edit_path(raw if isinstance(raw, dict) else {}))
            if b.events:
                yield b.done("Cursor", f"{db}#{cid}", cwd)
    finally:
        con.close()


# ---------------------------------------------------------------------------
# GitHub Copilot in VS Code (agent mode): workspaceStorage/<id>/chatSessions/
# ---------------------------------------------------------------------------

def _vscode_user_dirs() -> List[Path]:
    import sys

    names = ("Code", "Code - Insiders", "VSCodium")
    if sys.platform == "darwin":
        bases = [_home() / "Library" / "Application Support" / n / "User" for n in names]
    elif sys.platform.startswith("win"):
        appdata = Path(os.environ.get("APPDATA", _home() / "AppData" / "Roaming"))
        bases = [appdata / n / "User" for n in names]
    else:
        cfg = Path(os.environ.get("XDG_CONFIG_HOME", _home() / ".config"))
        bases = [cfg / n / "User" for n in names]
    return [b for b in bases if b.is_dir()]


def _replay_mutations(path: Path):
    """Rebuild a VS Code chat session from its .jsonl mutation log."""
    state = None
    for line in _jsonl(path):
        kind, key, val = line.get("kind"), line.get("k") or [], line.get("v")
        if kind == 0:
            state = val
            continue
        if state is None or not isinstance(key, list):
            continue
        try:
            parent = state
            for k in key[:-1]:
                parent = parent[k]
            last = key[-1] if key else None
            if kind == 1:
                parent[last] = val
            elif kind == 2:
                arr = parent[last]
                if isinstance(line.get("i"), int):
                    del arr[line["i"]:]
                arr.extend(val if isinstance(val, list) else [val])
            elif kind == 3:
                del parent[last]
        except (KeyError, IndexError, TypeError):
            continue
    return state


def _uri_path(u) -> str:
    if isinstance(u, dict):
        return str(u.get("path") or u.get("fsPath") or "")
    if isinstance(u, str) and u.startswith("file://"):
        from urllib.parse import unquote, urlparse
        return unquote(urlparse(u).path)
    return u if isinstance(u, str) else ""


def _copilot_vscode_session(path: Path, folder: str) -> Session:
    data = _replay_mutations(path) if path.suffix == ".jsonl" else _json(path)
    b = _Builder()
    cwd = folder
    for req in (data or {}).get("requests") or [] if isinstance(data, dict) else []:
        if not isinstance(req, dict):
            continue
        ts = _iso(req.get("timestamp"))
        b.seen(ts)
        for part in req.get("response") or []:
            if not isinstance(part, dict):
                continue
            pk = part.get("kind")
            if pk in (None, "markdownContent") and isinstance(part.get("value"), str):
                b.text(ts, part["value"])
            elif pk == "markdownContent" and isinstance(part.get("content"), dict):
                b.text(ts, str(part["content"].get("value") or ""))
            elif pk in ("toolInvocationSerialized", "toolInvocation") and \
                    "terminal" in str(part.get("toolId") or "").lower():
                tsd = part.get("toolSpecificData") or {}
                cl = tsd.get("commandLine")
                cmd = (cl.get("userEdited") or cl.get("toolEdited") or cl.get("original")) \
                    if isinstance(cl, dict) else (cl or tsd.get("command") or "")
                state = tsd.get("terminalCommandState") or {}
                code = state.get("exitCode") if isinstance(state, dict) else None
                out = (tsd.get("terminalCommandOutput") or {}).get("text") or ""
                rts = _iso(state.get("timestamp")) if isinstance(state, dict) else ""
                b.run(rts or ts, str(cmd or ""), code if isinstance(code, int) and code >= 0 else None,
                      out, part.get("toolCallId") or "")
                cwd = cwd or _uri_path(tsd.get("cwd"))
        for ev in req.get("editedFileEvents") or []:
            if isinstance(ev, dict):
                b.edit(ts, _uri_path(ev.get("uri")))
    b.events.sort(key=lambda e: e[0])
    return b.done("Copilot", path, cwd)


@reader("Copilot")
def copilot_vscode_sessions() -> Iterator[Session]:
    for user in _vscode_user_dirs():
        ws = user / "workspaceStorage"
        dirs = [(d, _json(d / "workspace.json")) for d in ws.iterdir()] if ws.is_dir() else []
        for d, meta in dirs:
            chats = d / "chatSessions"
            if not chats.is_dir():
                continue
            folder = _uri_path((meta or {}).get("folder", "")) if isinstance(meta, dict) else ""
            seen_ids = set()
            for path in sorted(chats.glob("*.jsonl")) + sorted(chats.glob("*.json")):
                if path.stem in seen_ids:  # migrated: prefer the .jsonl
                    continue
                seen_ids.add(path.stem)
                yield _copilot_vscode_session(path, folder)
        for sub in ("emptyWindowChatSessions", "transferredChatSessions"):
            g = user / "globalStorage" / sub
            if g.is_dir():
                for path in sorted(g.glob("*.json*")):
                    yield _copilot_vscode_session(path, "")


# ---------------------------------------------------------------------------
# GitHub Copilot CLI: ~/.copilot/session-state/<session>/events.jsonl
# ---------------------------------------------------------------------------

_COPILOT_EXIT = re.compile(r"exit(?:ed with)? code[:\s]+(-?\d+)", re.I)


def _copilot_cli_session(path: Path) -> Session:
    b = _Builder()
    cwd = ""
    calls: Dict[str, Tuple[str, str]] = {}
    for ev in _jsonl(path):
        ts = ev.get("timestamp") or ""
        b.seen(ts)
        t, data = ev.get("type"), ev.get("data") or {}
        if not isinstance(data, dict):
            continue
        if t == "session.start":
            cwd = cwd or str((data.get("context") or {}).get("cwd") or "")
        elif t == "session.context_changed":
            cwd = cwd or str(data.get("cwd") or "")
        elif t == "assistant.message":
            b.text(ts, _content_text(data.get("content")))
        elif t == "tool.execution_start":
            args = data.get("arguments") or {}
            if isinstance(args, str):
                args = _loads(args) or {}
            name = data.get("toolName") or ""
            if name in ("bash", "shell", "powershell") and isinstance(args, dict):
                calls[data.get("toolCallId") or ""] = (ts, str(args.get("command") or ""))
            elif name in ("edit", "create", "write", "str_replace_editor") and isinstance(args, dict):
                b.edit(ts, str(args.get("path") or args.get("file_path") or ""))
        elif t == "tool.execution_complete":
            cid = data.get("toolCallId") or ""
            if cid in calls:
                cts, cmd = calls.pop(cid)
                res = data.get("result") or {}
                out = res.get("content") or res.get("detailedContent") or "" if isinstance(res, dict) else ""
                m = _COPILOT_EXIT.search(str(out)[-400:])
                b.run(cts, cmd, int(m.group(1)) if m else None, str(out), cid)
    for cid, (ts, cmd) in calls.items():
        b.run(ts, cmd, None, "", cid)
    b.events.sort(key=lambda e: e[0])
    return b.done("Copilot CLI", path, cwd)


@reader("Copilot CLI")
def copilot_cli_sessions() -> Iterator[Session]:
    base = _env_home("COPILOT_HOME", ".copilot") / "session-state"
    if base.is_dir():
        for path in sorted(base.glob("*/events.jsonl")) + sorted(base.glob("*.jsonl")):
            yield _copilot_cli_session(path)


# ---------------------------------------------------------------------------
# Cline (SDK, ~/.cline/data/sessions) and Cline / Roo Code task folders in the
# editor's globalStorage (tasks/<id>/api_conversation_history.json)
# ---------------------------------------------------------------------------

_CLINE_EXIT = re.compile(r"(?:Command exited with code|Exit code:)\s*(-?\d+)")
_XML_CMD = re.compile(r"<execute_command>\s*<command>(.*?)</command>", re.S)
_XML_RESULT = re.compile(r"^\[execute_command for '(.*?)'\] Result:\s*\n", re.S)


def _blocks(content) -> list:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [c for c in content or [] if isinstance(c, dict)]


def _cline_messages_session(agent: str, path: Path, messages: list, cwd: str) -> Session:
    b = _Builder()
    calls: Dict[str, Tuple[str, str]] = {}
    xml_pending: List[Tuple[str, str]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        ts = _iso(msg.get("ts"))
        b.seen(ts)
        for blk in _blocks(msg.get("content")):
            bt = blk.get("type")
            if msg.get("role") == "assistant" and bt == "text":
                text = blk.get("text") or ""
                for m in _XML_CMD.finditer(text):  # pre-native-tools Cline
                    xml_pending.append((ts, m.group(1).strip()))
                b.text(ts, _XML_CMD.sub("", text))
            elif bt == "tool_use":
                name, inp = blk.get("name") or "", blk.get("input") or {}
                if not isinstance(inp, dict):
                    continue
                if name == "execute_command":
                    calls[blk.get("id") or ""] = (ts, str(inp.get("command") or ""))
                elif name == "run_commands":
                    cmds = inp.get("commands") or inp.get("command") or []
                    calls[blk.get("id") or ""] = (ts, cmds if isinstance(cmds, list) else [cmds])
                elif name in ("write_to_file", "replace_in_file", "apply_diff", "edit_file",
                              "search_replace", "editor", "insert_content"):
                    b.edit(ts, str(inp.get("path") or inp.get("file_path") or ""))
                elif name == "apply_patch":
                    for fp in _patch_paths(str(inp.get("input") or inp.get("patch") or "")):
                        b.edit(ts, fp)
            elif bt == "tool_result":
                cid = blk.get("tool_use_id") or ""
                if cid not in calls:
                    continue
                cts, cmd = calls.pop(cid)
                content = blk.get("content")
                if isinstance(cmd, list):  # run_commands: [{query, result, error, success}]
                    items = content if isinstance(content, list) else []
                    for i, item in enumerate(items):
                        if not isinstance(item, dict) or "query" not in item:
                            continue
                        text = f"{item.get('result') or ''}\n{item.get('error') or ''}"
                        m = _CLINE_EXIT.search(text)
                        code = int(m.group(1)) if m else (0 if item.get("success") else None)
                        b.run(cts, str(item.get("query") or ""), code, text, f"{cid}:{i}")
                else:
                    text = _content_text(content)
                    m = _CLINE_EXIT.search(text)
                    b.run(cts, cmd, int(m.group(1)) if m else None, text, cid)
            elif bt == "text" and xml_pending and msg.get("role") == "user":
                m = _XML_RESULT.match(blk.get("text") or "")
                if m:
                    cts, cmd = xml_pending.pop(0)
                    text = blk.get("text") or ""
                    c = _CLINE_EXIT.search(text)
                    b.run(cts, cmd, int(c.group(1)) if c else None, text, f"{path}:{cts}:{cmd}")
    for cid, (ts, cmd) in calls.items():
        for c in (cmd if isinstance(cmd, list) else [cmd]):
            b.run(ts, str(c), None, "", f"{cid}:{c}")
    b.events.sort(key=lambda e: e[0])
    return b.done(agent, path, cwd)


@reader("Cline")
def cline_sdk_sessions() -> Iterator[Session]:
    base = Path(os.environ.get("CLINE_SESSION_DATA_DIR") or
                Path(os.environ.get("CLINE_DATA_DIR") or
                     Path(os.environ.get("CLINE_DIR") or _home() / ".cline") / "data") / "sessions")
    if not base.is_dir():
        return
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        manifest = _json(d / f"{d.name}.json") or {}
        msgs = _json(d / f"{d.name}.messages.json") or {}
        messages = msgs.get("messages") if isinstance(msgs, dict) else msgs
        cwd = str(manifest.get("cwd") or manifest.get("workspace_root") or "") if isinstance(manifest, dict) else ""
        if isinstance(messages, list):
            yield _cline_messages_session("Cline", d, messages, cwd)


_TASK_EXTENSIONS = {
    "saoudrizwan.claude-dev": "Cline",
    "rooveterinaryinc.roo-cline": "Roo Code",
}


def _task_workspaces(ext_dir: Path) -> Dict[str, str]:
    """taskId -> workspace folder from the extension's history files."""
    out: Dict[str, str] = {}
    for f in (ext_dir / "state" / "taskHistory.json", ext_dir / "tasks" / "_index.json"):
        data = _json(f)
        items = data.get("items") or data.get("tasks") or [] if isinstance(data, dict) else data or []
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and it.get("id"):
                ws = it.get("workspace") or it.get("cwdOnTaskInitialization") or ""
                if ws:
                    out[str(it["id"])] = str(ws)
    return out


@reader("Cline / Roo Code tasks")
def cline_task_sessions() -> Iterator[Session]:
    for user in _vscode_user_dirs() + ([_cursor_user_dir()] if _cursor_user_dir() else []):
        for ext, agent in _TASK_EXTENSIONS.items():
            ext_dir = user / "globalStorage" / ext
            tasks = ext_dir / "tasks"
            if not tasks.is_dir():
                continue
            ws = _task_workspaces(ext_dir)
            for d in sorted(p for p in tasks.iterdir() if p.is_dir()):
                messages = _json(d / "api_conversation_history.json")
                if not isinstance(messages, list):
                    continue
                cwd = ws.get(d.name, "")
                if not cwd:
                    item = _json(d / "history_item.json")
                    cwd = str(item.get("workspace") or "") if isinstance(item, dict) else ""
                s = _cline_messages_session(agent, d, messages, cwd)
                if not s.first and d.name.isdigit():  # task ids are epoch ms
                    s.first = s.last = _iso(int(d.name))
                yield s


# ---------------------------------------------------------------------------
# Live hooks: normalise each agent's post-tool hook payload
# ---------------------------------------------------------------------------

@dataclass
class HookRun:
    agent: str
    cmd: str
    exit_code: Optional[int]
    output: str
    cwd: str
    session: str
    event: str


_SHELL_TOOLS = {"Bash", "bash", "Shell", "shell", "run_shell_command", "exec",
                "execute_command", "run_commands", "run_in_terminal", "powershell"}


def _codex_exit_from_transcript(transcript: str, call_id: str) -> Tuple[Optional[int], str]:
    """Codex hooks carry no exit code: read it from the rollout by call_id."""
    if not transcript or not call_id:
        return None, ""
    p = Path(transcript)
    if not p.is_file():
        return None, ""
    found: Tuple[Optional[int], str] = (None, "")
    for line in _jsonl(p):
        pl = line.get("payload") if isinstance(line.get("payload"), dict) else line
        if pl.get("call_id") == call_id:
            if pl.get("type") in ("function_call_output", "local_shell_call_output"):
                found = _codex_output(pl.get("output"))
            elif pl.get("type") == "exec_command_end" and isinstance(pl.get("exit_code"), int):
                return pl["exit_code"], pl.get("aggregated_output") or ""
    return found


def normalize_hook(payload: dict) -> Optional[HookRun]:
    """A shell run from any supported agent's post-tool hook, or None."""
    if not isinstance(payload, dict):
        return None
    event = str(payload.get("hook_event_name") or payload.get("hookName") or "PostToolUse")
    session = str(payload.get("session_id") or payload.get("sessionId") or
                  payload.get("conversation_id") or payload.get("taskId") or "")
    cwd = str(payload.get("cwd") or "")
    if not cwd:
        roots = payload.get("workspace_roots") or payload.get("workspaceRoots") or []
        cwd = str(roots[0]) if isinstance(roots, list) and roots else ""
    cwd = cwd or os.environ.get("DEVIN_PROJECT_DIR", "")

    # Cline: {"postToolUse": {"toolName", "parameters", "result", "success"}}
    if isinstance(payload.get("postToolUse"), dict):
        p = payload["postToolUse"]
        if p.get("toolName") not in _SHELL_TOOLS:
            return None
        params = p.get("parameters") or {}
        cmd = params.get("command") or params.get("commands") or ""
        cmd = " && ".join(cmd) if isinstance(cmd, list) else str(cmd)
        text = p.get("result") if isinstance(p.get("result"), str) else json.dumps(p.get("result"))
        code = _exit_in(text)
        if code is None:
            m = re.search(r"Command exited with code (-?\d+)", text or "")
            code = int(m.group(1)) if m else (0 if p.get("success") else None)
        info = payload.get("workspaceInfo") or {}
        return HookRun("cline", cmd, code, text or "", cwd or str(info.get("rootPath") or ""),
                       session, "PostToolUse")

    tool = payload.get("tool_name") or payload.get("toolName") or ""
    if tool not in _SHELL_TOOLS:
        return None
    inp = payload.get("tool_input") or payload.get("toolArgs") or {}
    if isinstance(inp, str):
        inp = _loads(inp) or {"command": inp}
    cmd = str(inp.get("command") or inp.get("cmd") or "") if isinstance(inp, dict) else ""
    resp = payload.get("tool_response", payload.get("tool_output", payload.get("toolResult", payload.get("tool_result"))))

    # Claude Code: a failed run arrives as PostToolUseFailure with the exit
    # code in the error text; a finished one as PostToolUse with stdout/stderr.
    if event == "PostToolUseFailure":
        if isinstance(resp, dict) and resp.get("interrupted"):
            return None
        blob = json.dumps({k: payload.get(k) for k in ("error", "tool_response")})
        m = re.search(r"Exit code (\d+)", blob)
        out = str(payload.get("error") or "")
        if isinstance(resp, dict):
            out += "\n" + (resp.get("stdout") or "") + "\n" + (resp.get("stderr") or "")
        return HookRun("claude-code", cmd, int(m.group(1)) if m else 1, out, cwd, session, event)
    if tool == "Bash" and isinstance(resp, dict) and ("stdout" in resp or "interrupted" in resp):
        if resp.get("interrupted"):
            return None
        out = (resp.get("stdout") or "") + "\n" + (resp.get("stderr") or "")
        return HookRun("claude-code", cmd, 0, out, cwd, session, event)

    # Codex: tool_name "Bash", tool_response is the output string, no exit code
    if tool == "Bash" and payload.get("transcript_path") and payload.get("tool_use_id") \
            and "turn_id" in payload:
        code, out = _codex_exit_from_transcript(payload["transcript_path"], payload["tool_use_id"])
        return HookRun("codex", cmd, code, out or (resp if isinstance(resp, str) else ""),
                       cwd, session, event)

    # Cursor postToolUse for the Shell tool: tool_output.exitCode
    if isinstance(resp, dict) and ("exitCode" in resp or "exit_code" in resp):
        code = resp.get("exitCode", resp.get("exit_code"))
        out = resp.get("output") or resp.get("stdout") or ""
        return HookRun("cursor", cmd, code if isinstance(code, int) else None, str(out), cwd, session, event)

    # Gemini CLI AfterTool / Qwen Code: exit code inside llmContent text
    if isinstance(resp, dict) and ("llmContent" in resp or "returnDisplay" in resp):
        text = resp.get("llmContent")
        text = text if isinstance(text, str) else json.dumps(text)
        code = _exit_in(text)
        if code is None and not resp.get("error"):
            code = 0  # Gemini CLI prints "Exit Code:" only when non-zero
        return HookRun("gemini-cli", cmd, code, text, cwd, session, event)

    # Copilot (CLI / VS Code hooks) and Devin Desktop: output text only
    if isinstance(resp, dict):
        text = resp.get("textResultForLlm") or resp.get("text_result_for_llm") or \
            resp.get("output") or resp.get("content") or ""
        m = _COPILOT_EXIT.search(str(text)[-400:])
        code = int(m.group(1)) if m else None
        if code is None and resp.get("success") is True:
            code = 0
        agent = "copilot" if ("textResultForLlm" in resp or "text_result_for_llm" in resp) else "agent"
        return HookRun(agent, cmd, code, str(text), cwd, session, event)
    if isinstance(resp, str):
        return HookRun("agent", cmd, _exit_in(resp), resp, cwd, session, event)
    return None


# ---------------------------------------------------------------------------
# OpenCode (and Kilo Code, built on it): JSON storage, opencode.db v1 and v2
# ---------------------------------------------------------------------------

def _xdg_data() -> Path:
    v = os.environ.get("XDG_DATA_HOME")
    return Path(v) if v else _home() / ".local" / "share"


def _opencode_part(b: _Builder, ts: str, part: dict) -> Optional[str]:
    """Fold one OpenCode part into the session; return a cwd hint if any."""
    pt = part.get("type")
    if pt == "text" and not part.get("synthetic"):
        b.text(ts, part.get("text") or "")
        return None
    if pt != "tool":
        return None
    name = part.get("tool") or part.get("name") or ""
    state = part.get("state") or {}
    if not isinstance(state, dict):
        return None
    inp = state.get("input") or {}
    meta = state.get("metadata") or {}
    t = state.get("time") or part.get("time") or {}
    rts = _iso(t.get("start") or t.get("ran") or t.get("created")) if isinstance(t, dict) else ""
    rts = rts or ts
    if name in ("bash", "shell") and isinstance(inp, dict):
        if state.get("status") not in ("completed", "error"):
            return None
        code = meta.get("exit", meta.get("exitCode")) if isinstance(meta, dict) else None
        out = state.get("output") or (meta.get("output") if isinstance(meta, dict) else "") or ""
        if isinstance(out, list):
            out = _content_text(out)
        b.run(rts, str(inp.get("command") or ""), code if isinstance(code, int) else None,
              str(out), part.get("callID") or part.get("call_id") or part.get("id") or "")
        return inp.get("workdir")
    if name in ("edit", "write", "patch", "multiedit") and isinstance(inp, dict):
        b.edit(rts, str(inp.get("filePath") or inp.get("path") or ""))
    elif name == "apply_patch" and isinstance(inp, dict):
        for fp in _patch_paths(str(inp.get("patchText") or inp.get("patch") or "")):
            b.edit(rts, fp)
    return None


def _opencode_db_sessions(db: Path, agent: str) -> Iterator[Session]:
    try:
        con = _sqlite_ro(db)
    except Exception:
        return
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "session" in tables and "part" in tables:  # v1
            sess = con.execute("SELECT id, directory FROM session").fetchall()
            for sid, directory in sess:
                b = _Builder()
                rows = con.execute(
                    "SELECT m.data, p.data FROM part p JOIN message m ON m.id = p.message_id "
                    "WHERE p.session_id = ? ORDER BY m.id, p.id", (sid,)).fetchall()
                for mdata, pdata in rows:
                    m, p = _loads(mdata) or {}, _loads(pdata) or {}
                    ts = _iso(((m.get("time") or {}).get("created")) if isinstance(m, dict) else None)
                    b.seen(ts)
                    if isinstance(p, dict) and (m.get("role") == "assistant" or p.get("type") == "tool"):
                        _opencode_part(b, ts, p)
                b.events.sort(key=lambda e: e[0])
                yield b.done(agent, f"{db}#{sid}", directory or "")
        if "session_v2" in tables and "session_part" in tables:  # v2
            sess = con.execute("SELECT id, directory FROM session_v2").fetchall()
            for sid, directory in sess:
                b = _Builder()
                rows = con.execute(
                    "SELECT m.data, p.data FROM session_part p JOIN session_message m "
                    "ON m.id = p.message_id WHERE m.session_id = ? ORDER BY m.seq, p.ordinal",
                    (sid,)).fetchall()
                for mdata, pdata in rows:
                    m, p = _loads(mdata) or {}, _loads(pdata) or {}
                    tm = (m.get("time") or {}) if isinstance(m, dict) else {}
                    ts = _iso(tm.get("created") if isinstance(tm, dict) else None)
                    b.seen(ts)
                    if isinstance(p, dict):
                        if p.get("type") == "tool" and "tool" not in p:
                            p = {**p, "tool": p.get("name")}
                        _opencode_part(b, ts, p)
                b.events.sort(key=lambda e: e[0])
                yield b.done(agent, f"{db}#{sid}", directory or "")
    finally:
        con.close()


def _opencode_json_sessions(storage: Path, agent: str) -> Iterator[Session]:
    sdir = storage / "session"
    if not sdir.is_dir():
        return
    for sf in sorted(sdir.glob("*/*.json")):
        s = _json(sf)
        if not isinstance(s, dict) or not s.get("id"):
            continue
        b = _Builder()
        msgs = []
        for mf in (storage / "message" / s["id"]).glob("*.json"):
            m = _json(mf)
            if isinstance(m, dict):
                msgs.append(m)
        msgs.sort(key=lambda m: ((m.get("time") or {}).get("created") or 0, m.get("id") or ""))
        cwd = str(s.get("directory") or "")
        for m in msgs:
            ts = _iso((m.get("time") or {}).get("created"))
            b.seen(ts)
            cwd = cwd or str(((m.get("path") or {}).get("root")) or "")
            parts = [_json(pf) for pf in sorted((storage / "part" / str(m.get("id"))).glob("*.json"))]
            for p in parts:
                if isinstance(p, dict) and (m.get("role") == "assistant" or p.get("type") == "tool"):
                    _opencode_part(b, ts, p)
        b.events.sort(key=lambda e: e[0])
        yield b.done(agent, sf, cwd)


@reader("OpenCode")
def opencode_sessions() -> Iterator[Session]:
    for name, agent in (("opencode", "OpenCode"), ("kilo", "Kilo Code")):
        root = _xdg_data() / name
        if not root.is_dir():
            continue
        dbs = [Path(os.environ["OPENCODE_DB"])] if name == "opencode" and os.environ.get("OPENCODE_DB") \
            else sorted(root.glob(f"{name}*.db"))
        for db in dbs:
            if db.is_file():
                yield from _opencode_db_sessions(db, agent)
        yield from _opencode_json_sessions(root / "storage", agent)


# ---------------------------------------------------------------------------
# Goose: <data dir>/goose/sessions/sessions.db (older: *.jsonl)
# ---------------------------------------------------------------------------

def _goose_blocks(b: _Builder, ts: str, role: str, content, calls: Dict[str, Tuple[str, str]]) -> None:
    for blk in content if isinstance(content, list) else []:
        if not isinstance(blk, dict):
            continue
        t = blk.get("type")
        if t == "text" and role == "assistant":
            b.text(ts, blk.get("text") or "")
        elif t == "toolRequest":
            val = ((blk.get("toolCall") or {}).get("value")) or {}
            name = str(val.get("name") or "")
            args = val.get("arguments") or {}
            short = name.split("__")[-1]
            if short == "shell" and isinstance(args, dict):
                calls[blk.get("id") or ""] = (ts, str(args.get("command") or ""))
            elif short in ("write", "edit", "text_editor") and isinstance(args, dict):
                b.edit(ts, str(args.get("path") or ""))
        elif t == "toolResponse":
            cid = blk.get("id") or ""
            if cid not in calls:
                continue
            cts, cmd = calls.pop(cid)
            val = ((blk.get("toolResult") or {}).get("value")) or {}
            sc = val.get("structuredContent") or val.get("structured_content") or {}
            text = _content_text(val.get("content"))
            code = sc.get("exit_code") if isinstance(sc, dict) else None
            if not isinstance(code, int):
                m = re.search(r"Command exited with code (-?\d+)", text)
                code = int(m.group(1)) if m else (None if val.get("isError") else 0)
            b.run(cts, cmd, code, text, cid)


@reader("Goose")
def goose_sessions() -> Iterator[Session]:
    for base in (_xdg_data() / "goose" / "sessions",
                 _home() / "Library" / "Application Support" / "Block.goose" / "sessions",
                 _home() / "Library" / "Application Support" / "goose" / "sessions"):
        db = base / "sessions.db"
        if db.is_file():
            try:
                con = _sqlite_ro(db)
                for sid, wd in con.execute("SELECT id, working_dir FROM sessions").fetchall():
                    b, calls = _Builder(), {}
                    rows = con.execute("SELECT role, content_json, created_timestamp FROM messages "
                                       "WHERE session_id = ? ORDER BY id", (sid,)).fetchall()
                    for role, cj, created in rows:
                        ts = _iso(created)
                        b.seen(ts)
                        _goose_blocks(b, ts, role, _loads(cj), calls)
                    for cid, (ts, cmd) in calls.items():
                        b.run(ts, cmd, None, "", cid)
                    b.events.sort(key=lambda e: e[0])
                    yield b.done("Goose", f"{db}#{sid}", wd or "")
                con.close()
            except Exception:
                pass
        elif base.is_dir():
            for path in sorted(base.glob("*.jsonl")):
                b, calls, cwd = _Builder(), {}, ""
                for i, line in enumerate(_jsonl(path)):
                    if i == 0 and "working_dir" in line:
                        cwd = str(line.get("working_dir") or "")
                        continue
                    ts = _iso(line.get("created"))
                    b.seen(ts)
                    _goose_blocks(b, ts, line.get("role") or "", line.get("content"), calls)
                b.events.sort(key=lambda e: e[0])
                yield b.done("Goose", path, cwd)
