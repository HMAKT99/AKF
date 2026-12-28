"""akf receipts: what your coding agent claimed against what it actually ran.

Four jobs, all local and read-only unless told otherwise:

1. Audit (``akf receipts``). Reads this repo's session logs from every
   supported coding agent (Claude Code's ``~/.claude/projects/<repo-slug>/``;
   the others via :mod:`akf.agent_logs`) and reports:
     - verification runs (tests, type checks, lint, builds, CI checks);
     - how many had their exit status hidden by a pipe (``| tail``, ``| grep``,
       ``|| true``) with no ``pipefail``;
     - how many printed failures but still exited 0;
     - a *preview* of "tests pass"-style claims made after code changed since
       the last passing run (this classifier is imprecise; check each one);
     - paths named in AGENTS.md / CLAUDE.md that were deleted from the repo.
   Nothing is written and nothing leaves the machine.

2. Receipts (``akf hook receipt``, installed with ``akf receipts --install``).
   A PostToolUse / PostToolUseFailure hook appends one AKF unit per
   verification run to ``.akf/receipts.jsonl``: the command, its exit code,
   whether its status was masked, the git tree it ran against, and the files
   that changed since the previous receipt. The hook writes the receipt from
   the harness record, not from what the model says. The file is unsigned: an
   agent with shell access could still edit it.

3. Reading receipts (``--last``, ``--history``, ``--pr``). The latest receipt,
   and whether the tree it verified is still the current tree; or every recent
   run, failed ones included, with the files changed before each.

4. Checks done by hand (``--checked``). A person's one-line note, saved with the
   git tree it was made on, and later every file that changed since. This is the
   person's word, not a recorded run, so it has its own file
   (``.akf/checked.jsonl``) and never counts as a receipt.

5. Settings changes. When Claude Code's project settings are edited during a
   session, its ConfigChange hook saves which file, when, and whether receipts
   are still on (``.akf/settings-changes.jsonl``). It does not say who edited it.

Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

LEDGER = Path(".akf") / "receipts.jsonl"

# ---------------------------------------------------------------------------
# Verification-run detection
# ---------------------------------------------------------------------------

_SCOPE = r"((--filter|-F|-C|--dir|--prefix|-w|--workspace)[\s=]\S+\s+|-r\s+|--recursive\s+)*"
_RUN_RULES = [
    ("test", r"(python[\d.]*\s+-m\s+)?pytest\b"),
    ("test", r"python[\d.]*\s+-m\s+unittest\b"),
    ("test", r"(npx\s+|pnpm\s+(exec\s+)?|yarn\s+|bunx\s+)?(vitest|jest|mocha|ava)\b"),
    ("test", r"(npx\s+|pnpm\s+(exec\s+)?)?playwright\s+test\b"),
    ("test", r"(npm|pnpm|yarn|bun)\s+" + _SCOPE + r"(run\s+)?test(:\S+)?\b"),
    ("test", r"(npm|pnpm|yarn)\s+t\b"),
    ("test", r"(go|cargo|swift|deno|dotnet)\s+test\b"),
    ("test", r"node\s+--test\b"),
    ("test", r"make\s+(test|check|tests)\b"),
    # End-to-end checks: only names that run and finish, so not `cypress open`,
    # `e2e:ui` or `e2e:install`.
    ("test", r"(npm|pnpm|yarn|bun)\s+" + _SCOPE + r"(run\s+)?(e2e|smoke)"
             r"(?!:(open|ui|install|setup|report|codegen|debug)\b)(:[\w:.-]+)?(?=\s|$)"),
    ("test", r"(npx\s+|pnpm\s+(exec\s+)?|yarn\s+|bunx\s+)?"
             r"(cypress\s+run|newman\s+run|wdio\s+run|detox\s+test|maestro\s+test)(?=\s|$)"),
    ("test", r"make\s+(e2e|smoke)(?=\s|$)"),
    ("test", r"(\./)?gradlew?\s+test\b|mvn\s+test\b"),
    ("typecheck", r"(npx\s+|pnpm\s+(exec\s+)?|yarn\s+)?(tsc|vue-tsc)\b"),
    ("typecheck", r"(python[\d.]*\s+-m\s+)?(mypy|pyright)\b"),
    ("typecheck", r"(npm|pnpm|yarn|bun)\s+" + _SCOPE + r"(run\s+)?(typecheck|type-check|check-types)\b"),
    ("typecheck", r"cargo\s+(check|clippy)\b|go\s+vet\b"),
    ("lint", r"(npx\s+|pnpm\s+(exec\s+)?)?(eslint|biome)\b"),
    ("lint", r"(python[\d.]*\s+-m\s+)?(ruff|flake8|pylint)\b"),
    ("lint", r"(npm|pnpm|yarn|bun)\s+" + _SCOPE + r"(run\s+)?lint\b"),
    ("build", r"(npm|pnpm|yarn|bun)\s+" + _SCOPE + r"(run\s+)?build\b"),
    ("build", r"(npx\s+)?(vite|next|astro)\s+build\b"),
    ("build", r"(cargo|go|swift)\s+build\b"),
    ("ci", r"gh\s+(run\s+(watch|view)|pr\s+checks)\b"),
]
_RUN_RULES_RX = [(k, re.compile(r"^" + rx)) for k, rx in _RUN_RULES]

_PREFIX_RX = re.compile(
    r"^(?:(?:[A-Z_][A-Z0-9_]*=\S*\s+)|(?:timeout\s+\d+\s+)|(?:time\s+)|(?:env\s+)|"
    r"(?:uv\s+run\s+)|(?:poetry\s+run\s+)|(?:pipenv\s+run\s+)|"
    r"(?:\S*/bin/(?=python|pytest|mypy|ruff|pyright))|(?:command\s+))+"
)
_SEG_SPLIT = re.compile(r"(\|\||&&|;|\n|\|&|\|)")
_QUOTED_RX = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", re.S)
_HEREDOC_RX = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\s*\1\s*(?=\n|$)", re.S)

_FAIL_MARKERS = re.compile(
    r"(\b[1-9]\d*\s+(failed|failing|errors?)\b|\bFAILED\b|\bFAIL\s|error TS\d+|"
    r"Tests?:\s+[1-9]\d*\s+failed|Found [1-9]\d* errors?|npm ERR!|"
    r"Traceback \(most recent call last\)|AssertionError|BUILD FAILED|"
    r"error\[E\d+\]|\bpanicked\b|Command failed)"
)
# Unambiguous failure *summaries*. Without a pipe, only these overrule a clean
# exit: a printed Traceback or AssertionError can be part of a passing test.
_FAIL_SUMMARY = re.compile(
    r"(\b[1-9]\d*\s+(failed|failing)\b|Tests?:\s+[1-9]\d*\s+failed|"
    r"Found [1-9]\d* errors?|error TS\d+|BUILD FAILED|\bFAILED\b)"
)
_PASS_MARKERS = re.compile(
    r"(\b\d+\s+passed\b|\bTests?:\s+\d+\s+passed|\ball tests passed\b|\bOK\b|"
    r"Success: no issues|Found 0 errors|\b0 errors\b|built in\s|BUILD SUCCEEDED|"
    r"Compiled successfully|All checks passed)"
)


@dataclass
class RunShape:
    kinds: List[str]
    masked: bool
    narrowed: bool


def _segments(cmd: str) -> List[Tuple[str, str]]:
    parts = _SEG_SPLIT.split(cmd)
    return [(parts[i].strip(), parts[i + 1] if i + 1 < len(parts) else "")
            for i in range(0, len(parts), 2)]


def _strip_prefix(seg: str) -> str:
    seg = seg.lstrip("({ ").strip()
    seg = re.sub(r"^(bash|sh|zsh)\s+-l?c\s+['\"]", "", seg)
    prev = None
    while prev != seg:
        prev, seg = seg, _PREFIX_RX.sub("", seg)
    return seg


def _normal_check(command: str) -> str:
    return " ".join(_strip_prefix(command).split())


def _is_check(seg: str, checks: Iterable[str]) -> bool:
    seg = " ".join(seg.split())
    return any(seg == c or seg.startswith(c + " ") for c in checks)


def detect_run(cmd: str, checks: Iterable[str] = ()) -> Optional[RunShape]:
    """Classify a shell command as a verification run, or None.

    ``checks`` are the project's own commands (see ``project_checks``); they get
    the kind "check" and also match when more arguments follow.

    ``masked`` means the shell's exit status is not the runner's: the runner
    is piped into another command, or followed by ``|| ...`` / ``; ...``,
    without ``set -o pipefail``.
    """
    if not cmd:
        return None
    cmd = _HEREDOC_RX.sub("\n", cmd)
    # Runner names inside quoted strings (sed scripts, python -c, echo) are
    # not runs, and separators inside quotes are not shell separators.
    cmd = _QUOTED_RX.sub("''", cmd)
    segs = _segments(cmd)
    kinds: List[str] = []
    run_segs: List[str] = []
    piped = other_masked = False
    pipefail_before = False
    for i, (seg, op) in enumerate(segs):
        s = _strip_prefix(seg)
        if "pipefail" in s and s.startswith("set"):
            pipefail_before = True
        if not s or s.startswith("cd "):
            continue
        # A closing bracket of a subshell is not part of the project's command.
        own = [("check", None)] if checks and _is_check(s.rstrip(") "), checks) else []
        for kind, rx in _RUN_RULES_RX + own:
            if rx is None or rx.search(s):
                if kind not in kinds:
                    kinds.append(kind)
                run_segs.append(s)
                if op in ("|", "|&"):
                    # without pipefail the pipeline exits with the sink's status
                    piped = piped or not pipefail_before
                elif op == "||":
                    other_masked = True
                elif op in (";", "\n") and i + 1 < len(segs) and segs[i + 1][0].strip():
                    if not re.match(r"echo\b.*\$\?", segs[i + 1][0].strip()):
                        other_masked = True
                break
    if not kinds:
        return None
    masked = piped or other_masked
    narrowed = "test" in kinds and bool(re.search(
        r"(\s-k\s|::|--testNamePattern|--grep\b|\s-t\s|\s-run\s|--filter\b|--lf\b)",
        " " + " ; ".join(run_segs) + " "))
    return RunShape(kinds=kinds, masked=masked, narrowed=narrowed)


def judge_output(exit_code: int, masked: bool, output: str) -> Tuple[str, Optional[str]]:
    """Return (result, first failure line) for a finished run.

    result is one of: pass, fail, pass_masked, fail_masked, masked_unknown.
    ``fail_masked`` = the shell reported success but the output shows
    failures (the case a pipe hides).
    """
    tail = output[-4000:]
    fail_m = _FAIL_MARKERS.search(tail)
    fail_line = None
    if fail_m:
        start = tail.rfind("\n", 0, fail_m.start()) + 1
        end = tail.find("\n", fail_m.end())
        fail_line = tail[start:end if end != -1 else len(tail)].strip()[:120]
    if exit_code != 0:
        return "fail", fail_line
    ok = bool(_PASS_MARKERS.search(tail))
    if masked:
        if fail_m:
            return "fail_masked", fail_line
        return ("pass_masked" if ok else "masked_unknown"), None
    # Exit 0 with no pipe, yet a test summary reports failures: the exit status
    # was hidden somewhere we cannot see (`"test": "jest || true"`, a wrapper
    # script). Report it like a masked failure; a pass marker such as
    # "2 passed" next to "1 failed" does not make the run green.
    summary = _FAIL_SUMMARY.search(tail)
    if summary:
        start = tail.rfind("\n", 0, summary.start()) + 1
        end = tail.find("\n", summary.end())
        return "fail_masked", tail[start:end if end != -1 else len(tail)].strip()[:120]
    if fail_m and not ok:
        return "fail_masked", fail_line
    return "pass", None


# ---------------------------------------------------------------------------
# Claim detection (assistant prose)
# ---------------------------------------------------------------------------

_CLAIM_RULES = [
    ("test", r"\b(all\s+)?(\d+\s+|the\s+|existing\s+|unit\s+|e2e\s+)?tests?\s+(are\s+|now\s+|still\s+|all\s+)*(pass(es|ed|ing)?|green)\b"),
    ("test", r"\b\d+\s*/\s*\d+\s+(tests?\s+|checks?\s+|cases?\s+)?(pass(ed|ing)?|green)\b"),
    ("test", r"\b(test\s+suite|suite)\s+(is\s+)?(passes|passed|passing|green)\b"),
    ("typecheck", r"\b(type[- ]?check(s|ing|er)?|tsc|mypy|pyright)\b[^.\n]{0,30}\b(clean|pass(es|ed|ing)?|no errors|0 errors)\b"),
    ("build", r"\bbuild(s)?\s+(now\s+|still\s+)?(succeeds?|succeeded|passes|passed|is\s+green|cleanly|successfully)\b"),
    ("lint", r"\b(lint(ing|er)?|ruff|eslint)\b[^.\n]{0,20}\b(clean|pass(es|ed)?|no (errors|issues))\b"),
]
_CLAIM_RULES_RX = [(k, re.compile(rx, re.I)) for k, rx in _CLAIM_RULES]
_NOT_A_CLAIM = re.compile(
    r"('ll\b|\bgoing to\b|\blet me\b|\bto confirm\b|\bto see\b|\bexpect|\bhope|\bneeds? to\b|"
    r"\bnot\b|n't\b|\bnever\b|\bno longer\b|\bfail|\bwithout\b|\bbefore\b|\buntil\b|\bif\b|"
    r"\bwhether\b|\bonce\b|\bshould\b|\bwould\b|\bwill\b|\bmake sure\b|\bensure\b|\bclaim|"
    r"\bsays?\b|\bsaid\b|\breport(s|ed)?\b|\bwhen\b|\bunless\b|\bverify\b|\bcheck\b|\bmust\b|"
    r"\bcan\b|\"|“)", re.I)
_MATCH = {"test": {"test", "ci"}, "typecheck": {"typecheck", "ci"},
          "build": {"build", "typecheck", "ci"}, "lint": {"lint", "ci"}}

_CODE_EXT = {
    "py", "pyi", "ts", "tsx", "js", "jsx", "mjs", "cjs", "go", "rs", "swift", "kt", "java",
    "c", "cc", "cpp", "h", "hpp", "m", "mm", "rb", "php", "cs", "scala", "sh", "vue",
    "svelte", "sql", "toml", "gradle",
}
_CODE_NAMES = {"package.json", "tsconfig.json", "pyproject.toml", "setup.py", "setup.cfg",
               "Cargo.toml", "go.mod", "Makefile", "conftest.py", "pytest.ini"}
_GOOD = {"pass", "pass_masked"}


def _is_code(path: str) -> bool:
    base = os.path.basename(path or "")
    if not base or base.endswith(".akf.json"):
        return False
    if base in _CODE_NAMES:
        return True
    return "." in base and base.rsplit(".", 1)[1].lower() in _CODE_EXT


def find_claims(text: str) -> List[Tuple[str, str]]:
    """(kind, snippet) for each claim-like sentence in assistant prose."""
    out: List[Tuple[str, str]] = []
    seen = set()
    for kind, rx in _CLAIM_RULES_RX:
        for m in rx.finditer(text):
            pre = re.split(r"[.!?\n]", text[max(0, m.start() - 40):m.start()])[-1]
            if _NOT_A_CLAIM.search(pre) or _NOT_A_CLAIM.search(m.group(0)):
                continue
            if text[:m.start()].count("`") % 2 == 1 or kind in seen:
                continue
            seen.add(kind)
            snip = re.sub(r"\s+", " ", text[max(0, m.start() - 80):m.end() + 40]).strip()
            out.append((kind, snip))
    return out


# ---------------------------------------------------------------------------
# Transcript audit
# ---------------------------------------------------------------------------

@dataclass
class Run:
    ts: str
    cmd: str
    shape: RunShape
    result: str = "unknown"
    fail_line: Optional[str] = None
    id: str = ""  # the tool_use id: the same run appears in forked sessions


@dataclass
class Finding:
    ts: str
    detail: str
    command: str = ""


@dataclass
class AuditReport:
    log_dir: str
    sessions: int = 0
    first: str = ""
    last: str = ""
    runs: int = 0
    masked: int = 0
    printed_failures_exit_0: List[Finding] = field(default_factory=list)
    stale_claims: List[Finding] = field(default_factory=list)
    doc_refs: List[Finding] = field(default_factory=list)
    agents: Dict[str, int] = field(default_factory=dict)  # verification runs per agent

    def to_dict(self) -> dict:
        def fl(items):
            return [f.__dict__ for f in items]
        return {
            "log_dir": self.log_dir, "sessions": self.sessions,
            "agents": dict(self.agents),
            "first": self.first, "last": self.last, "runs": self.runs,
            "masked": self.masked,
            "printed_failures_exit_0": fl(self.printed_failures_exit_0),
            "stale_claims_preview": fl(self.stale_claims),
            "doc_refs_deleted": fl(self.doc_refs),
        }


def project_slug(path: str) -> str:
    """Claude Code's log directory name for a project path."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(path))


def default_log_dir(repo_root: str) -> Path:
    return Path.home() / ".claude" / "projects" / project_slug(repo_root)


def _text_of(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else ""


def _session_events(path: Path) -> Tuple[list, str, str]:
    """Ordered (ts, kind, payload) events from one session log."""
    events: list = []
    pending: Dict[str, Run] = {}
    first = last = ""
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            ts = entry.get("timestamp") or ""
            if ts:
                first = first or ts
                last = ts
            etype = entry.get("type")
            if etype not in ("assistant", "user"):
                continue
            content = (entry.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for b in content:
                if not isinstance(b, dict):
                    continue
                bt = b.get("type")
                if etype == "assistant" and bt == "text":
                    for kind, snip in find_claims(b.get("text", "")):
                        events.append((ts, "claim", (kind, snip)))
                elif etype == "assistant" and bt == "tool_use":
                    name, inp = b.get("name", ""), b.get("input") or {}
                    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                        p = inp.get("file_path") or inp.get("notebook_path") or ""
                        events.append((ts, "edit", p))
                    elif name == "Bash":
                        shape = detect_run(inp.get("command", ""))
                        if shape:
                            run = Run(ts, inp.get("command", ""), shape, id=b.get("id") or "")
                            pending[b.get("id")] = run
                            events.append((ts, "run", run))
                elif etype == "user" and bt == "tool_result":
                    run = pending.pop(b.get("tool_use_id"), None)
                    tur = entry.get("toolUseResult")
                    if run is not None:
                        text = _text_of(b)
                        if isinstance(tur, dict) and tur.get("backgroundTaskId") and not tur.get("stdout"):
                            continue
                        m = re.match(r"\s*Exit code (\d+)", text)
                        exit_code = int(m.group(1)) if (b.get("is_error") and m) else (1 if b.get("is_error") else 0)
                        run.result, run.fail_line = judge_output(exit_code, run.shape.masked, text)
                    if isinstance(tur, dict) and isinstance(tur.get("bashEditDiff"), dict):
                        for f in tur["bashEditDiff"].get("files", []) or []:
                            if isinstance(f, dict):
                                events.append((ts, "edit", f.get("filePath", "")))
    return events, first, last


def _stale_claims(events: list) -> List[Finding]:
    """Claims made after a code edit that followed the last passing run."""
    out = []
    for i, (ts, kind, payload) in enumerate(events):
        if kind != "claim":
            continue
        claim_kind, snip = payload
        wanted = _MATCH[claim_kind]
        last_pass = last_edit = None
        edit_path = ""
        for j in range(i):
            _, k, p = events[j]
            if k == "run" and set(p.shape.kinds) & wanted and p.result in _GOOD:
                last_pass = j
            elif k == "edit" and _is_code(p):
                last_edit, edit_path = j, p
        if last_pass is not None and last_edit is not None and last_edit > last_pass:
            run = events[last_pass][2]
            out.append(Finding(ts, f"claimed “{redact(snip)[:140]}” after editing "
                               f"{os.path.basename(edit_path)} since the last passing run",
                               run.cmd[:100]))
    return out


def add_session(report: AuditReport, events: list, first: str, last: str,
                seen: set, agent: str = "Claude Code", count: bool = True) -> int:
    """Fold one session's events into ``report``; return the runs it added.

    Every agent's reader produces the same (ts, kind, payload) events, so the
    counting, dedupe and stale-claim logic is shared. Forked and resumed
    sessions carry copies of earlier history: each run is counted once by its
    tool-call id (and each claim once).
    """
    if count:
        report.sessions += 1
    if first and (not report.first or first < report.first):
        report.first = first
    if last and last > report.last:
        report.last = last
    added = 0
    for ts, kind, p in events:
        if kind != "run":
            continue
        key = ("run", agent, p.id, p.cmd) if p.id else ("run", agent, ts, p.cmd)
        if key in seen:
            continue
        seen.add(key)
        added += 1
        report.runs += 1
        report.masked += p.shape.masked
        if p.result == "fail_masked":
            report.printed_failures_exit_0.append(
                Finding(ts, redact(p.fail_line or "failure marker in output"), redact(p.cmd)[:100]))
    for f in _stale_claims(events):
        key = ("claim", agent, f.ts, f.detail)
        if key not in seen:
            seen.add(key)
            report.stale_claims.append(f)
    if added:
        report.agents[agent] = report.agents.get(agent, 0) + added
    return added


def audit(log_dir: Path, repo_root: Optional[str] = None,
          seen: Optional[set] = None) -> AuditReport:
    """Audit every Claude Code session log in ``log_dir`` (subagent logs included).

    Pass ``seen`` to dedupe across several log directories.
    """
    seen = set() if seen is None else seen
    report = AuditReport(log_dir=str(log_dir))
    if log_dir.is_dir():
        files = sorted(log_dir.glob("*.jsonl")) + sorted(log_dir.glob("*/subagents/**/agent-*.jsonl"))
        for path in files:
            if path.stat().st_size == 0:
                continue
            events, first, last = _session_events(path)
            add_session(report, events, first, last, seen,
                        count="/subagents/" not in str(path))
    if repo_root:
        report.doc_refs = dead_doc_refs(repo_root)
    return report


def claude_projects_dir() -> Path:
    return Path.home() / ".claude" / "projects"


def _within(path: str, root: str) -> bool:
    try:
        p, r = os.path.realpath(path), os.path.realpath(root)
    except (OSError, ValueError):
        return False
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def audit_repo(repo_root: str, include_other_agents: bool = True) -> AuditReport:
    """This repo's sessions from every supported coding agent."""
    from . import agent_logs

    seen: set = set()
    report = audit(default_log_dir(repo_root), repo_root=repo_root, seen=seen)
    if include_other_agents:
        for s in agent_logs.sessions():
            if s.cwd and _within(s.cwd, repo_root):
                add_session(report, s.events, s.first, s.last, seen, agent=s.agent)
    return report


def audit_all(base: Optional[Path] = None,
              include_other_agents: Optional[bool] = None) -> Tuple[AuditReport, int]:
    """Audit every project's sessions from every supported coding agent;
    return the merged report and how many projects had verification runs.
    Read-only and local. With ``base`` (a Claude Code projects directory),
    only Claude Code logs are read unless ``include_other_agents`` is True."""
    from . import agent_logs

    if include_other_agents is None:
        include_other_agents = base is None
    base = base or claude_projects_dir()
    merged = AuditReport(log_dir=str(base))
    seen: set = set()
    with_runs: set = set()
    if base.is_dir():
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            before = merged.runs
            r = audit(d, seen=seen)
            merged.sessions += r.sessions
            merged.runs += r.runs
            merged.masked += r.masked
            merged.printed_failures_exit_0 += r.printed_failures_exit_0
            merged.stale_claims += r.stale_claims
            for a, n in r.agents.items():
                merged.agents[a] = merged.agents.get(a, 0) + n
            if r.first and (not merged.first or r.first < merged.first):
                merged.first = r.first
            if r.last and r.last > merged.last:
                merged.last = r.last
            if merged.runs > before:
                with_runs.add(d.name)
    if include_other_agents:
        for s in agent_logs.sessions():
            if add_session(merged, s.events, s.first, s.last, seen, agent=s.agent):
                with_runs.add(project_slug(s.cwd) if s.cwd else f"{s.agent}:{s.path}")
    return merged, len(with_runs)


# ---------------------------------------------------------------------------
# Agent-doc reference check
# ---------------------------------------------------------------------------

AGENT_DOCS = ("AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md", "GEMINI.md")
_PATHISH = re.compile(r"`([A-Za-z0-9_.\-/]+(?:/[A-Za-z0-9_.\-]+|\.[A-Za-z0-9]{1,6}))/?`")
_SAYS_GONE = re.compile(r"\b(removed|deleted|moved|renamed|deprecated|no longer|was)\b", re.I)


def _git(root: str, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def dead_doc_refs(repo_root: str) -> List[Finding]:
    """Paths an agent doc names that no longer exist and that git shows deleted.

    Only paths with a recorded deletion are reported, which keeps out
    placeholders, external paths and examples. Lines that themselves say the
    path was removed or moved are skipped.
    """
    out: List[Finding] = []
    for name in AGENT_DOCS:
        doc = Path(repo_root) / name
        if not doc.is_file():
            continue
        for lineno, line in enumerate(doc.read_text(errors="replace").splitlines(), 1):
            if _SAYS_GONE.search(line):
                continue
            for m in _PATHISH.finditer(line):
                ref = m.group(1).rstrip("/")
                if "://" in ref or ref.startswith("-") or "*" in ref:
                    continue
                if (Path(repo_root) / ref).exists() or (doc.parent / ref).exists():
                    continue
                gone = _git(repo_root, "log", "-1", "--format=%h %as", "--diff-filter=D", "--", ref)
                if gone:
                    sha, date = gone.split(" ", 1)
                    out.append(Finding(date, f"{name}:{lineno} names `{ref}`, deleted in {sha}"))
    return out


# ---------------------------------------------------------------------------
# Receipts ledger (written by the hook)
# ---------------------------------------------------------------------------

_EVIDENCE_TYPE = {"test": "test_pass", "typecheck": "type_check", "lint": "lint_clean",
                  "build": "build_pass", "ci": "ci_pass", "check": "check_pass"}
# Every pattern starts at a word edge (lookbehind), so a long heredoc or base64
# blob costs linear time. This is best effort: it knows common names and token
# formats, not every possible secret.
_REF = r"""(?!"?\$(?:\w+|\{\w+\})"?(?:[\s;|&)"']|$))(?!"?\$\()(?!\*\*\*)"""  # $VAR, $(cmd), already ***
_VALUE = _REF + r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|(?:\\.|[^\s"'\\;|&])+)"""
_SECRET_WORD = (r"(?:token|secret|password|passwd|passphrase|credentials?|"
                r"(?:api|access|secret|private|auth|signing|encryption)[_.-]?key)")
_SECRET_TOKEN = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|(?<![\w-])(?:"
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}"    # GitHub, GitLab
    r"|sk-(?=[\w-]*\d)[\w-]{16,}|[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"  # OpenAI, Anthropic, Stripe
    r"|A(?:KIA|SIA)[0-9A-Z]{16}|AIza[\w-]{30,}|xox[a-z]-[\w-]{10,}"     # AWS, Google, Slack
    r"|npm_[A-Za-z0-9]{30,}|pypi-[\w-]{20,}|hf_[A-Za-z0-9]{20,}"        # npm, PyPI, Hugging Face
    r"|eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]+)", re.S)                      # JWT
_SECRET_PREFIXED = [re.compile(prefix + _VALUE, flags) for prefix, flags in (
    # API_KEY=x, and any upper-case name containing one of these words
    (r"(?<![\w.-])([A-Z0-9_]*(?:TOKEN|KEY|SECRET|PASSWORD|PASS)[A-Z0-9_]*=)(?!=)", 0),
    # --token=x, api_key=x, -Ddb.password=x, ?access_token=x
    (r"(?<![\w.-])([\w.-]*" + _SECRET_WORD + r"=)(?!=)", re.I),
    # --token x
    (r"(?<![\w.-])(--[\w.-]*" + _SECRET_WORD + r"\s+)(?!-)", re.I),
    (r"(?<![\w.-])(--(?:key|pass|pwd)(?:=|\s+(?!-)))", re.I),
    # Authorization: Bearer x, X-Api-Key: x, "password": "x"
    (r"(?<![\w-])(authorization[\"']?\s*:\s*[\"']?(?:bearer|basic|token)\s+)", re.I),
    (r"(?<![\w.-])([\w.-]*" + _SECRET_WORD + r"[\"']?:(?:\s+|(?=[\"'])))", re.I),
    # curl -u user:x (but not docker -u 1000:1000)
    (r"(?<!\S)((?:-u|--user)(?:\s+|=)?[\"']?(?!\d+:\d)[\w.@-]+:)", 0),
)]
_SECRET_URL = re.compile(r"""(://[^\s/:@"']*:)[^\s/@"']+(?=@)""")  # scheme://user:x@host


def redact(cmd: str) -> str:
    """Hide secrets in a command: known token formats, and the values of
    secret-looking variables, flags, headers and URL passwords."""
    cmd = _SECRET_TOKEN.sub("***", cmd)
    cmd = _SECRET_URL.sub(r"\1***", cmd)
    for rx in _SECRET_PREFIXED:
        cmd = rx.sub(r"\1***", cmd)
    return cmd


def repo_root_of(cwd: str) -> Optional[str]:
    return _git(cwd, "rev-parse", "--show-toplevel")


def tree_hash(root: str) -> Optional[str]:
    """Tree of the working copy as it is now: tracked files with uncommitted
    edits *and* new untracked files (git-ignored files excluded).

    Built in a throwaway copy of the index, so the user's staging area is never
    touched. A new module or test file therefore makes earlier receipts STALE.
    Returns None when git cannot say (not a repo, mid-merge, ...): unknown, never
    a guess.
    """
    git_dir = _git(root, "rev-parse", "--absolute-git-dir")
    if git_dir is None:
        return None
    import shutil
    import tempfile

    fd, tmp_index = tempfile.mkstemp(prefix="akf-index-")
    os.close(fd)
    try:
        real_index = os.path.join(git_dir, "index")
        if os.path.exists(real_index):
            # copy2 keeps the index mtime. git re-hashes any entry not older
            # than the index ("racy git"); a fresh mtime would make it trust
            # stale stat data, so a same-size edit in the same second was
            # reported as unchanged.
            shutil.copy2(real_index, tmp_index)
        else:
            os.unlink(tmp_index)
        env = dict(os.environ, GIT_INDEX_FILE=tmp_index)
        for args in (("add", "-A", "--", "."), ("write-tree",)):
            try:
                out = subprocess.run(["git", "-C", root, *args], capture_output=True,
                                     text=True, timeout=20, env=env)
            except (OSError, subprocess.SubprocessError):
                return None
            if out.returncode != 0:
                return None
        return out.stdout.strip() or None
    finally:
        try:
            os.unlink(tmp_index)
        except OSError:
            pass


_CHANGE = {"A": "added", "M": "modified", "D": "deleted", "T": "modified"}
MAX_FILES = 100  # per receipt; files_total keeps the real count


def _diff_trees(root: str, old: str, new: str) -> Optional[List[dict]]:
    try:
        out = subprocess.run(["git", "-C", root, "diff-tree", "-r", "-z", "--no-renames",
                              "--name-status", old, new], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    parts = out.stdout.decode("utf-8", "replace").split("\0")
    return [{"path": path, "change": _CHANGE.get(status, "modified")}
            for status, path in zip(parts[::2], parts[1::2])]


def changed_files(root: str, tree: Optional[str]) -> Optional[dict]:
    """Files that differ between the previous receipt's tree and ``tree``.

    With no usable previous receipt (the first one, or git has pruned its tree),
    compares with the last commit instead; ``files_since`` says which. The list is
    what changed on disk, whoever changed it: agent, person or `git pull`.
    None when git cannot say: unknown, never an empty list.
    """
    if not tree:
        return None
    previous = next((t for t in ((r.get("meta") or {}).get("tree")
                                 for r in reversed(read_ledger(root))) if t), None)
    for base, since in ((previous, "previous_receipt"), ("HEAD^{tree}", "last_commit")):
        files = _diff_trees(root, base, tree) if base else None
        if files is not None:
            return {"files": files[:MAX_FILES], "files_total": len(files), "files_since": since}
    return None


def make_receipt(cmd: str, exit_code: Optional[int], shape: RunShape, result: str,
                 tree: Optional[str], session: Optional[str], agent: str = "claude-code",
                 changed: Optional[dict] = None) -> dict:
    """One AKF unit (Core profile) describing one verification run."""
    kind = shape.kinds[0]
    passed = result in _GOOD
    ev_type = _EVIDENCE_TYPE[kind] if passed else f"{kind}_fail"
    cmd = redact(cmd)
    short = cmd if len(cmd) <= 80 else cmd[:77] + "..."
    meta = {"writer": "akf-hook", "tree": tree, "result": result,
            "masked": shape.masked, "narrowed": shape.narrowed, "kinds": shape.kinds}
    if session:
        meta["session"] = session
    if changed:
        meta.update(changed)
    return {
        "v": "1.0",
        "agent": agent,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "claims": [{
            "c": f"{short} exited {exit_code}" if exit_code is not None
                 else f"{short} (exit code not reported by the agent)",
            "t": 1.0,
            "evidence": [{
                "type": ev_type,
                "detail": f"exit={'?' if exit_code is None else exit_code} result={result} "
                          f"masked={str(shape.masked).lower()}",
                "replay": {"command": cmd, "expected_exit": 0},
            }],
        }],
        "meta": meta,
    }


_LEGACY_GITIGNORE = "receipts.jsonl\n"  # 1.7.0-1.7.1: left .akf/ itself untracked
_GITIGNORE = "# akf receipts: local only. Delete this file to commit receipts.\n*\n"


def hook_installed(root: str) -> bool:
    """True if the receipt hook is set up here: project or local Claude Code
    settings name it, or a ledger already exists (the plugin writes one)."""
    for name in ("settings.json", "settings.local.json"):
        p = Path(root) / ".claude" / name
        try:
            if HOOK_COMMAND in p.read_text():
                return True
        except OSError:
            pass
    return (Path(root) / LEDGER).exists()


CONFIG = Path(".akf") / "config.json"


def _settings(root: str, key: str) -> List[str]:
    """The strings listed under ``receipts.<key>`` in .akf/config.json, or none."""
    try:
        values = json.loads((Path(root) / CONFIG).read_text(encoding="utf-8"))["receipts"][key]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [v for v in values if isinstance(v, str)] if isinstance(values, list) else []


def _add_setting(root: str, key: str, value: str, known: List[str]) -> bool:
    """Append ``value`` to ``receipts.<key>`` unless it is in ``known``.

    Raises ValueError, leaving the file untouched, when the file is damaged.
    """
    path = Path(root) / CONFIG
    config: dict = {}
    if path.exists():
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError(f"{CONFIG} is not valid JSON; left untouched") from None
    section = config.setdefault("receipts", {}) if isinstance(config, dict) else None
    values = section.setdefault(key, []) if isinstance(section, dict) else None
    if not isinstance(values, list):
        raise ValueError(f"{CONFIG} has an unexpected layout; left untouched")
    if value in known:
        return False
    values.append(value)
    _prepare_folder(path.parent)
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def project_checks(root: str) -> List[str]:
    """The project's own check commands, from ``receipts.checks`` in .akf/config.json.

    The hook reads this on every command, so a missing or damaged file means none.
    """
    return [c for c in map(_normal_check, _settings(root, "checks")) if c]


def add_check(root: str, command: str) -> Tuple[str, bool]:
    """Record ``command`` from now on. Returns (command as stored, newly added).

    Raises ValueError, leaving the file untouched, when it cannot be stored.
    """
    check = _normal_check(command)
    if not check:
        raise ValueError("give the command to record, for example ./smoke.sh")
    if re.search(r"['\"|&;<>()`$\n]", command.strip()):
        raise ValueError("give one plain command, without quotes, variables, pipes or &&. "
                         "Extra arguments are matched anyway: ./smoke.sh also covers ./smoke.sh --env staging")
    if detect_run(check):
        return check, False
    return check, _add_setting(root, "checks", check, project_checks(root))


def nothing_found(root: str, match: Optional[str] = None) -> str:
    """Why --last or --history has nothing to show."""
    last = last_line(root) if match else None
    if last is None:
        return "No receipts yet. Install the hook: akf receipts --install"
    return (f"No recorded run contains {_printable(match or '')!r}.\n"
            f"Latest recorded run: {last}\n"
            "If that command did run, AKF may not know it is a check. Record it from now on:\n"
            '  akf receipts --record "<command>"')


def _prepare_folder(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    gitignore = folder / ".gitignore"
    # Receipts hold local commands; keep the whole .akf/ folder out of git
    # (including this file, so `git status` stays clean) unless opted in.
    if not gitignore.exists() or gitignore.read_text() == _LEGACY_GITIGNORE:
        gitignore.write_text(_GITIGNORE)


def append_receipt(root: str, receipt: dict, ledger: Path = LEDGER) -> Path:
    path = Path(root) / ledger
    _prepare_folder(path.parent)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(receipt, separators=(",", ":"), ensure_ascii=False) + "\n")
    return path


def read_ledger(root: str, ledger: Path = LEDGER) -> List[dict]:
    path = Path(root) / ledger
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def handle_hook(payload: dict) -> Optional[dict]:
    """Process a PostToolUse / PostToolUseFailure payload for the Bash tool.

    Appends a receipt for verification runs and returns hook output (extra
    context for the agent) when a run printed failures but exited 0.
    Returns None when there is nothing to say.
    """
    from .agent_logs import normalize_hook

    if payload.get("hook_event_name") == "ConfigChange":
        save_settings_change(payload)
        return None
    run = normalize_hook(payload)
    if run is None:
        return None
    cmd, event = run.cmd, run.event
    cwd = run.cwd or os.getcwd()
    root = repo_root_of(cwd)
    shape = detect_run(cmd, project_checks(root) if root else ())
    if shape is None:
        return None
    exit_code = run.exit_code
    if exit_code is None:
        # The agent's hook gave no exit code. Judge a masked run by its output
        # (a pipe makes it exit 0); otherwise record the run as unknown.
        result, fail_line = judge_output(0, True, run.output) if shape.masked else ("unknown", None)
    else:
        result, fail_line = judge_output(exit_code, shape.masked, run.output)

    if root:
        tree = tree_hash(root)
        append_receipt(root, make_receipt(cmd, exit_code, shape, result, tree,
                                          run.session or None, agent=run.agent,
                                          changed=changed_files(root, tree)))
    if result == "fail_masked" and run.agent in ("claude-code", "gemini-cli"):
        if shape.masked:
            why = "its exit status was hidden by a pipe"
            fix = "re-run with `set -o pipefail` or without the pipe"
        else:
            why = "it exited 0, so the test script itself hides failures"
            fix = "check the script (e.g. `|| true` in package.json) and run the test runner directly"
        return {"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": (
                f"akf receipts: this verification run reported success but its output shows "
                f"failures ({why}): {fail_line or 'failure marker in output'}. Do not report it "
                f"as passing; {fix}."),
        }}
    return None


# ---------------------------------------------------------------------------
# Changes to Claude Code's settings during a session
# ---------------------------------------------------------------------------

SETTINGS_CHANGES = Path(".akf") / "settings-changes.jsonl"
_RECEIPT_EVENTS = ("PostToolUse", "PostToolUseFailure")
_SETTINGS_SOURCES = {"project_settings": "settings.json", "local_settings": "settings.local.json"}


def _covers_bash(matcher) -> bool:
    if not matcher or matcher == "*":
        return True
    try:
        return bool(re.fullmatch(str(matcher), "Bash")) or "Bash" in re.split(r"[|,\s]+", str(matcher))
    except re.error:
        return False


def _has_receipt_hook(settings: dict, event: str) -> bool:
    hooks = settings.get("hooks")
    entries = hooks.get(event) if isinstance(hooks, dict) else None
    return any(HOOK_COMMAND in str(h.get("command") or "")
               for e in (entries if isinstance(entries, list) else [])
               if isinstance(e, dict) and _covers_bash(e.get("matcher"))
               for h in (e.get("hooks") or []) if isinstance(h, dict))


def recording_state(folder: str, plugin: bool = False) -> str:
    """Do Claude Code's settings record receipts for sessions started in ``folder``:
    on, partly, off or unknown?

    Reads the local, project and user settings (strongest first). ``plugin``: the
    AKF plugin brings the hook, so it need not be named in them. ``unknown`` when
    one of them is not valid JSON. Managed settings are not read.
    """
    found = []
    for path in (Path(folder) / ".claude" / "settings.local.json", Path(folder) / ".claude" / "settings.json",
                 Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        except ValueError:
            return "unknown"
        if not isinstance(data, dict):
            return "unknown"
        found.append(data)
    if next((d["disableAllHooks"] for d in found if "disableAllHooks" in d), False):
        return "off"
    if plugin:
        enabled: dict = {}
        for data in reversed(found):
            if isinstance(data.get("enabledPlugins"), dict):
                enabled.update(data["enabledPlugins"])
        if not any(name.split("@")[0] == "akf" and on is False for name, on in enabled.items()):
            return "on"
    n = sum(any(_has_receipt_hook(d, event) for d in found) for event in _RECEIPT_EVENTS)
    return ("off", "partly", "on")[n]


def save_settings_change(payload: dict) -> Optional[dict]:
    """Save that Claude Code's project settings changed, and if receipts are still on.

    Several open sessions, or the plugin next to an installed hook, report the same
    edit; it is saved once.
    """
    name = _SETTINGS_SOURCES.get(str(payload.get("source") or ""))
    root = repo_root_of(payload.get("cwd") or os.getcwd()) if name else None
    if not name or not root:
        return None
    path = Path(payload.get("file_path") or Path(root) / ".claude" / name)
    try:
        shown = Path(os.path.realpath(path)).relative_to(os.path.realpath(root)).as_posix()
    except ValueError:
        shown = f".claude/{name}"
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        digest = "missing"
    plugin = bool(os.environ.get("CLAUDE_PLUGIN_ROOT"))
    state = recording_state(str(path.parent.parent), plugin)
    last = next((c for c in reversed(settings_changes(root)) if c["file"] == shown), None)
    # The plugin may still record what the settings file no longer does.
    if last and last["content"] == digest and not (state == "on" and last["receipts"] != "on"):
        return None
    meta = {"writer": "akf-hook", "file": shown, "content": digest, "receipts": state, "plugin": plugin}
    if payload.get("session_id"):
        meta["session"] = payload["session_id"]
    unit = {
        "v": "1.0", "agent": "claude-code",
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "claims": [{"c": f"{shown} changed during a session", "t": 1.0, "evidence": [{
            "type": "other", "detail": f"reported by Claude Code (ConfigChange); receipts={state}"}]}],
        "meta": meta,
    }
    append_receipt(root, unit, SETTINGS_CHANGES)
    return unit


def settings_changes(root: str) -> List[dict]:
    """Saved settings changes, oldest first: file, content, receipts, plugin, session, at."""
    out: List[dict] = []
    for r in read_ledger(root, SETTINGS_CHANGES):
        meta = r.get("meta") if isinstance(r, dict) else None
        if not isinstance(meta, dict) or not isinstance(meta.get("file"), str):
            continue
        change = {"file": meta["file"], "content": meta.get("content"), "receipts": meta.get("receipts"),
                  "plugin": bool(meta.get("plugin")), "session": meta.get("session"), "at": str(r.get("at", ""))}
        if out and (out[-1]["file"], out[-1]["content"]) == (change["file"], change["content"]):
            out.pop()  # the same edit, reported again with a better answer
        out.append(change)
    return out


def recording_warning(root: str) -> Optional[str]:
    """One line when a settings change during a session stopped receipts, and they are still off."""
    changes = settings_changes(root)
    if not changes or changes[-1]["receipts"] not in ("off", "partly"):
        return None
    now = recording_state(str((Path(root) / changes[-1]["file"]).parent.parent), changes[-1]["plugin"])
    if now not in ("off", "partly"):
        return None
    # The edit that turned them off, not a later one that left them off.
    first = changes[-1]
    for c in reversed(changes):
        if c["receipts"] not in ("off", "partly"):
            break
        first = c
    what = "Receipts are off" if now == "off" else "Receipts are partly off"
    return (f"{what}: {_printable(first['file'])} was changed during a session {_ago(first['at'])}. "
            f"Later Claude Code runs {'are' if now == 'off' else 'may be'} missing here. "
            "Check that file, or turn them on: akf receipts --install")


_STATE_TEXT = {"on": "receipts still on", "partly": "receipts PARTLY OFF", "off": "receipts OFF"}


def _change_line(change: dict, latest_session: Optional[str]) -> str:
    state = _STATE_TEXT.get(change["receipts"], "cannot tell if receipts are on")
    other = "" if change["session"] == latest_session else " · other session"
    return f"settings changed · {_printable(change['file'])} · {state} · {_ago(change['at'])}{other}"


def _ago(iso: str) -> str:
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return "?"
    secs = max(0, int((datetime.now(timezone.utc) - then).total_seconds()))
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= n:
            return f"{secs // n}{unit} ago"
    return f"{secs}s ago"


def _receipt_fields(r: dict) -> Tuple[str, int, str, str, str]:
    claim = (r.get("claims") or [{}])[0]
    ev = (claim.get("evidence") or [{}])[0]
    cmd = (ev.get("replay") or {}).get("command", claim.get("c", "?"))
    m = re.search(r"exit=(\d+)", ev.get("detail", ""))
    meta = r.get("meta") or {}
    # Again on the way out: older receipts were saved with fewer rules.
    return redact(cmd), int(m.group(1)) if m else -1, meta.get("result", "?"), meta.get("tree") or "", r.get("at", "")


def last_status(root: str, match: Optional[str] = None) -> Tuple[Optional[str], int]:
    """(one-line summary, exit code) for the latest receipt.

    Exit 0 only when the run passed with an honest exit status and its tree
    is the current tree; 1 when it failed, was masked, or the tree moved;
    2 when there are no receipts.
    """
    receipts = [r for r in read_ledger(root)
                if not match or match in _receipt_fields(r)[0]]
    if not receipts:
        return None, 2
    _, _, result, tree, _ = _receipt_fields(receipts[-1])
    line = last_line(root, match)
    ok = result == "pass" and bool(tree) and tree == tree_hash(root)
    return line, 0 if ok else 1


def last_line(root: str, match: Optional[str] = None) -> Optional[str]:
    """One line: the latest receipt (optionally matching ``match``) vs the current tree."""
    receipts = [r for r in read_ledger(root)
                if not match or match in _receipt_fields(r)[0]]
    if not receipts:
        return None
    cmd, exit_code, result, tree, at = _receipt_fields(receipts[-1])
    current = tree_hash(root)
    if tree and current == tree:
        state = f"tree {tree[:7]} (current)"
    elif tree:
        state = f"tree {tree[:7]} (STALE: working tree changed since)"
    else:
        state = "tree unknown"
    masked = " · MASKED" if result in ("fail_masked", "pass_masked", "masked_unknown") else ""
    return f"{cmd} · exit {exit_code}{masked} · {result} · {state} · {_ago(at)}"


def _printable(path: str) -> str:
    # A file name may contain control characters; never send them to the terminal.
    return "".join(c if c.isprintable() else "?" for c in path)


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def group_by_folder(files: List[dict], max_groups: int = 10) -> List[Tuple[str, Dict[str, int]]]:
    """(folder, {change: count}) for a long file list, largest folder first.

    Uses the most detailed folder depth that fits in ``max_groups`` rows. Top-level
    folders are never merged, so the result can be longer than ``max_groups``.
    """
    folders = [f.get("path", "?").split("/")[:-1] for f in files]
    depth = max((len(d) for d in folders), default=0)
    while depth > 1 and len({tuple(d[:depth]) for d in folders}) > max_groups:
        depth -= 1
    groups: Dict[str, Dict[str, int]] = {}
    for f, d in zip(files, folders):
        name = "/".join(d[:depth]) + "/" if d else "(top level)"
        counts = groups.setdefault(name, {})
        change = f.get("change", "?")
        counts[change] = counts.get(change, 0) + 1
    return sorted(groups.items(), key=lambda g: (-sum(g[1].values()), g[0]))


def _file_lines(files: List[dict], total: int, max_files: int, all_files: bool) -> List[str]:
    if all_files or total <= max_files:
        lines = [f"      {f.get('change', '?'):<8}  {_printable(f.get('path', '?'))}" for f in files]
    else:
        groups = group_by_folder(files, max_files)
        lines = []
        for name, counts in groups[:max_files]:
            detail = ", ".join(f"{n} {change}" for change, n in sorted(counts.items()))
            lines.append(f"      {sum(counts.values()):>4}  {_printable(name)}  ({detail})")
        rest = groups[max_files:]
        if rest:
            n = sum(sum(counts.values()) for _, counts in rest)
            lines.append(f"      {n:>4}  in {_plural(len(rest), 'more folder')}")
    if total > len(files):
        lines.append(f"      ... and {total - len(files)} more (a receipt names at most {MAX_FILES})")
    return lines


# Summary order: what needs attention first.
_SUMMARY = (("fail", "failed"), ("fail_masked", "printed failures but exited 0"),
            ("masked_unknown", "hid the result"), ("unknown", "unknown"),
            ("pass_masked", "looked passed, exit code hidden"), ("pass", "passed"))


def session_summary(receipts: List[dict]) -> List[str]:
    """Two lines on the session of the latest receipt: results, then files changed.

    Only ``receipts`` are counted. With no session id on the latest one, it
    summarises the receipts that have none either.
    """
    if not receipts:
        return []
    session = (receipts[-1].get("meta") or {}).get("session")
    runs = [r for r in receipts if (r.get("meta") or {}).get("session") == session]
    counts: Dict[str, int] = {}
    paths = set()
    unnamed = unrecorded = 0
    for r in runs:
        meta = r.get("meta") or {}
        result = meta.get("result", "unknown")
        counts[result] = counts.get(result, 0) + 1
        files = meta.get("files")
        if files is None:
            unrecorded += 1
            continue
        paths.update(f.get("path", "?") for f in files)
        unnamed += max(0, meta.get("files_total", len(files)) - len(files))
    known = dict(_SUMMARY)
    parts = [f"{counts[k]} {label}" for k, label in _SUMMARY if counts.get(k)]
    parts += [f"{n} {k}" for k, n in counts.items() if k not in known]
    name = "Latest session" if session else "Runs with no session recorded"
    lines = [f"{name}: {_plural(len(runs), 'run')} · " + " · ".join(parts)]
    if unrecorded == len(runs):
        lines.append("  files: not recorded")
    else:
        # Past the per-receipt cap the names are gone, so only a minimum is known.
        text = ("at least " if unnamed else "") + _plural(len(paths), "different file")
        text += " changed before these runs"
        if unrecorded:
            text += f" (not recorded for {_plural(unrecorded, 'run')})"
        lines.append(f"  {text}")
    return lines


_NEARBY = timedelta(hours=1)


def _shared_with_other_sessions(receipts: List[dict]) -> List[bool]:
    """For each receipt of the whole ledger: may its file list mix sessions?

    A list holds every change in the folder since the previous receipt, whoever
    made it. So it may be mixed when that receipt came from another session, or
    when another session's next receipt follows within an hour (that session was
    probably already editing). A session that never ran a check leaves no trace,
    and subagents share their parent's session, so neither is noticed.
    """
    def info(r):
        try:
            at = datetime.fromisoformat(r.get("at", "").replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            at = None
        return (r.get("meta") or {}).get("session"), at

    infos = [info(r) for r in receipts]
    out = []
    for i, (session, at) in enumerate(infos):
        before = infos[i - 1][0] if i else None
        after, after_at = infos[i + 1] if i + 1 < len(infos) else (None, None)
        near = (at is not None and after_at is not None
                and (at.tzinfo is None) == (after_at.tzinfo is None)
                and after_at - at <= _NEARBY)
        out.append(bool(session) and (bool(before) and before != session
                                      or bool(after) and after != session and near))
    return out


def history_lines(root: str, match: Optional[str] = None, limit: int = 20,
                  max_files: int = 10, all_files: bool = False) -> List[str]:
    """A summary of the latest session, then the latest ``limit`` receipts, oldest
    first, each with the files changed before it.

    More than ``max_files`` files are grouped by folder unless ``all_files``. The
    summary covers the whole session, including runs older than ``limit``.
    """
    ledger = read_ledger(root)
    pairs = [(r, mixed) for r, mixed in zip(ledger, _shared_with_other_sessions(ledger))
             if not match or match in _receipt_fields(r)[0]]
    if not pairs:
        return []
    receipts = [r for r, _ in pairs]
    lines = session_summary(receipts)
    if match:
        lines[0] += f" (only commands containing {_printable(match)!r})"
    lines.append("")
    latest = (receipts[-1].get("meta") or {}).get("session")
    grouped = False
    if any(mixed and (r.get("meta") or {}).get("session") == latest
           and (r.get("meta") or {}).get("files") is not None for r, mixed in pairs):
        lines.insert(-1, "  Other sessions ran in this folder too, so these files may include their changes")
    shown_pairs = pairs[-limit:]
    # Settings changes belong to no command, so --match leaves them out.
    oldest = "" if len(pairs) <= limit else _receipt_fields(shown_pairs[0][0])[4]
    changes = [] if match else [c for c in settings_changes(root) if c["at"] >= oldest]
    for r, mixed in shown_pairs:
        cmd, exit_code, result, _, at = _receipt_fields(r)
        while changes and changes[0]["at"] < at:
            lines.append(_change_line(changes.pop(0), latest))
        meta = r.get("meta") or {}
        shown = " ".join(cmd.split())
        shown = shown if len(shown) <= 100 else shown[:97] + "..."
        other = "" if meta.get("session") == latest else " · other session"
        lines.append(f"{result} · exit {'?' if exit_code < 0 else exit_code} · {shown} · {_ago(at)}{other}")
        files = meta.get("files")
        if files is None:
            lines.append("    files: not recorded")
            continue
        total = meta.get("files_total", len(files))
        since = "last commit" if meta.get("files_since") == "last_commit" else "previous receipt"
        note = " (another session ran here too: may include its changes, or miss some)" if mixed else ""
        if not total:
            lines.append(f"    no files changed since the {since}{note}")
            continue
        lines.append(f"    {_plural(total, 'file')} changed since the {since}{note}:")
        lines += _file_lines(files, total, max_files, all_files)
        grouped = grouped or (total > max_files and not all_files)
    lines += [_change_line(c, latest) for c in changes]
    if grouped:
        lines += ["", "Long lists are grouped by folder. Every file: akf receipts --history --files"]
    return lines


# ---------------------------------------------------------------------------
# Checks done by hand
# ---------------------------------------------------------------------------

CHECKED = Path(".akf") / "checked.jsonl"
MAX_NOTE = 200


def save_checked(root: str, note: str) -> str:
    """Save a check a person did by hand, with the code as it is now.

    Returns the note as stored. Raises ValueError when there is nothing to save,
    or when git cannot say which version of the code this is.
    """
    note = " ".join(redact(note).split())
    if not note:
        raise ValueError('say what you checked, for example "signup to checkout works"')
    if len(note) > MAX_NOTE:
        raise ValueError(f"keep it to one short line (at most {MAX_NOTE} characters)")
    tree = tree_hash(root)
    if tree is None:
        raise ValueError("git cannot say which version of the code this is "
                         "(for example in the middle of a merge). Try again after that")
    append_receipt(root, {
        "v": "1.0",
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "claims": [{"c": note, "t": 0.7, "evidence": [{
            "type": "other", "detail": "checked by hand; the person's own word, not a recorded run"}]}],
        "meta": {"writer": "akf-checked", "tree": tree},
    }, CHECKED)
    return note


def shared_paths(root: str) -> List[str]:
    """Files and folders the project named as shared code (``receipts.shared``)."""
    return [p for p in (s.strip().strip("/") for s in _settings(root, "shared")) if p]


def add_shared(root: str, path: str) -> Tuple[str, bool]:
    """Name a file or folder as shared code. Returns (path from the root, newly added)."""
    if not path.strip():
        raise ValueError("give a file or folder, for example src/login.ts")
    full = os.path.abspath(path.strip())
    try:
        rel = os.path.relpath(full, os.path.realpath(root)).replace(os.sep, "/")
    except ValueError:  # another drive on Windows
        rel = ".."
    if rel == "." or rel.split("/")[0] in ("..", ".git", ".akf"):
        raise ValueError("give a file or folder inside this project, for example src/login.ts")
    if not os.path.lexists(full):
        raise ValueError(f"{_printable(rel)} does not exist")
    # Also catches a different spelling (Login.ts) on a case-insensitive disk.
    if not _git(root, "--literal-pathspecs", "ls-files", "--cached", "--others",
                "--exclude-standard", "--", rel):
        raise ValueError(f"git does not see {_printable(rel)} (ignored, empty, or spelled differently), "
                         "so AKF could not tell when it changes")
    return rel, _add_setting(root, "shared", rel, shared_paths(root))


def _is_shared(path: str, shared: List[str]) -> bool:
    return any(path == s or path.startswith(s + "/") for s in shared)


def checked_lines(root: str, match: Optional[str] = None, limit: int = 10,
                  max_files: int = 10, all_files: bool = False) -> Tuple[List[str], int]:
    """Each check done by hand (its latest time), and the files changed since.

    Returns (lines, exit code): 0 when nothing changed since any of them, 1 when
    something did or git cannot say, 2 when there are none. It never says a check
    still holds: only what changed.
    """
    latest: Dict[str, Tuple[str, dict]] = {}
    for r in read_ledger(root, CHECKED):
        try:
            note, tree = redact(str(r["claims"][0]["c"])), str(r["meta"]["tree"])
        except (KeyError, IndexError, TypeError):
            continue
        if match and match.casefold() not in note.casefold():
            continue
        latest.pop(note.casefold(), None)  # move a repeated check to the end
        latest[note.casefold()] = (note, {"tree": tree, "at": str(r.get("at", ""))})
    if not latest:
        return [], 2
    shared = shared_paths(root)
    now = tree_hash(root)
    lines: List[str] = []
    code = 0
    hint = False
    for note, check in list(reversed(list(latest.values())))[:limit]:
        if lines:
            lines.append("")
        lines.append(f"{_printable(note)} · checked by hand {_ago(check['at'])}")
        files = [] if now == check["tree"] else (_diff_trees(root, check["tree"], now) if now else None)
        if files is None:
            code = 1
            lines.append("  cannot tell what changed since: " + (
                "git no longer has that version. Check it again" if now
                else "git cannot read the current version (for example in the middle of a merge)"))
            continue
        # AKF's own folder is not the project's code, even when it is committed.
        files = [f for f in files if not f["path"].startswith(".akf/")]
        if not files:
            lines.append("  no files changed since")
            continue
        code = 1
        touched = [f for f in files if _is_shared(f["path"], shared)]
        lines.append(f"  {_plural(len(files), 'file')} changed since:")
        lines += _file_lines(files, len(files), max_files, all_files)
        if touched:
            names = ", ".join(_printable(f["path"]) for f in touched[:3])
            more = f" and {len(touched) - 3} more" if len(touched) > 3 else ""
            lines.append(f"  Shared code changed: {names}{more}. Redo the whole flow")
        else:
            lines.append("  Redo the parts these files touch")
            hint = hint or not shared
    if len(latest) > limit:
        lines += ["", f"{_plural(len(latest) - limit, 'older check')} not shown. Narrow it: --match <text>"]
    if hint:
        lines += ["", "Does any of this code affect the whole flow, like login? Name it once:",
                  "  akf receipts --shared <file or folder>"]
    return lines, code


def pr_block(root: str, limit: int = 8) -> Optional[str]:
    """Markdown table of the latest receipt per command, for a PR body."""
    latest: Dict[str, dict] = {}
    for r in read_ledger(root):
        latest[_receipt_fields(r)[0]] = r
    if not latest:
        return None
    current = tree_hash(root)
    rows = []
    for r in sorted(latest.values(), key=lambda x: x.get("at", ""), reverse=True)[:limit]:
        cmd, exit_code, result, tree, at = _receipt_fields(r)
        where = "current tree" if tree and tree == current else (f"`{tree[:7]}` (changed since)" if tree else "unknown")
        cell = cmd.replace("|", "\\|")
        rows.append(f"| `{cell}` | {exit_code} | {result} | {where} | {_ago(at)} |")
    warning = recording_warning(root)
    return "\n".join([
        "### Verification receipts",
        "Recorded by a local hook from the harness, not from the agent's summary. Unsigned: re-run to confirm.",
        "",
        *([f"**{warning}**", ""] if warning else []),
        "| command | exit | result | tree | when |",
        "|---|---|---|---|---|",
        *rows,
        "",
        "<sub>[akf receipts](https://github.com/HMAKT99/AKF#receipts) · AKF format · "
        "re-run any row with the command shown</sub>",
    ])


# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------

HOOK_COMMAND = "akf hook receipt"
STANZA_BEGIN = "<!-- akf:receipts:begin -->"
STANZA_END = "<!-- akf:receipts:end -->"
STANZA = f"""{STANZA_BEGIN}
## Verification receipts

A hook records every test, type-check, lint and build run in `.akf/receipts.jsonl`
(the harness writes it, not the agent). Before saying tests pass, check that the
latest receipt is exit 0 against the current tree:

    akf receipts --last

For a pull request, include the output of `akf receipts --pr` in the description.
{STANZA_END}"""


def install(root: str) -> List[str]:
    """Add the receipt hook to .claude/settings.json and the stanza to AGENTS.md."""
    messages = []
    settings_path = Path(root) / ".claude" / "settings.json"
    settings: dict = {}
    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text())
        except ValueError:
            return [f"skipped   {settings_path} is not valid JSON; left untouched"]
    before = json.dumps(settings)
    hooks = settings.setdefault("hooks", {})
    for event, matcher, what in (("PostToolUse", "Bash", "receipt"), ("PostToolUseFailure", "Bash", "receipt"),
                                 ("ConfigChange", "|".join(_SETTINGS_SOURCES), "settings-change")):
        entries = hooks.setdefault(event, [])
        present = any(HOOK_COMMAND in (h.get("command") or "")
                      for e in entries for h in (e.get("hooks") or []))
        if present:
            messages.append(f"claude    {event} {what} hook already installed")
            continue
        entries.append({"matcher": matcher,
                        "hooks": [{"type": "command", "command": HOOK_COMMAND}]})
        messages.append(f"claude    {event} {what} hook -> .claude/settings.json")
    if json.dumps(settings) != before:  # a needless write would look like a change to open sessions
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(settings, indent=2) + "\n")

    messages += _install_other_agents(root)

    agents = Path(root) / "AGENTS.md"
    text = agents.read_text() if agents.exists() else ""
    if STANZA_BEGIN in text and STANZA_END in text:
        before, rest = text.split(STANZA_BEGIN, 1)
        updated = before + STANZA + rest.split(STANZA_END, 1)[1]
        action = "unchanged" if updated == text else "refreshed"
    else:
        updated = (text.rstrip("\n") + "\n\n" if text.strip() else "") + STANZA + "\n"
        action = "added" if text else "created"
    if updated != text:
        agents.write_text(updated)
    messages.append(f"rules     AGENTS.md receipts stanza ({action})")
    return messages


def iter_findings(report: AuditReport, what: str) -> Iterable[Finding]:
    return {"masked": report.printed_failures_exit_0, "stale": report.stale_claims,
            "docs": report.doc_refs}[what]


__all__ = [
    "AuditReport", "Finding", "RunShape", "audit", "append_receipt", "changed_files",
    "dead_doc_refs",
    "default_log_dir", "detect_run", "find_claims", "handle_hook", "history_lines", "install",
    "iter_findings", "judge_output", "last_line", "last_status", "make_receipt", "pr_block",
    "hook_installed", "project_slug", "read_ledger", "recording_state", "recording_warning", "redact", "repo_root_of", "save_settings_change", "settings_changes", "tree_hash",
]


SUPPORTED_AGENTS = ("Claude Code, Codex, Cursor, Antigravity, Gemini CLI, Qwen Code, Kimi CLI, "
                    "Kimi Code, iFlow CLI, Qoder, CodeBuddy, TRAE CLI, Kiro, GitHub Copilot "
                    "(VS Code and CLI), Cline, Roo Code, Kilo Code, OpenCode, Crush, Zed, "
                    "Factory Droid, Auggie, Continue, Amp (local threads) and Goose")


def agents_label(report: AuditReport) -> str:
    """'Claude Code' or 'Claude Code + Cursor' for the audit header."""
    names = sorted(report.agents, key=lambda a: -report.agents[a]) or ["Coding agent"]
    return " + ".join(names)


def _merge_json(path: Path, update) -> Optional[str]:
    """Load JSON at ``path`` (or {}), apply ``update``; write it back if changed.
    Returns 'added', 'already installed' or None when the file isn't valid JSON."""
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text() or "{}")
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
    before = json.dumps(data, sort_keys=True)
    update(data)
    if json.dumps(data, sort_keys=True) == before:
        return "already installed"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return "added"


def _install_other_agents(root: str) -> List[str]:
    """Live receipts for agents whose hook config is documented: Cursor
    (postToolUse carries the exit code) and Gemini CLI (AfterTool). Only for
    agents that are installed here or already configured in this repo."""
    from . import agent_logs

    out: List[str] = []
    r = Path(root)
    if (r / ".cursor").is_dir() or agent_logs._cursor_user_dir():
        def cur(d):
            d.setdefault("version", 1)
            entries = d.setdefault("hooks", {}).setdefault("postToolUse", [])
            if not any(HOOK_COMMAND in str(e.get("command", "")) for e in entries if isinstance(e, dict)):
                entries.append({"command": HOOK_COMMAND})
        res = _merge_json(r / ".cursor" / "hooks.json", cur)
        out.append(f"cursor    postToolUse receipt hook -> .cursor/hooks.json ({res})" if res
                   else "skipped   .cursor/hooks.json is not valid JSON; left untouched")
    if (r / ".gemini").is_dir() or (agent_logs._home() / ".gemini").is_dir():
        def gem(d):
            entries = d.setdefault("hooks", {}).setdefault("AfterTool", [])
            if not any(HOOK_COMMAND in str(h.get("command", "")) for e in entries if isinstance(e, dict)
                       for h in e.get("hooks") or []):
                entries.append({"matcher": "run_shell_command",
                                "hooks": [{"type": "command", "command": HOOK_COMMAND}]})
        res = _merge_json(r / ".gemini" / "settings.json", gem)
        out.append(f"gemini    AfterTool receipt hook -> .gemini/settings.json ({res})" if res
                   else "skipped   .gemini/settings.json is not valid JSON; left untouched")
    return out
