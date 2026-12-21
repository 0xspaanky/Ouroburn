#!/usr/bin/env python3
"""Regenerate the README screenshots in assets/ from the real renderer.

    python3 scripts/screenshots.py

Each image is the exact ANSI output of `ouroburn.py demo ...`, converted to an
SVG terminal window. Every character is placed on a fixed grid, so the result
does not depend on the viewer's font metrics.
"""
from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
sys.path.insert(0, ROOT)
import ouroburn as o  # noqa: E402

CELL_W, LINE_H, FONT = 8.6, 20, 14.2
PAD_X, PAD_TOP, PAD_BOTTOM = 18, 44, 16
BG, FG, CHROME = "#0d1117", "#c9d1d9", "#161b22"
ANSI = re.compile(r"\x1b\[([0-9;]*)m")


def parse(ansi: str):
    """ANSI text -> list of lines, each a list of (char, colour, bold)."""
    lines, cur = [], []
    color, bold = FG, False
    pos = 0
    for m in ANSI.finditer(ansi + "\x1b[0m"):
        for ch in ansi[pos:m.start()]:
            if ch == "\n":
                lines.append(cur)
                cur = []
            else:
                cur.append((ch, color, bold))
        codes = [int(c) for c in m.group(1).split(";") if c] or [0]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                color, bold = FG, False
            elif c == 1:
                bold = True
            elif c == 38 and codes[i + 1:i + 2] == [2]:
                r, g, b = codes[i + 2:i + 5]
                color = f"#{r:02x}{g:02x}{b:02x}"
                i += 4
            i += 1
        pos = m.end()
    lines.append(cur)
    while lines and not lines[-1]:
        lines.pop()
    return lines


BLOCKS = "▁▂▃▄▅▆▇█"
SHADES = {"░": 0.32, "▒": 0.55, "▓": 0.8}


def shape(ch: str, x: float, top: float, color: str):
    """Bars, blocks and shades drawn as rectangles: crisp in any font."""
    mid = top + LINE_H / 2 - 1
    r = lambda x0, y0, w, h, extra="": (f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" '
                                        f'height="{h:.1f}" fill="{color}"{extra}/>')
    if ch == "━":
        return r(x, mid - 1.75, CELL_W + 0.3, 3.5)
    if ch == "─":
        return r(x, mid - 0.5, CELL_W + 0.3, 1)
    if ch == "╸":
        return r(x, mid - 1.75, CELL_W / 2, 3.5)
    if ch == "┃":
        return r(x + CELL_W / 2 - 1.25, top + 2, 2.5, LINE_H - 4)
    if ch in BLOCKS:
        h = LINE_H * (BLOCKS.index(ch) + 1) / 8
        return r(x + 0.4, top + LINE_H - h, CELL_W - 0.8, h)
    if ch in SHADES:
        return r(x + 0.4, top + 1, CELL_W - 0.8, LINE_H - 2, f' fill-opacity="{SHADES[ch]}"')
    if ch == "▰":
        return r(x + 1, mid - 4, CELL_W - 2, 8, ' rx="1.5"')
    if ch == "▱":
        return (f'<rect x="{x + 1.5:.1f}" y="{mid - 3.5:.1f}" width="{CELL_W - 3:.1f}" height="7" rx="1.5" '
                f'fill="none" stroke="{color}" stroke-width="1"/>')
    return None


def svg(ansi: str, title: str, cols: int | None = None) -> str:
    lines = parse(ansi)
    cols = cols or max((len(l) for l in lines), default=10)
    w = int(PAD_X * 2 + cols * CELL_W)
    h = int(PAD_TOP + len(lines) * LINE_H + PAD_BOTTOM)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'<rect width="{w}" height="{h}" rx="10" fill="{BG}"/>',
        f'<path d="M0 10a10 10 0 0 1 10-10h{w - 20}a10 10 0 0 1 10 10v20H0z" fill="{CHROME}"/>',
        '<circle cx="18" cy="15" r="5.5" fill="#ff5f57"/><circle cx="36" cy="15" r="5.5" fill="#febc2e"/>'
        '<circle cx="54" cy="15" r="5.5" fill="#28c840"/>',
        f'<text x="{w / 2}" y="19.5" fill="#8b949e" font-family="ui-sans-serif,system-ui,sans-serif" '
        f'font-size="12" text-anchor="middle">{html.escape(title)}</text>',
        f'<g font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,\'DejaVu Sans Mono\',monospace" '
        f'font-size="{FONT}">',
    ]
    for li, line in enumerate(lines):
        top = PAD_TOP + li * LINE_H
        y = top + FONT
        run, run_style = [], None
        for ci, (ch, color, bold) in enumerate(line + [(" ", None, False)]):
            sh = shape(ch, PAD_X + ci * CELL_W, top, color) if color else None
            if sh:
                out.append(sh)
                ch = " "          # flush the text run; the cell is drawn
            style = (color, bold)
            if ch == " " or style != run_style:
                if run:
                    xs = " ".join(f"{PAD_X + c * CELL_W:.1f}" for c, _ in run)
                    txt = html.escape("".join(t for _, t in run))
                    weight = ' font-weight="bold"' if run_style[1] else ""
                    out.append(f'<text x="{xs}" y="{y}" fill="{run_style[0]}"{weight}>{txt}</text>')
                run, run_style = [], style
            if ch != " ":
                run.append((ci, ch))
                run_style = style
    out.append("</g></svg>")
    return "\n".join(out)


def demo(*args, cols=100, lines=48) -> str:
    env = dict(os.environ, COLUMNS=str(cols), LINES=str(lines), OUROBURN_HOME=os.path.join(ROOT, ".demo-home"))
    env.pop("NO_COLOR", None)
    return subprocess.run([sys.executable, os.path.join(ROOT, "ouroburn.py"), "demo", *args],
                          capture_output=True, text=True, env=env, check=True).stdout


def bar_matrix() -> str:
    """Every bar style against four situations, built from the real bar()."""
    paint = o.Paint("truecolor")
    now = time.time()
    week = 7 * 86400
    cases = [("under pace", 22, 0.55), ("on pace", 50, 0.5), ("ahead of pace", 84, 0.63), ("at the limit", 100, 0.7)]
    styles = ["elapsed", "marker", "plain"]
    width = 18
    head = "  " + "".join(paint.c(s.ljust(width + 8), o.SOFT, bold=True) for s in styles)
    rows = [head, ""]
    for name, used, el in cases:
        w = o.Win("seven_day", used, now + week * (1 - el), [], now)
        pct = paint.c(f"{used:>3}%", w.color, bold=True)
        row = "  "
        for s in styles:
            o.set_bar_style(s)
            row += o.bar(w, width, paint) + " " + pct + "   "
        rows.append(row + paint.c(f"{name} ({el:.0%} of week gone)", o.DIM))
    o.set_bar_style("elapsed")
    return "\n".join(rows)


def main():
    os.makedirs(ASSETS, exist_ok=True)
    shots = {
        "rows.svg": (demo(), "layout: rows (default)"),
        "compact.svg": (demo("--compact"), "layout: compact"),
        "compact-weekly.svg": (demo("--compact", "--weekly-only"), "compact, weekly window only"),
        "compact-extras.svg": (demo("--compact", "--set", 'compact_extras=["pace","burn","projection"]'),
                               'compact + compact_extras: ["pace", "burn", "projection"]'),
        "limit.svg": (demo("--hot", "--compact"), "when you hit the limit"),
        "agents.svg": (demo("--agents", "--set", "gemini_daily_requests=1000"), "Claude Code + Codex + Gemini (rows)"),
        "status.svg": (demo("--status", "--weekly-only", "--set", "bar_width=12"), "ouroburn status · for tmux and shell prompts"),
        "dashboard-keys.svg": (demo("--dashboard", "--keys", cols=100, lines=40),
                               "ouroburn watch · API keys panel"),
        "dashboard-codex.svg": (demo("--dashboard", "--focus", "codex", cols=100, lines=30),
                                "ouroburn watch --agent codex"),
        "bars.svg": (bar_matrix(), "bar_style: elapsed · marker · plain"),
        "dashboard.svg": (demo("--dashboard", cols=100, lines=46), "ouroburn.py watch"),
    }
    for name, (ansi, title) in shots.items():
        with open(os.path.join(ASSETS, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(svg(ansi, title))
        print("wrote", os.path.join("assets", name))


if __name__ == "__main__":
    main()
