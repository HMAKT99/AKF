---
akf:
  v: "1.0"
  claims:
    - c: Trust metadata for README.md
      t: 0.7
      id: 14462d4e
      src: unspecified
      tier: 5
      ver: false
      ai: true
      evidence:
        - type: test_pass
          detail: "site build OK; 21/21 tests passed for both films and the page layout at 1280, 768 and 390px"
          at: "2026-12-27T10:22:58.669570+00:00"
          metrics:
            tests_passed: 21.0
            tests_total: 21.0
  id: "akf-ad9bd8df4aa4"
  agent: "claude-code"
  at: "2026-12-27T10:22:58.669981+00:00"
  label: public
  inherit: true
  ext: false
  hash: "sha256:10a380b07b67d658"
  meta:
    content_hash: "sha256:291c49d0931589b5"
  sv: "1.1"
---
<p align="center">
  <img src="https://img.shields.io/badge/format-.akf-blue?style=for-the-badge" alt="AKF Format" />
</p>

<p align="center">
  <a href="https://github.com/HMAKT99/AKF/stargazers"><img src="https://img.shields.io/github/stars/HMAKT99/AKF?style=flat-square&color=yellow" alt="Stars" /></a>
  <a href="https://www.npmjs.com/package/akf-format"><img src="https://img.shields.io/npm/v/akf-format?style=flat-square&label=npm" /></a>
  <a href="https://www.npmjs.com/package/akf-format"><img src="https://img.shields.io/npm/dw/akf-format?style=flat-square&label=npm%20downloads" /></a>
  <a href="https://github.com/HMAKT99/AKF/actions"><img src="https://img.shields.io/github/actions/workflow/status/HMAKT99/AKF/ci.yml?style=flat-square&label=CI" /></a>
  <a href="https://github.com/HMAKT99/AKF/blob/main/.github/akf-badge.json"><img src="https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FHMAKT99%2FAKF%2Fmain%2F.github%2Fakf-badge.json&style=flat-square" alt="AKF trust" /></a>
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" />
  <a href="https://akf.dev"><img src="https://img.shields.io/badge/docs-akf.dev-blue?style=flat-square" /></a>
  <a href="https://stackshare.io/akf-the-ai-native-file-format"><img src="https://img.shields.io/badge/stackshare-listed-blue?style=flat-square" /></a>
</p>

<h1 align="center">AKF — The AI Native File Format</h1>

<p align="center">
  <strong>EXIF for AI: what was done, what was verified, and by whom, carried inside the file.</strong><br/>
  <code>akf receipts</code> shows which of your coding agent's "tests pass" were real.<br/>
  Works with 25 coding agents, any model. Local, nothing uploaded.
</p>

<p align="center">
  <a href="https://akf.dev/#intro"><img src="docs/images/intro.jpg" alt="Watch the film: Introducing AKF, the AI native file format" width="760" /></a>
  <br/><sub><a href="https://akf.dev/#intro">▶ Watch the film: Introducing AKF (31 seconds)</a></sub>
</p>

<p align="center">
  <img src="docs/images/demo.gif" alt="akf receipts: audit your coding agents' test runs, then share the numbers" width="760" />
</p>

<p align="center">
  <a href="https://github.com/HMAKT99/AKF">⭐ Star on GitHub</a> ·
  <a href="https://akf.dev">Website</a> ·
  <a href="https://huggingface.co/spaces/HANAKT19/is-this-ai-generated">🛡️ Is This AI-Generated?</a> ·
  <a href="https://huggingface.co/spaces/HANAKT19/eu-ai-act-check">🇪🇺 Compliance Check</a> ·
  <a href="https://huggingface.co/spaces/HANAKT19/ai-trust-report-card">📊 Repo Scanner</a>
</p>

<p align="center">
  <a href="#receipts">Receipts</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#for-ai-agents">AI Agents</a> ·
  <a href="#mcp-server">MCP Server</a> ·
  <a href="#skills">Agent Skills</a> ·
  <a href="#cli">CLI</a> ·
  <a href="https://akf.dev">Website</a>
</p>

---

## Receipts

<p align="center">
  <a href="https://akf.dev/#film"><img src="docs/images/film.jpg" alt="Receipts deep dive in 32 seconds: from one hidden test failure to the AI native file format" width="700" /></a>
  <br/><sub><a href="https://akf.dev/#film">▶ Deep dive: receipts in one zoom out (32 seconds)</a></sub>
</p>

<p align="center">
  <img src="docs/images/receipts-card.png" alt="My AI coding agents, audited: 1,454 test and build runs, 91% hid their own exit code, 233 printed failures but exited 0" width="700" />
  <br/><sub>The maker's own audit across 14 projects, 23 December 2026. Make yours with <code>pipx run akf receipts --share</code>.</sub>
</p>

What did your coding agent *claim*, and what did it *actually run*? One command, no setup, nothing sent anywhere:

```console
$ pipx run akf receipts        # or: uvx akf receipts — reads this repo's coding-agent logs
Claude Code logs for this repo: 3 sessions, 2026-11-19 → 2026-12-10

  Verification runs ............................ 120
    exit status hidden (pipe or ||, no pipefail)  120 (100%)
    printed failures but exited 0 ............... 15   → akf receipts --show masked
  "tests pass" claims after code changed since
    the last passing run (preview, check each) .. 0
  Agent-doc paths deleted from the repo ......... 0
```

`npm test | grep Tests` exits with `grep`'s status, not the tests'. Above, 15 runs printed failures but reported success. (Real output from one project; run it on yours.)

**Works with the coding agents you already use.** It reads the history each one keeps on your machine: Claude Code, Codex, Cursor, Antigravity, Gemini CLI, Qwen Code, Kimi CLI, Kimi Code, iFlow CLI, Qoder, CodeBuddy, TRAE CLI, Kiro, GitHub Copilot (VS Code agent mode and the Copilot CLI), Cline, Roo Code, Kilo Code, OpenCode, Crush, Zed, Factory Droid, Auggie, Continue, Amp (local threads) and Goose. The model doesn't matter: sessions running DeepSeek, GLM, Kimi, Qwen or MiniMax inside any of these are audited the same way. Not supported: Aider (its history keeps no exit codes or command output), and the Trae and Windsurf IDEs (their agent history isn't stored in a readable form).

Checked on real sessions: Claude Code, Cursor and OpenCode. The others are read from each agent's log format as found in its source code. If yours shows 0 runs, [open an issue](https://github.com/HMAKT99/AKF/issues).

Across every project you've used a coding agent in, as a card you can post (counts only: no project names or commands, nothing uploaded):

```bash
pipx run akf receipts --share   # opens the card: download the PNG, post the text
akf receipts --all              # the same audit as a table, all projects
```

Then keep honest records from now on:

```bash
akf receipts --install   # hook records every test/type-check/lint/build run in .akf/receipts.jsonl
                         # (Claude Code; also Cursor and Gemini CLI when they're installed)
akf receipts --last      # pytest -q · exit 0 · pass · tree 3f2a91c (current) · 4m ago
akf receipts --history   # session summary, then the last 20 runs and the files changed before each
                         # (long lists are grouped by folder; add --files for every file)
akf receipts --pr        # Markdown block for the PR: what ran, against which tree
```

Did your real-path check run, not just the unit tests? Ask for it by name:

```bash
akf receipts --last --match test:staging   # OK (exit 0) only if that command passed on the code as it is now
akf receipts --record ./smoke.sh           # AKF doesn't know your script? Record it from now on
```

Do you click through the real flow by hand? Save that in one line, and see later what changed since:

```bash
akf receipts --checked "signup to checkout works"   # save it, with the exact version of the code
akf receipts --checked                              # every file changed since (exit 0 = none)
akf receipts --shared src/login.ts                  # shared code: when it changes, redo the whole flow
```

This is your own word, not a recorded run, so it is kept apart from receipts and never counts as one. It shows what changed, not whether the flow still works. If you never commit the version you checked, git may clean it up after a few weeks, and AKF then says it cannot tell.

AKF knows which command ran, not what data it used: it cannot tell whether test data looks like production. `--record` and `--shared` are saved in `.akf/config.json`, which stays on your computer unless you commit it.

Receipts are written by the hook from the harness record, not from what the model says. They are AKF units, so any tool can read them. They are local, unsigned files: they catch honest mistakes and hidden failures, but an agent with shell access could still edit or forge one. To be sure, re-run the command yourself or in CI. The hook also warns the agent when a run printed failures but exited 0.

## Paste this to your agent

Don't install AKF yourself — let your agent do it. Paste this into Claude Code, Cursor, OpenClaw, or any coding agent:

```
Install AKF (pip install akf, or pipx install akf) and set it up: run `akf init --git-hooks`.
From now on:
- After you create or modify a file, stamp it:
    akf stamp <file> --agent <your-id> --evidence "<what you verified, e.g. 42/42 tests passed>"
- Before building on any existing file, check it first:
    akf check <file>
  OK = fresh stamp with verified evidence, skip re-verification. STALE/LOW/UNSTAMPED = verify before trusting.
If you support MCP, install it (pip install mcp-server-akf) and register: {"mcpServers":{"akf":{"command":"python","args":["-m","mcp_server_akf"]}}}
```

Your agent installs its own provenance layer — and every file it touches carries trust metadata from then on.

## Why agents need this

Agents redo work constantly: re-read files, re-run tests, re-derive conclusions — because nothing tells them what was already verified. A stamp is cached verification state:

```console
# Session 1 — agent fixes auth, tests pass
$ akf stamp auth.py --agent claude-code --evidence "42/42 tests passed"

# Session 2 — tomorrow, any agent, any tool
$ akf check auth.py
OK trust=0.65 agent=claude-code evidence=test_pass age=1d claims=1
# → build on it, skip re-verification

# Someone edits auth.py without re-testing
$ akf check auth.py
STALE trust=0.65 agent=claude-code evidence=test_pass age=1d claims=1 reason=modified_after_stamp
# → re-verify before trusting (exit code 1 — gate CI or hooks on it)
```

Stamps are trail markers agents leave for other agents — across sessions, across tools (Claude Code → Cursor → Copilot), across teams. Humans get the same trail: who made this file, AI or human, was it tested, can we trust it.

| What travels with the file | How |
|------|-----|
| **Trust score** | 0–1 confidence, weighted by evidence and source tier |
| **Verification evidence** | tests passed, type check clean, human reviewed — with timestamps |
| **Source provenance** | SEC filing → analyst → AI agent chain |
| **Compliance** | One command: `akf audit file --regulation eu_ai_act` |

## Don't trust the stamp — re-run it

A signature proves *who* said it; a replay proves it *could have been true*. A stamp can carry a **falsifiable probe recipe**, so the next agent re-verifies the claim instead of trusting the label:

```console
# Stamp with a recipe that can be re-run
$ akf stamp auth.py --agent claude-code --evidence "42/42 tests passed" --replay "pytest -q"

# Later — re-run the probe instead of trusting the stamp
$ akf replay auth.py --run
CONFIRMED inputs=intact

# A dependency moved since the stamp was written
$ akf replay auth.py --run
CONFIRMED_DRIFTED inputs=drifted   # probe still passes, but against a changed world — re-check
```

`REFUTED` when the probe fails, `UNREPLAYABLE` when there's no recipe. This is the answer to "a trusted source can still be wrong": trust stops depending on who signed it, for any claim with a runnable check.

## Quickstart

```bash
pip install akf    # Python
npm install akf-format    # TypeScript / Node.js

akf doctor         # Check your install — detects PATH issues and guides setup
```

> **`akf` command not found?** Run `akf doctor` to auto-detect your setup, or use `python3 -m akf` (always works).
> - Install with pipx: `pipx install akf` (recommended — auto-handles PATH)
> - **Windows:** use `python3 -m akf` or install via `pipx`

```bash
# The core loop — stamp what you verified, check before you trust
akf stamp auth.py --agent claude-code --evidence "42/42 tests passed"
akf check auth.py        # OK trust=0.65 agent=claude-code evidence=test_pass age=0d
```

```python
import akf

# Same loop from Python
akf.stamp_file("auth.py", agent="claude-code", evidence=["42/42 tests passed"])
result = akf.check_file("auth.py")
print(result.summary_line())   # OK trust=0.65 agent=claude-code evidence=test_pass age=0d claims=1

# Embed into Office docs, PDFs, images — any format
akf.embed("report.docx", claims=[...], classification="confidential")

# Audit for compliance (EU AI Act, HIPAA, SOX, GDPR, NIST AI, ISO 42001)
result = akf.audit("report.akf", regulation="eu_ai_act")
print(f"Compliant: {result.compliant}")
```

**TypeScript / Node.js** (`akf-format`):

```typescript
import { create, validate, effectiveTrust, stampFile } from 'akf-format';

// Create a trust-stamped unit from any AI output
const unit = create('Revenue was $4.2B, up 12% YoY', 0.98, {
  source: 'SEC 10-Q',
  agent: 'claude-code',
});

// Validate against the AKF schema
const { valid } = validate(unit);

// Compute effective trust for a claim
const trust = effectiveTrust(unit.claims[0]);
console.log(`valid: ${valid}, score: ${trust.score}, decision: ${trust.decision}`);

// Stamp trust metadata directly into a file (markdown, json, code, …)
stampFile('report.md', { agent: 'claude-code', evidence: 'tests pass' });
```

> Full TypeScript API and more examples: [`typescript/README.md`](typescript/README.md).

## For AI Agents

AKF is designed **agent-first**. One-line APIs for checking, stamping, streaming, and auditing.

```python
import akf

# Check before you trust — can I build on this file without re-verifying?
result = akf.check_file("auth.py")
if result.status == "OK":      # fresh stamp, verified evidence
    ...                        # skip re-verification, save the tokens
# LOW / STALE / UNSTAMPED → verify before trusting

# Stamp with evidence (auto-detected: test_pass, type_check, human_review, etc.)
akf.stamp("Fixed auth bypass", kind="code_change",
          evidence=["42/42 tests passed", "mypy: 0 errors"],
          agent="claude-code", model="claude-sonnet-4-20250514")

# Stream trust metadata in real-time
with akf.stream("output.md", model="gpt-4o") as s:
    for chunk in llm_response:
        s.write(chunk)

# Trust-annotated git commits (uses git notes)
akf.stamp_commit(content="Refactored auth module", kind="code_change",
                 evidence=["all tests pass"], agent="claude-code")
print(akf.trust_log(n=10))  # + ACCEPT  ~ LOW  - REJECT  ? none
```

## Multi-Agent Teams

AKF supports multi-agent orchestration — Claude Agent Teams, Copilot Cowork, Codex multi-agent, and any A2A-compatible platform.

```python
import akf

# Agent-to-agent delegation with trust ceiling
policy = akf.DelegationPolicy(
    delegator="lead-agent", delegate="research-bot",
    trust_ceiling=0.7, allowed_actions=["search", "summarize"]
)
result = akf.delegate(parent_unit, policy)

# Multi-agent streaming session
with akf.TeamStream(["research", "writer", "reviewer"]) as ts:
    ts.write("research", "Found 3 sources", confidence=0.8)
    ts.write("writer", "Drafted summary", confidence=0.75)
    ts.write("reviewer", "Approved with edits", confidence=0.9)
    scores = ts.aggregate()  # per-agent + team trust

# Cross-platform agent identity
card = akf.create_agent_card(name="Research Bot", platform="claude-code",
                             capabilities=["search", "summarize"])
akf.verify_agent_card(card)  # SHA-256 hash verification

# Team certification (per-agent breakdown)
report = akf.certify_team("src/", min_trust=0.7)
# report.all_agents_certified — each agent must individually pass
```

**CLI:**
```bash
akf agent create --name "Bot" --platform claude-code --capabilities search,summarize
akf agent list
akf agent verify <id>
akf agent export-a2a <id> --output card.json   # A2A protocol bridge
akf agent import-a2a card.json
akf certify src/ --team                         # Per-agent breakdown
```

## MCP Server

AKF ships an [MCP](https://modelcontextprotocol.io) server so any AI agent can create, validate, scan, and audit trust metadata.

```bash
# Install from the repo
pip install ./packages/mcp-server-akf
```

```json
{
  "mcpServers": {
    "akf": {
      "command": "python",
      "args": ["-m", "mcp_server_akf"]
    }
  }
}
```

**11 MCP tools:** `check_file` · `replay_file` · `create_claim` · `validate_file` · `scan_file` · `trust_score` · `stamp_file` · `audit_file` · `embed_file` · `extract_file` · `detect_threats`

## Ambient Trust

AKF works where AI agents work. Drop a config file, and every AI-generated file carries trust metadata automatically.

| Agent | How it works |
|-------|-------------|
| **Claude Code** | Plugin: `/plugin marketplace add HMAKT99/AKF` → `/plugin install akf` (needs the `akf` command) — receipts hook + check skill. Or reads `CLAUDE.md` |
| **Cursor** | Reads `.cursorrules` — stamps AI edits before you review |
| **Windsurf** | Reads `.windsurfrules` — stamps AI edits with trust metadata |
| **GitHub Copilot** | Reads `.github/copilot-instructions.md` (native) + shell hook for CLI |
| **OpenAI Codex** | Reads `AGENTS.md` — stamps files in cloud sandbox and local |
| **Any skills-compatible agent** | `npx skills add HMAKT99/AKF` — self-contained check/stamp skill for 18+ agents |
| **OpenClaw** | Skill on ClawHub: `clawhub install akf` — check/stamp protocol + memory trust |
| **Hermes Agent** | agentskills.io skill: `hermes skills tap add HMAKT99/AKF` — files, memories, and skill supply-chain |
| **Manus / Other Agents** | MCP server + shell hook — works with any agent that supports MCP or CLI |
| **Any MCP agent** | 11 MCP tools — check, replay, stamp, audit, embed, extract, detect, validate, scan, trust, create |
| **Any CLI tool** | `eval "$(akf shell-hook)"` — intercepts `claude`, `chatgpt`, `aider`, `openclaw`, `ollama`, `manus` |

**The trust pipeline:**
```
Agent writes code → Git commit stamped → CI runs akf certify → Team reviews with context
```

Set up in 60 seconds:
```bash
# 1. Agent stamps its own work (already in this repo)
cat CLAUDE.md        # or .cursorrules / .windsurfrules / AGENTS.md / .github/copilot-instructions.md

# 2. Git hooks stamp every commit
akf init --git-hooks

# 3. CI certifies trust on every PR
#    uses: HMAKT99/AKF/extensions/github-action@main

# 4. Shell hook intercepts AI CLI tools
eval "$(akf shell-hook)"
```

## Skills

AKF ships as a self-contained agent skill ([`skills/akf/`](skills/akf/SKILL.md)): the check-before-you-trust procedure, an evidence reference, and a read-only check script.

```bash
npx skills add HMAKT99/AKF          # Claude Code, Cursor, Copilot, Cline and 18+ agents
clawhub install akf                 # OpenClaw
hermes skills tap add HMAKT99/AKF   # Hermes Agent
```

## Format at a Glance

**Compact** (~35 tokens for this one-claim file):
```json
{"v":"1.0","claims":[{"c":"Revenue was $4.2B","t":0.98,"src":"SEC 10-Q"}]}
```

**Descriptive** (human-readable — same data):
```json
{"version":"1.0","claims":[{"content":"Revenue was $4.2B","confidence":0.98,"source":"SEC 10-Q"}]}
```

**Full** (with provenance, decay, AI flags, security):
```json
{"v":"1.0","by":"sarah@acme.com","label":"confidential","inherit":true,
 "claims":[
   {"c":"Revenue $4.2B","t":0.98,"src":"SEC 10-Q","tier":1,"ver":true,"decay":90},
   {"c":"H2 will accelerate","t":0.63,"tier":5,"ai":true,"risk":"AI inference"}
 ],
 "prov":[
   {"hop":0,"by":"sarah@acme.com","do":"created","at":"2025-07-15T09:30:00Z"},
   {"hop":1,"by":"copilot-agent","do":"enriched","at":"2025-07-15T10:15:00Z"}
 ]}
```

## Works With Every Format

AKF embeds natively — no sidecars needed for most formats:

| Format | How It Works |
|--------|-------------|
| `.akf` | Native standalone knowledge file |
| `.docx` `.xlsx` `.pptx` | OOXML custom XML part |
| `.pdf` | PDF metadata stream |
| `.html` | JSON-LD `<script type="application/akf+json">` |
| `.md` | YAML frontmatter |
| `.png` `.jpg` | EXIF/XMP metadata |
| `.json` | Reserved `_akf` key |
| `.mp4` `.mov` `.webm` `.mkv` | Sidecar `.akf.json` companion |
| `.mp3` `.wav` `.flac` `.ogg` | Sidecar `.akf.json` companion |
| Everything else | Sidecar `.akf.json` companion |

```python
# One API for all formats
akf.embed("report.docx", claims=[...], classification="confidential")
meta = akf.extract("report.docx")
akf.scan("report.docx")
```

## Zero-Touch Auto-Stamping

AKF can automatically stamp every file AI touches — no manual intervention needed.

```bash
# Install the background watcher
akf install

# Or run in foreground
akf watch ~/Downloads ~/Desktop ~/Documents
```

The background watcher monitors directories for new and modified files and stamps them with trust metadata. **Smart context detection** automatically infers:

- **Git author** — from `git log` history
- **Download source** — from macOS extended attributes
- **Classification** — from project `.akf/config.json` rules
- **AI-generated flag** — from LLM tracking timestamps + content heuristics
- **Confidence score** — dynamically adjusted based on available evidence

### Shell Hook (intercept AI CLI tools)

```bash
# Add to ~/.zshrc or ~/.bashrc
eval "$(akf shell-hook)"
```

Automatically detects when you run `claude`, `chatgpt`, `aider`, `openclaw`, `ollama`, or other AI CLI tools, and stamps any files they create or modify. Also pre-stamps files before upload to content platforms (`gws`, `box`, `m365`, `dbxcli`, `rclone`) so trust metadata travels with the file. Use `--no-upload-hooks` to disable.

### Project Rules

Create `.akf/config.json` in your project root:

```json
{
  "rules": [
    {"pattern": "*/finance/*", "classification": "confidential", "tier": 2},
    {"pattern": "*/public/*", "classification": "public", "tier": 3}
  ]
}
```

Files matching these patterns are automatically classified when stamped.

## CLI

```bash
# ── Quick start ──
akf                          # Welcome + quick start
akf quickstart               # Interactive demo
akf doctor                   # Check installation health

# ── Stamp & create ──
akf create report.akf \
  --claim "Revenue $4.2B" --trust 0.98 --src "SEC 10-Q" \
  --by sarah@acme.com --label confidential

# ── Check before you trust ──
akf check auth.py            # One line: OK / LOW / STALE / UNSTAMPED
akf check auth.py --json     # Structured output; exit codes 0/1/2 for gating
akf replay auth.py           # Inspect the stamp's falsifiable probe recipe
akf replay auth.py --run     # Re-run it: CONFIRMED / CONFIRMED_DRIFTED / REFUTED

# ── Validate & inspect ──
akf validate report.akf
akf inspect report.akf
akf trust report.akf

# ── Certify (aggregate pass/fail gate) ──
akf certify report.akf                        # Trust + detection + compliance
akf certify src/ --min-trust 0.8              # Custom threshold
akf certify . --evidence-file results.xml     # Attach test evidence
akf certify . --format json --fail-on-untrusted  # CI-friendly output
akf certify src/ --team                       # Per-agent trust breakdown

# ── Compliance ──
akf audit report.akf                          # Compliance readiness check
akf audit report.akf --regulation eu_ai_act   # EU AI Act
akf audit report.akf --trail                  # Audit trail

# ── Universal format commands ──
akf embed report.docx --classification confidential \
  --claim "Revenue $4.2B" --trust 0.98
akf extract report.docx
akf scan report.docx
akf scan ./docs/ --recursive
akf scan . --badge badge.json     # shields.io endpoint: "14% stamped · trust 0.76"

# ── Auto-stamping ──
akf install                                   # Install background watcher
akf watch ~/Downloads ~/Documents             # Watch directories
akf shell-hook                                # Print shell hook code
akf shell-hook --no-upload-hooks              # Without content platform hooks
akf uploads                                   # View upload stamp log

# ── Git integration ──
akf stamp <file> --agent claude-code --evidence "tests pass"

# ── Agent identity & teams ──
akf agent create --name "Bot" --platform claude-code
akf agent list
akf agent verify <agent_id>
akf agent export-a2a <id> --output card.json  # A2A protocol bridge
akf agent import-a2a card.json

# ── Knowledge Base ──
akf kb stats ./kb
akf kb query ./kb --topic finance
```

## Security Detections

10 built-in detection classes: AI content without review, trust below threshold, hallucination risk, knowledge laundering, classification downgrade, stale claims, ungrounded AI claims, trust degradation chain, excessive AI concentration, provenance gap.

```python
from akf import run_all_detections
report = run_all_detections(unit)
for finding in report.findings:
    print(f"[{finding.severity}] {finding.detection}: {finding.message}")
```

## Trust Computation

```
effective_trust = confidence × authority_weight × temporal_decay × (1 + penalty)
```

| Tier | Weight | Example |
|------|--------|---------|
| 1 | 1.00 | SEC filings, official records |
| 2 | 0.85 | Analyst reports, peer-reviewed |
| 3 | 0.70 | News, industry reports |
| 4 | 0.50 | Internal estimates, CRM data |
| 5 | 0.30 | AI inference, extrapolations |

**Decision:** score ≥ 0.7 → ACCEPT · ≥ 0.4 → LOW · < 0.4 → REJECT

**Delegation ceiling:** When an agent delegates to another, the delegate's output trust is capped at `min(score, delegation_ceiling)`. This prevents trust inflation in multi-agent chains.

## Integrations & Extensions

**Framework integrations** (install from repo via `pip install ./packages/<name>`):

| Package | Description |
|---------|-------------|
| [`mcp-server-akf`](packages/mcp-server-akf/) | MCP server — create, validate, scan, trust |
| [`langchain-akf`](packages/langchain-akf/) | LangChain callback handler + document loader (experimental) |
| [`llama-index-akf`](packages/llama-index-akf/) | LlamaIndex node parser + trust filter (experimental) |
| [`crewai-akf`](packages/crewai-akf/) | CrewAI tool for trust-aware agents (experimental) |

**Editor & CI extensions** (source in repo):

| Extension | Description |
|-----------|-------------|
| [VS Code](extensions/vscode/) | Syntax highlighting, hover info, validation for `.akf` files |
| [VS Code AI Monitor](editors/vscode/) | Auto-stamp files edited by Copilot, Cursor, and other AI tools |
| [GitHub Action](extensions/github-action/) | CI trust gate — runs `akf certify` on PRs with optional PR comments |
| [Google Workspace](extensions/google-workspace/) | Experimental: not published; metadata stays inside Google Docs and is not readable by the CLI/SDK |
| [Office Add-in](extensions/office-addin/) | Experimental: not published; stores metadata in a part the CLI/SDK does not read |

## For LLMs

Prompt with one example and LLMs produce valid AKF **95%+ of the time**:

```
Output knowledge as AKF:
{"v":"1.0","claims":[{"c":"<claim>","t":<0-1>,"src":"<source>","tier":<1-5>,"ai":true}]}
```

See [LLM-PROMPT.md](spec/LLM-PROMPT.md) for a full system prompt.

## Documentation

| Doc | Description |
|-----|-------------|
| [Full Spec](spec/akf-v1.0-spec.md) | Complete format specification |
| [JSON Schema](spec/akf-v1.1.schema.json) | Machine-readable schema |
| [Producing AKF](spec/PRODUCING-AKF.md) | Quick start for 8 languages |
| [Trust Computation](docs/trust-computation.md) | Scoring algorithm details |
| [Falsifiable Evidence](docs/recipes/falsifiable-evidence.md) | Replay recipes — re-run the probe, don't trust the label |
| [Agent Memory](docs/recipes/agent-memory.md) | Trust-decayed memory stamps |
| [Skill Provenance](docs/recipes/skill-provenance.md) | Supply-chain trust for skill files |
| [LLM Integration](docs/llm-integration.md) | Prompting strategies |
| [EU AI Act](docs/compliance/eu-ai-act-mapping.md) | Compliance mapping |
| [NIST AI RMF](docs/compliance/nist-ai-rmf-mapping.md) | Framework mapping |

## vs Alternatives

| | AKF | C2PA | Watermarking | Manual tracking |
|---|:---:|:---:|:---:|:---:|
| Works on documents/code | ✅ | ❌ (media only) | ❌ | ⚠️ |
| No Certificate Authority needed | ✅ | ❌ | ✅ | ✅ |
| Trust scores | ✅ | ❌ | ❌ | ❌ |
| Source provenance chain | ✅ | ✅ | ❌ | ⚠️ |
| Compliance auditing | ✅ | ❌ | ❌ | ❌ |
| Plain JSON an LLM can read and write | ✅ | ❌ | N/A | N/A |
| 20+ file formats | ✅ | ⚠️ (media) | ⚠️ (text) | ❌ |
| Free & open source | ✅ | ⚠️ | Varies | ✅ |

## Compliance

**EU AI Act Article 50 takes effect August 2, 2026** — AI-generated content must carry transparency metadata (penalties up to EUR 35M / 7% of global turnover). Files stamped with AKF already carry it:

```bash
akf audit report.docx --regulation eu_ai_act
```

Mappings for [EU AI Act](docs/compliance/eu-ai-act-mapping.md) and [NIST AI RMF](docs/compliance/nist-ai-rmf-mapping.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, testing, and PR process.

## Free and Open — Forever

AKF is free and open source under the MIT license. The format specification will always be free. No feature will ever be gated behind a paid tier. AKF is a standard, and standards must be free to be universal.

## License

MIT — use it everywhere, embed it in everything.
