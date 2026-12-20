"""Shareable card for `akf receipts --share`.

Builds a self-contained HTML page that draws the card on a canvas (no
dependencies, nothing uploaded) and offers a PNG download and a prefilled
post. Only aggregate counts go on the card: no project names, no commands.
"""

from __future__ import annotations

import html
import json
import urllib.parse
from datetime import datetime
from typing import Dict

CTA = "pipx run akf receipts --share"


def card_stats(report, projects: int) -> Dict[str, object]:
    days = 0
    try:
        a = datetime.fromisoformat(report.first.replace("Z", "+00:00"))
        b = datetime.fromisoformat(report.last.replace("Z", "+00:00"))
        days = max(1, (b - a).days + 1)
    except (ValueError, AttributeError):
        pass
    runs = report.runs
    return {
        "runs": runs,
        "masked": report.masked,
        "masked_pct": 100 * report.masked // runs if runs else 0,  # floor, as the table does
        "failed_exit0": len(report.printed_failures_exit_0),
        "sessions": report.sessions,
        "projects": projects,
        "days": days,
        "agents": sorted(getattr(report, "agents", {}) or {},
                         key=lambda a: -report.agents[a]),
    }


def _who(st: Dict[str, object]) -> str:
    agents = st.get("agents") or []
    return "my AI coding agents" if len(agents) > 1 else "my AI coding agent"


def share_text(st: Dict[str, object]) -> str:
    proj = st["projects"]
    scope = f"across {proj} project{'s' if proj != 1 else ''}" if proj else "in my sessions"
    return (
        f"I audited {_who(st)} {scope}:\n\n"
        f"{st['runs']:,} test/build runs\n"
        f"{st['masked_pct']}% hid their own exit code\n"
        f"{st['failed_exit0']:,} printed failures but exited 0\n\n"
        f"Run yours: {CTA}"
    )


def intent_url(text: str) -> str:
    return "https://x.com/intent/tweet?text=" + urllib.parse.quote(text)


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>My AI agent's receipts</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
 body{margin:0;background:#0b0d12;color:#e7e9ee;font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;display:flex;flex-direction:column;align-items:center;padding:32px 16px}
 img{width:min(100%,900px);border-radius:14px;box-shadow:0 10px 40px #0008}
 .row{display:flex;gap:12px;margin:22px 0 8px;flex-wrap:wrap;justify-content:center}
 a.btn{padding:11px 20px;border-radius:999px;text-decoration:none;font-weight:600}
 .primary{background:#e7e9ee;color:#0b0d12}.ghost{border:1px solid #3a3f4b;color:#e7e9ee}
 p{color:#8b92a1;font-size:14px;max-width:640px;text-align:center}
 pre{background:#141821;padding:14px 18px;border-radius:10px;white-space:pre-wrap;max-width:640px;font-size:14px}
</style></head><body>
<img id="card" alt="AI agent receipts card">
<div class="row">
 <a class="btn primary" id="dl" download="my-agent-receipts.png">Download PNG</a>
 <a class="btn ghost" href="__INTENT__" target="_blank" rel="noopener">Post on X</a>
</div>
<p>Download the image first, then attach it to your post. Made locally from your coding agents' logs. Nothing was uploaded, and the card shows only counts: no project names, no commands.</p>
<pre>__TEXT__</pre>
<script>
const S = __STATS__;
const W = 1200, H = 675, c = document.createElement('canvas');
c.width = W * 2; c.height = H * 2;
const g = c.getContext('2d'); g.scale(2, 2);
const F = 'system-ui,-apple-system,"Segoe UI",Roboto,sans-serif';
const bg = g.createLinearGradient(0, 0, W, H);
bg.addColorStop(0, '#0e1118'); bg.addColorStop(1, '#151a26');
g.fillStyle = bg; g.fillRect(0, 0, W, H);
g.fillStyle = '#8b92a1'; g.font = '600 22px ' + F;
g.fillText((S.agents && S.agents.length > 1 ? 'MY AI CODING AGENTS · ' : 'MY AI CODING AGENT · ') + S.projects + (S.projects === 1 ? ' PROJECT' : ' PROJECTS') + ' · ' + S.sessions + ' SESSIONS', 72, 92);
g.fillStyle = '#e7e9ee'; g.font = '700 46px ' + F;
g.fillText(S.runs.toLocaleString() + ' test & build runs, audited', 72, 156);
function stat(x, big, color, l1, l2) {
  g.fillStyle = color; g.font = '800 132px ' + F; g.fillText(big, x, 345);
  g.fillStyle = '#c9cdd6'; g.font = '500 28px ' + F;
  g.fillText(l1, x + 4, 400); g.fillText(l2, x + 4, 438);
}
stat(72, S.masked_pct + '%', '#f5b942', 'hid their own exit code', '(pipe or || true)');
stat(640, S.failed_exit0.toLocaleString(), '#ff6b6b', 'printed failures', 'but exited 0');
g.strokeStyle = '#262c3a'; g.lineWidth = 2;
g.beginPath(); g.moveTo(72, 520); g.lineTo(W - 72, 520); g.stroke();
g.fillStyle = '#e7e9ee'; g.font = '600 30px ui-monospace,SFMono-Regular,Menlo,monospace';
g.fillText('$ __CTA__', 72, 585);
g.fillStyle = '#8b92a1'; g.font = '500 22px ' + F;
const tag = 'AKF · the AI native file format';
g.fillText(tag, W - 72 - g.measureText(tag).width, 585);
const url = c.toDataURL('image/png');
document.getElementById('card').src = url;
document.getElementById('dl').href = url;
</script></body></html>
"""


def render_html(st: Dict[str, object]) -> str:
    text = share_text(st)
    return (_PAGE
            .replace("__STATS__", json.dumps(st))
            .replace("__INTENT__", html.escape(intent_url(text), quote=True))
            .replace("__TEXT__", html.escape(text))
            .replace("__CTA__", CTA))
