#!/bin/bash
# PostToolUse / PostToolUseFailure on Bash: record verification runs (tests,
# type checks, lint, builds) as AKF receipts in .akf/receipts.jsonl, and warn
# the agent when a run printed failures but exited 0. Never blocks the agent:
# always exits 0, silent when akf isn't installed.
#
# Only the installed `akf` command is used. Do not fall back to
# `python3 -m akf`: Python looks in the current folder first, so a project
# containing a folder named akf could run its own code here.
if command -v akf >/dev/null 2>&1; then
  akf hook receipt 2>/dev/null || true
fi
exit 0
