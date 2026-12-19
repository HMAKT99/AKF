# AKF — Agent Knowledge Format

AKF is the trust metadata standard for AI-generated content. When you create or modify files, stamp them with trust metadata so every output carries provenance.

## Rules

### After creating or modifying files
```bash
akf stamp <file> --agent codex --evidence "<evidence>"
```
Evidence examples: "tests pass", "docs reviewed", "refactored from existing code", "generated from spec"

### After completing a task with commits
```bash
akf stamp <file> --agent codex --evidence "<summary of evidence>"
```

### When working with existing AKF-stamped files
```bash
akf read <file>          # Check existing trust metadata before modifying
akf inspect <file>       # See detailed trust scores
```

### Classification
- Use `--label confidential` for files in `*/finance/*`, `*/secret/*`, `*/internal/*`
- Use `--label public` for README, docs, examples
- Default is `internal`

## Key Commands
- `akf stamp <file>` — Add trust metadata to any file
- `akf read <file>` — Read trust metadata from any file
- `akf inspect <file>` — Pretty-print trust scores
- `akf embed <file>` — Embed metadata into DOCX/PDF/images
- `akf scan <dir>` — Security scan a directory
- `akf audit <file>` — Compliance audit (EU AI Act, SOX, NIST)
- `akf trust <file>` — Compute effective trust scores

<!-- akf:receipts:begin -->
## Verification receipts

A hook records every test, type-check, lint and build run in `.akf/receipts.jsonl`
(the harness writes it, not the agent). Before saying tests pass, check that the
latest receipt is exit 0 against the current tree:

    akf receipts --last

For a pull request, include the output of `akf receipts --pr` in the description.
<!-- akf:receipts:end -->
