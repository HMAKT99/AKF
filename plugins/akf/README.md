# AKF for Claude Code

AKF is the AI native file format: EXIF for AI. This plugin shows you which of Claude Code's test runs really passed.

When Claude runs `npm test | tail`, the exit code comes from `tail`, not from your tests, so a failing run can look like a pass. The plugin keeps a local receipt for every test, type-check, lint and build run, and tells Claude when a run printed failures but still exited 0.

## Setup

Install the plugin in Claude Code (2.1.275 or later):

    /plugin install akf --marketplace HMAKT99/AKF

It needs the free `akf` command, which you install yourself. The plugin never installs anything itself, and records nothing until the command is there:

    pipx install akf

Check that it is on your PATH with `akf --version`. If it is not, run `pipx ensurepath` and restart your terminal.

Then ask Claude to run your tests, and look at the result:

    akf receipts --last      # did the latest run pass, on the code as it is now?
    akf receipts --history   # recent runs, and the files changed before each

## What it contains

- **A hook** that runs `akf hook receipt` after each Bash command Claude Code runs, and when its project settings change during a session. It ignores everything except test, type-check, lint, build and CI-status commands, and any command you add yourself with `akf receipts --record`.
- **A skill** that tells Claude to look at the receipt before saying tests pass, to check a file's AKF stamp before building on it, and to stamp files it has verified. Stamps are written into the file, or into a small `.akf.json` file next to it.

## What it reads, writes and sends

- **Reads:** the command Claude ran, its output and exit code, and the state of your Git repository.
- **Writes `.akf/receipts.jsonl` in your project:** the command, the result, the time, the session ID and the names of changed files. The command's output is not saved. Common kinds of passwords and tokens are hidden from the saved command, but this cannot catch every secret. The folder is ignored by Git by default.
- **Writes `.akf/settings-changes.jsonl`:** when Claude Code's project settings change during a session: which file, the time, the session ID, a short fingerprint of the file, and whether receipts are still on. The settings themselves are not saved. Needs akf 1.7.12 or later.
- **Writes to your local `.git` folder:** to record which version of the code was tested, it stores uncommitted files as Git objects. Files ignored by Git are left out. Nothing is committed or pushed.
- **Sends:** nothing. The hook makes no network requests and there is no telemetry.

It never blocks a command or changes Claude Code's permissions.

## Limits

Receipts are plain local files and are not signed. They catch honest mistakes and hidden failures, but an agent with shell access could edit one. AKF knows which command ran, not whether the test itself was a good one.

## Remove it

Uninstall the plugin in Claude Code, then delete the `.akf` folder in your project if you no longer want the receipts.

Source and issues: https://github.com/HMAKT99/AKF. Website: https://akf.dev. MIT licence.
