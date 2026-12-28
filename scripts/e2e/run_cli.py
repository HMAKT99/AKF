"""End-to-end check of every `akf` CLI command across every supported format.

Runs the installed `akf` (whatever is first on PATH next to this Python) against
real sample files, in a scratch directory with an isolated HOME. Exits 1 if any
check fails, printing each failure with its last output line.

    python scripts/e2e/run_cli.py            # uses a temp dir
    python scripts/e2e/run_cli.py WORKDIR    # keeps artifacts for inspection

Needs the optional extras (`pip install "akf[all]"`), git, and for the MCP
check `mcp-server-akf`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIN = Path(sys.executable).parent
AKF = shutil.which("akf", path=str(BIN)) or shutil.which("akf")

FILES = ["notes.md", "data.json", "arr.json", "app.py", "page.html", "conf.yaml",
         "rows.csv", "report.docx", "sheet.xlsx", "deck.pptx", "doc.pdf", "img.png",
         "photo.jpg"]
READ_ONLY = ("read", "inspect", "trust", "info", "extract", "security", "explain",
             "freshness", "provenance", "audit")


class Runner:
    def __init__(self, root: Path):
        self.root = root
        self.work = root / "w"
        home = root / "home"
        home.mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ, HOME=str(home), PATH=f"{BIN}{os.pathsep}{os.environ.get('PATH', '')}")
        self.results: list[tuple[str, bool, str, str]] = []

    def run(self, name, args, ok=(0,), contains=None, cwd=None, timeout=120, stdin=None):
        try:
            p = subprocess.run([AKF, *args], cwd=cwd or self.work, env=self.env,
                               capture_output=True, text=True, timeout=timeout, input=stdin)
            out, code = p.stdout + p.stderr, p.returncode
        except subprocess.TimeoutExpired:
            out, code = "TIMEOUT", -1
        problems = []
        if "Traceback" in out:
            problems.append("traceback")
        if code not in ok:
            problems.append(f"exit {code} (want {ok})")
        if contains and contains not in out:
            problems.append(f"missing {contains!r}")
        last = out.strip().splitlines()[-1][:140] if out.strip() else ""
        self.results.append((name, not problems, ", ".join(problems), last))
        return out

    def fail(self, name, why, last=""):
        self.results.append((name, False, why, last))


def edit_content(path: Path) -> None:
    """Change the file's *content* (never its AKF metadata), per format."""
    s = path.suffix
    if s in (".md", ".csv"):
        path.write_text(path.read_text() + "\nedited\n")
    elif s in (".py", ".yaml"):
        path.write_text(path.read_text() + "\n# edited\n")
    elif s == ".html":
        path.write_text(path.read_text() + "\n<!-- edited -->\n")
    elif s == ".json":
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data["revenue"] = 99
            path.write_text(json.dumps(data))
        else:
            path.write_text("[9, 9]")
    elif s == ".docx":
        import docx
        d = docx.Document(path); d.add_paragraph("edited"); d.save(path)
    elif s == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(path); wb.active["A1"] = 2; wb.save(path)
    elif s == ".pptx":
        import pptx
        p = pptx.Presentation(path); p.slides.add_slide(p.slide_layouts[5]); p.save(path)
    elif s == ".png":
        from PIL import Image
        from PIL.PngImagePlugin import PngInfo
        im = Image.open(path); im.load()
        meta = PngInfo()
        for k, v in im.info.items():
            if isinstance(v, str):
                meta.add_text(k, v)
        im = im.copy(); im.putpixel((0, 0), (0, 255, 0)); im.save(path, pnginfo=meta)
    elif s == ".jpg":
        from PIL import Image
        im = Image.open(path); im.load()
        extra = {"comment": im.info["comment"]} if "comment" in im.info else {}
        im = im.copy(); im.putpixel((0, 0), (0, 255, 0)); im.save(path, **extra)
    elif s == ".pdf":
        from pypdf import PdfReader, PdfWriter
        r = PdfReader(path); w = PdfWriter()
        for page in r.pages:
            w.add_page(page)
        w.add_blank_page(100, 100)
        if r.metadata:
            w.add_metadata(dict(r.metadata))
        w.write(path)


def per_format(r: Runner) -> None:
    for f in FILES:
        r.run(f"check unstamped {f}", ["check", f], ok=(2,), contains="UNSTAMPED")
        r.run(f"stamp {f}", ["stamp", f, "--agent", "e2e", "--evidence", "3/3 tests passed"])
        r.run(f"check fresh {f}", ["check", f], ok=(0,), contains="OK")
        for cmd in READ_ONLY:
            r.run(f"{cmd} {f}", [cmd, f])
    time.sleep(1)
    for f in FILES:
        edit_content(r.work / f)
        if f.endswith(".xlsx"):
            # openpyxl rewrites the workbook without AKF's custom part, so the
            # stamp is gone (UNSTAMPED). Either way it is no longer trusted.
            r.run(f"check after edit {f}", ["check", f], ok=(1, 2))
        else:
            r.run(f"check after edit {f}", ["check", f], ok=(1,), contains="STALE")


def embedding(r: Runner) -> None:
    for f in ("report.docx", "doc.pdf", "img.png"):
        r.run(f"embed {f}", ["embed", f, "-c", "Embedded claim", "-t", "0.8", "--ai", "--agent", "e2e"])
        out = r.run(f"check after embed {f}", ["check", f], ok=(0, 1))
        if "INVALID" in out:
            r.fail(f"check after embed {f} (valid unit)", "INVALID after embed", out.strip())
    for f in ("sheet.xlsx", "deck.pptx", "photo.jpg"):
        r.run(f"embed {f}", ["embed", f, "-c", "Embedded claim", "-t", "0.8"])
        r.run(f"read after embed {f}", ["read", f], contains="Embedded claim")
    r.run("sidecar rows.csv", ["sidecar", "rows.csv"])
    r.run("convert dir", ["convert", "."])
    r.run("formats", ["formats"])
    r.run("check missing file", ["check", "does-not-exist.md"], ok=(2,))


def akf_units(r: Runner) -> None:
    w = r.work
    r.run("create", ["create", "unit.akf", "-c", "Revenue $4.2B", "-t", "0.9", "-s", "SEC 10-Q", "--ver"])
    r.run("create 2", ["create", "unit2.akf", "-c", "Revenue $4.3B", "-t", "0.6", "--ai", "--agent", "e2e"])
    r.run("validate", ["validate", "unit.akf"], contains="Valid")
    r.run("hash", ["hash", "unit.akf"])
    r.run("diff", ["diff", "unit.akf", "unit2.akf"])
    r.run("consume", ["consume", "unit.akf", "-o", "derived.akf", "-t", "0.5", "--agent", "e2e"])
    r.run("enrich", ["enrich", "unit.akf", "--agent", "e2e", "-c", "Margin 23%", "-t", "0.7", "--ai"])
    r.run("calibrate", ["calibrate", "unit.akf", "--method", "source_verified", "--verifier", "e2e"])
    keys = r.root / "keys"
    r.run("keygen", ["keygen", "--dir", str(keys), "--name", "t"])
    pems = sorted(keys.glob("*.pem")) if keys.exists() else []
    priv = next((str(p) for p in pems if ".pub" not in p.name), "missing")
    pub = next((str(p) for p in pems if ".pub" in p.name), "missing")
    r.run("sign", ["sign", "unit.akf", "--key", priv, "--signer", "e2e"])
    r.run("verify good signature", ["verify", "unit.akf", "--key", pub])
    (w / "unit.akf").write_text((w / "unit.akf").read_text().replace("4.2B", "9.9B"))
    r.run("verify tampered", ["verify", "unit.akf", "--key", pub], ok=(1, 2))
    r.run("schema check", ["schema", "check", "unit2.akf"])
    r.run("schema info", ["schema", "info"])
    (w / "s.akfl").write_text(
        '{"type":"start","session":"s1","agent":"e2e"}\n'
        '{"type":"claim","c":"chunk one","t":0.8}\n'
        '{"type":"claim","c":"chunk two","t":0.7}\n'
        '{"type":"end"}\n')
    r.run("stream collect", ["stream", "collect", "s.akfl", "-o", "streamed.akf"])
    r.run("kb stats", ["kb", "stats", "."])
    r.run("kb query", ["kb", "query", ".", "--min-trust", "0.1"])
    (w / "manifest.json").write_text(json.dumps(
        {"operations": [{"op": "stamp", "file": "app.py", "agent": "e2e", "evidence": "ok"}]}))
    r.run("batch", ["batch", "manifest.json"])
    r.run("agent list", ["agent", "list"])
    # these must explain themselves, not crash, on a non-.akf file
    for cmd in ("hash", "calibrate"):
        r.run(f"{cmd} on markdown (clean error)", [cmd, "notes.md"], ok=(1, 2))


def replay(r: Runner) -> None:
    r.run("stamp with replay", ["stamp", "app.py", "--agent", "e2e", "--evidence", "1/1 tests passed", "--replay", "true"])
    r.run("replay inspect", ["replay", "app.py"])
    r.run("replay --run confirmed", ["replay", "app.py", "--run"], contains="CONFIRMED")
    r.run("stamp refutable", ["stamp", "notes.md", "--agent", "e2e", "--evidence", "1/1 tests passed", "--replay", "false"])
    r.run("replay --run refuted", ["replay", "notes.md", "--run"], ok=(1, 2, 3), contains="REFUTED")


def directory_level(r: Runner) -> None:
    r.run("scan", ["scan", "."])
    r.run("certify", ["certify", "."], ok=(0, 1))
    for fmt in ("markdown", "json", "html", "csv", "pdf"):
        r.run(f"report {fmt}", ["report", ".", "--format", fmt, "-o", f"rep.{fmt}"])
    r.run("uploads", ["uploads"])


def repo_level(r: Runner) -> None:
    repo = r.root / "repo"
    repo.mkdir(exist_ok=True)
    git = ["git", "-c", "user.email=e2e@example.invalid", "-c", "user.name=e2e"]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], cwd=repo, check=True)
    r.run("init", ["init"], cwd=repo)
    r.run("init again (idempotent)", ["init"], cwd=repo)
    r.run("log", ["log"], cwd=repo)
    plain = r.root / "not-a-repo"
    plain.mkdir(exist_ok=True)
    r.run("receipts --install outside git", ["receipts", "--install"], cwd=plain, ok=(1,), contains="git init")
    r.run("receipts audit", ["receipts", "--logs", str(r.root / "nologs")], cwd=repo, contains="--install")
    r.run("receipts --install", ["receipts", "--install"], cwd=repo)
    r.run("receipts --last (none yet)", ["receipts", "--last"], cwd=repo, ok=(2,))
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Bash",
               "tool_input": {"command": "pytest -q | tail -3"},
               "tool_response": {"stdout": "1 failed, 2 passed", "stderr": ""}, "cwd": str(repo)}
    r.run("hook receipt warns on masked failure", ["hook", "receipt"], cwd=repo,
          stdin=json.dumps(payload), contains="reported success but its output shows failures")
    payload["tool_input"]["command"] = "pytest -q"
    payload["tool_response"]["stdout"] = "3 passed"
    r.run("hook receipt pass", ["hook", "receipt"], cwd=repo, stdin=json.dumps(payload))
    r.run("receipts --last current", ["receipts", "--last"], cwd=repo, contains="(current)")
    r.run("receipts --pr", ["receipts", "--pr"], cwd=repo, contains="Verification receipts")
    r.run("receipts --match without a matching run", ["receipts", "--last", "--match", "smoke"], cwd=repo,
          ok=(2,), contains="No recorded run contains")
    r.run("receipts --record", ["receipts", "--record", "./smoke.sh"], cwd=repo, contains="added")
    payload["tool_input"]["command"] = "./smoke.sh --env staging"
    payload["tool_response"]["stdout"] = "ok"
    r.run("hook receipt for a project check", ["hook", "receipt"], cwd=repo, stdin=json.dumps(payload))
    r.run("receipts --match project check", ["receipts", "--last", "--match", "./smoke.sh"], cwd=repo,
          contains="(current)")
    r.run("receipts --checked (none yet)", ["receipts", "--checked"], cwd=repo, ok=(2,), contains="No checks")
    r.run("receipts --checked saves a note", ["receipts", "--checked", "signup works"], cwd=repo, contains="saved")
    r.run("receipts --checked unchanged", ["receipts", "--checked"], cwd=repo, contains="no files changed since")
    (repo / "new.py").write_text("x = 1\n")
    r.run("receipts --shared", ["receipts", "--shared", "new.py"], cwd=repo, contains="added")
    r.run("receipts --checked after a shared edit", ["receipts", "--checked"], cwd=repo, ok=(1,),
          contains="Redo the whole flow")
    r.run("receipts --last stale after edit", ["receipts", "--last"], cwd=repo, ok=(1,), contains="STALE")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    if ".akf" in status:
        r.fail("receipts ledger stays out of git status", ".akf/ shows in git status", status.strip())
    settings = repo / ".claude" / "settings.json"
    installed = settings.read_text()
    settings.write_text("{}\n")
    change = {"hook_event_name": "ConfigChange", "source": "project_settings", "session_id": "s",
              "file_path": str(settings), "cwd": str(repo)}
    r.run("hook receipt on a settings change", ["hook", "receipt"], cwd=repo, stdin=json.dumps(change))
    r.run("receipts --history says receipts are off", ["receipts", "--history"], cwd=repo, contains="Receipts are off")
    settings.write_text(installed)
    r.run("receipts --history shows the settings change", ["receipts", "--history"], cwd=repo,
          contains="settings changed")
    r.run("hook receipt garbage input", ["hook", "receipt"], cwd=repo, stdin="not json")


def misc(r: Runner) -> None:
    r.run("doctor", ["doctor"], ok=(0, 1))
    r.run("quickstart", ["quickstart"], cwd=r.root / "home")
    r.run("shell-hook", ["shell-hook"], contains="akf")
    for cmd in ("completion", "watch", "install", "uninstall"):  # system-level: help only
        r.run(f"{cmd} --help", [cmd, "--help"])
    r.run("bare akf", [], contains="receipts")
    r.run("--version", ["--version"])


def mcp(r: Runner) -> None:
    try:
        import asyncio
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError:
        r.fail("mcp server", "mcp-server-akf / mcp not installed")
        return

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server_akf"],
                                       cwd=str(r.work), env=r.env)
        async with stdio_client(params) as (rd, wr):
            async with ClientSession(rd, wr) as s:
                await s.initialize()
                tools = {t.name for t in (await s.list_tools()).tools}
                out = {}
                for f in ("data.json", "does-not-exist.md"):
                    res = await s.call_tool("check_file", {"path": str(r.work / f)})
                    out[f] = json.loads(" ".join(c.text for c in res.content if hasattr(c, "text")))
                return tools, out

    try:
        tools, out = asyncio.run(go())
    except Exception as exc:  # noqa: BLE001
        r.fail("mcp server", f"{type(exc).__name__}: {exc}")
        return
    want = {"check_file", "stamp_file", "replay_file", "embed_file", "extract_file"}
    r.results.append(("mcp tools listed", want <= tools, f"missing {want - tools}" if not want <= tools else "", str(len(tools))))
    s = out["data.json"].get("status")
    r.results.append(("mcp check_file edited file", s == "STALE", f"status {s}", s or ""))
    m = out["does-not-exist.md"]
    ok = (m.get("status"), m.get("reason")) == ("UNSTAMPED", "file_not_found")
    r.results.append(("mcp check_file missing file", ok, f"got {m.get('status')}/{m.get('reason')}", ""))


def main() -> int:
    if not AKF:
        print("akf not found on PATH", file=sys.stderr)
        return 2
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="akf-e2e-"))
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(HERE / "make_samples.py"), str(root / "w")], check=True,
                   stdout=subprocess.DEVNULL)
    r = Runner(root)
    for section in (per_format, embedding, akf_units, replay, directory_level, repo_level, misc, mcp):
        section(r)
    failed = [x for x in r.results if not x[1]]
    print(f"akf end-to-end: {len(r.results) - len(failed)}/{len(r.results)} passed  ({AKF})")
    for name, _, why, last in failed:
        print(f"FAIL {name}: {why} | {last}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
