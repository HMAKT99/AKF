import SectionHeading from '../ui/SectionHeading';
import CodeBlock from '../ui/CodeBlock';

const AUDIT = `$ pipx run akf receipts --all   # or: uvx akf receipts --all
Claude Code + Cursor logs for all projects (14): 54 sessions, 2025-09-30 → 2026-12-21

  Verification runs ............................ 1410
    exit status hidden (pipe or ||, no pipefail)  1287 (91%)
    printed failures but exited 0 ............... 225   → akf receipts --show masked
  "tests pass" claims after code changed since
    the last passing run (preview, check each) .. 93   → akf receipts --show stale
  Agent-doc paths deleted from the repo ......... 0`;

const KEEP = `akf receipts --share     # your numbers across all projects, as a card to post
akf receipts --install   # hook records every test/type-check/lint/build run
akf receipts --last      # pytest -q · exit 0 · pass · tree 3f2a91c (current) · 4m ago
akf receipts --history   # session summary, then the last 20 runs and the files changed before each
akf receipts --pr        # Markdown block for the PR: what ran, against which tree`;

const points = [
  {
    title: 'Written by the hook, not the model',
    body: 'Each receipt comes from the harness record: command, exit code, and the git tree it ran against. It is a local, unsigned file: it catches honest mistakes and hidden failures, not an agent set on forging it.',
  },
  {
    title: 'Catches the hidden failure',
    body: (
      <>
        <code className="text-accent">npm test | grep Tests</code> exits with grep’s status, not the tests’. The hook
        tells the agent when a run printed failures but exited 0.
      </>
    ),
  },
  {
    title: 'Local and read-only',
    body: 'The audit reads logs already on your machine. Nothing is uploaded, and the ledger stays out of git by default.',
  },
];

export default function Receipts() {
  return (
    <section id="receipts" className="py-20 px-6">
      <div className="max-w-4xl mx-auto">
        <SectionHeading
          title="Receipts: what your agent claimed vs what it actually ran"
          subtitle="One command, no setup. Real output from the maker’s own logs, 14 projects — run it on yours."
        />

        <img
          src="/demo.gif"
          alt="akf receipts: audit your coding agents' test runs, then share the numbers"
          className="mx-auto mb-8 w-full max-w-3xl rounded-xl border border-border-subtle"
          loading="lazy"
        />

        <CodeBlock code={AUDIT} filename="terminal" />

        <p className="mt-4 text-sm text-text-secondary text-center">
          225 runs printed failures but reported success, because a pipe hid the exit code.
        </p>

        <p className="mt-6 text-sm text-text-secondary text-center max-w-3xl mx-auto">
          Works with 25 coding agents, with any model: Claude Code, Codex, Cursor, Antigravity, Gemini CLI, Qwen Code,
          Kimi, iFlow, Qoder, CodeBuddy, Kiro, Copilot, Cline, Roo Code, Kilo Code, OpenCode, Crush, Zed, Factory Droid,
          Auggie, Continue, Amp, Goose and more. Checked on real sessions: Claude Code, Cursor and OpenCode; the others
          are read from each agent's log format. If yours shows 0 runs,{' '}
          <a className="text-accent underline" href="https://github.com/HMAKT99/AKF/issues">open an issue</a>.
        </p>

        <div className="mt-10 grid grid-cols-1 sm:grid-cols-3 gap-4">
          {points.map((p) => (
            <div key={p.title} className="rounded-xl border border-border-subtle bg-surface-raised p-5">
              <h3 className="font-semibold text-text-primary">{p.title}</h3>
              <p className="mt-2 text-sm text-text-secondary">{p.body}</p>
            </div>
          ))}
        </div>

        <div className="mt-10">
          <p className="mb-3 text-sm font-medium text-text-primary">Then keep honest records from now on:</p>
          <CodeBlock code={KEEP} language="bash" />
          <p className="mt-3 text-sm text-text-secondary">
            Receipts are AKF units in <code className="text-accent">.akf/receipts.jsonl</code>, so any tool can read them.
          </p>
        </div>
      </div>
    </section>
  );
}
