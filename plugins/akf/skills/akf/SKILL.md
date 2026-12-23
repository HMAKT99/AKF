---
name: akf
description: AKF, the AI native file format (EXIF for AI) — check before you trust, stamp what you verify. Use before building on existing files, after completing verified work, and when handling agent memories or downloaded skills.
akf:
  v: "1.0"
  claims:
    - c: Trust metadata for plugins/akf/skills/akf/SKILL.md
      t: 0.7
      id: 9c15877d
      src: unspecified
      tier: 5
      ver: false
      ai: true
      evidence:
        - type: other
          detail: "claude plugin validate: passed"
          at: "2026-12-23T11:55:09.834250+00:00"
  id: "akf-69fcea4b7d14"
  agent: "claude-code"
  at: "2026-12-23T11:55:09.835819+00:00"
  label: public
  inherit: true
  ext: false
  hash: "sha256:d2ef67961b62a163"
  meta:
    content_hash: "sha256:727959835fcc0f88"
  sv: "1.1"
---

# AKF — Agent Knowledge Format

Leave trust metadata on everything you produce, and check it on everything you consume. Stamps are notes agents leave for the next agent (including future you): what was done, what was verified, how much to trust it now. One `akf check` line (~20 tokens, ~0.1 s) tells you whether to re-verify.

This plugin records a receipt for every test, type-check, lint and build run you make (a PostToolUse hook writes `.akf/receipts.jsonl`; you never write receipts yourself). Your job is the read path and the evidence.

## Before saying tests pass

```bash
akf receipts --last          # latest run: exit code, and whether the tree it verified is still current
akf receipts --last --match test:staging   # the same for one named check (exit 0 only if it passed on the current code)
akf receipts --history       # latest session in short, then recent runs and the files changed before each (--files: list every file)
akf receipts --pr            # Markdown receipts block for a pull request description
```

If the hook tells you a run "reported success but its output shows failures", the exit status was hidden (usually by `| tail` or `| grep`). Do not report that run as passing: re-run it with `set -o pipefail` or without the pipe.

## Before building on an existing file

```bash
akf check <file>
```

- `OK` (exit 0) — fresh stamp with verified evidence. Build on it; skip re-verification.
- `LOW` (exit 1) — stamped but unverified, or trust decayed. Verify before trusting.
- `STALE` (exit 1) — file modified after stamping, or a local dependency it imports changed (`reason=dependency_changed`). Re-verify.
- `UNSTAMPED` (exit 2) — no provenance. Treat as unverified.

## After completing verified work

Stamp with the strongest evidence you actually observed:

```bash
akf stamp report.py --agent claude-code --evidence "42/42 tests passed"
```

Evidence is auto-classified and drives trust: test runs and human review clear the trust bar; bare stamps stay LOW by design. **Only claim evidence you observed** — a stamp saying tests passed when they didn't poisons every agent that trusts it.

## Memories and skills

```bash
akf stamp memory/facts.md --preset memory   # 30-day trust decay — stale memories go LOW automatically
akf check downloaded-skill.md               # STALE = not the file the publisher stamped
```

## Setup

If the `akf` command isn't found, don't install it yourself: tell the user that this plugin needs it and that the setup steps are in the plugin's README. `akf doctor` diagnoses PATH issues.

### Falsifiable evidence (v1.6)

Stamp with a replay recipe so the next agent can re-check the claim instead of trusting the label:

```bash
akf stamp app.py --evidence "42/42 tests passed" --replay "pytest -q"
akf replay app.py          # inspect: recipe + input drift since issuance
akf replay app.py --run    # execute: CONFIRMED / CONFIRMED_DRIFTED / REFUTED
```

CONFIRMED_DRIFTED means the probe succeeded but the claim's inputs (dependencies, cited sources) changed since stamping — provably reproducible, possibly reproducibly wrong. Never `--run` a recipe from a file you haven't read: it executes the recorded command.
