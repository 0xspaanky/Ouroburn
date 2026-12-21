#!/usr/bin/env python3
"""
OUROBURN - the quota that eats its own tail. Live Claude Code consumption HUD.

  * statusline  : Claude Code pipes its status JSON on stdin; we render a
                  multi-window quota HUD (5-hour + weekly + per-model weekly)
                  with pace, burn rate, projections and run-dry warnings.
  * watch       : full-screen live dashboard (twin ouroboros snakes, burn chart,
                  weekly heatmap) fed by the samples the statusline records.
  * install     : point ~/.claude/settings.json at this script (backs up and
                  remembers your previous statusLine).
  * uninstall   : restore the previous statusLine.
  * demo        : render with synthetic data (never touches your real state).
                  flags: --compact --hot --weekly-only --watch --dashboard
                         --set key=value
  * config      : print the active config (~/.ouroburn/config.json).
  * doctor      : show what OUROBURN sees.

Zero dependencies. Python 3.8+.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
from datetime import datetime

VERSION = "0.2.0"

# --------------------------------------------------------------------------
# paths & config
# --------------------------------------------------------------------------

def home_dir() -> str:
    return os.environ.get("OUROBURN_HOME") or os.path.join(os.path.expanduser("~"), ".ouroburn")


def p(*parts: str) -> str:
    return os.path.join(home_dir(), *parts)


DEFAULT_CONFIG = {
    "layout": "rows",          # rows | compact
    "bar_style": "elapsed",    # elapsed | marker | plain
    "bar_width": 18,
    "compact_extras": [],      # any of: pace, burn, projection
    "plan": "auto",            # auto, or a label to show instead (e.g. "Max")
    "show_context": True,
    "show_cost": True,
    "show_spark": True,
    "show_model_windows": True,  # seven_day_opus / seven_day_sonnet if present
    "sample_every_s": 60,      # min seconds between history samples (unless % moves)
    "history_days": 15,
    "color": "auto",           # auto | truecolor | 256 | none
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(p("config.json"), encoding="utf-8") as f:
            user = json.load(f)
        if isinstance(user, dict):
            cfg.update(user)
    except Exception:
        pass
    return cfg


# --------------------------------------------------------------------------
# colour
# --------------------------------------------------------------------------

class Paint:
    def __init__(self, mode):
        mode = str(mode).lower()            # "256" and 256 both work
        if mode not in ("truecolor", "256", "none"):
            mode = "auto"
        if mode == "auto":
            if os.environ.get("NO_COLOR"):
                mode = "none"
            else:
                mode = "truecolor"
        self.mode = mode

    def fg(self, rgb) -> str:
        if self.mode == "none":
            return ""
        r, g, b = rgb
        if self.mode == "256":
            return f"\x1b[38;5;{16 + 36 * round(r / 255 * 5) + 6 * round(g / 255 * 5) + round(b / 255 * 5)}m"
        return f"\x1b[38;2;{r};{g};{b}m"

    @property
    def reset(self) -> str:
        return "" if self.mode == "none" else "\x1b[0m"

    @property
    def bold(self) -> str:
        return "" if self.mode == "none" else "\x1b[1m"

    def c(self, text: str, rgb, bold: bool = False) -> str:
        if self.mode == "none":
            return text
        return f"{self.bold if bold else ''}{self.fg(rgb)}{text}{self.reset}"


# palette
CYAN = (34, 211, 238)
VIOLET = (167, 139, 250)
PINK = (244, 114, 182)
RED = (244, 63, 94)
GREEN = (74, 222, 128)
AMBER = (251, 191, 36)
WHITE = (241, 245, 249)
DIM = (100, 108, 124)
FAINT = (52, 57, 68)
SOFT = (160, 168, 184)
ELAPSED = (78, 70, 120)  # dim violet: time passed without using quota

GRADIENT = [(0.0, CYAN), (0.45, VIOLET), (0.75, PINK), (1.0, RED)]

STATE_COLOR = {"cool": CYAN, "steady": GREEN, "hot": AMBER, "critical": RED, "idle": DIM}


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def grad(x: float):
    x = max(0.0, min(1.0, x))
    for (x0, c0), (x1, c1) in zip(GRADIENT, GRADIENT[1:]):
        if x <= x1:
            return lerp(c0, c1, (x - x0) / (x1 - x0) if x1 > x0 else 0)
    return GRADIENT[-1][1]


# --------------------------------------------------------------------------
# formatting
# --------------------------------------------------------------------------

def fmt_dur(s: float) -> str:
    s = max(0, int(s))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h{m:02d}m"
    return f"{m}m"


def fmt_when(ts: float) -> str:
    """Local wall-clock for a future timestamp: '14:05', 'Thu 14:05'."""
    dt = datetime.fromtimestamp(ts)
    now = datetime.now()
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    return dt.strftime("%a %H:%M")


def fmt_pct(v: float) -> str:
    return f"{v:.0f}%" if v >= 10 or v == 0 else f"{v:.1f}%"


SPARK = "▁▂▃▄▅▆▇█"


def spark(values, paint: Paint, color_by_level=True) -> str:
    if not values:
        return ""
    top = max(values)
    out = []
    for v in values:
        if top <= 0 or v <= 0:
            out.append(paint.c("·", FAINT))
            continue
        lvl = v / top
        ch = SPARK[min(7, int(lvl * 7.999))]
        out.append(paint.c(ch, grad(lvl) if color_by_level else VIOLET))
    return "".join(out)


# --------------------------------------------------------------------------
# input parsing
# --------------------------------------------------------------------------

WINDOW_LEN = {"five_hour": 5 * 3600}
WINDOW_LABEL = {
    "five_hour": "5h",
    "seven_day": "7d",
    "seven_day_opus": "7d·opus",
    "seven_day_sonnet": "7d·sonnet",
}


def window_len(key: str, resets_at: float | None, now: float) -> int:
    if key in WINDOW_LEN:
        return WINDOW_LEN[key]
    if key.startswith("seven_day"):
        return 7 * 86400
    if resets_at and resets_at - now <= 5 * 3600 + 60:
        return 5 * 3600
    return 7 * 86400


def parse_ts(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        v = float(v)
        return v / 1000.0 if v > 1e12 else v
    if isinstance(v, str):
        s = v.strip()
        try:
            return parse_ts(float(s))
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def extract_windows(data: dict) -> dict:
    """{key: (used_pct, resets_at)} for every window Claude Code reports."""
    out = {}
    rl = data.get("rate_limits")
    if not isinstance(rl, dict):
        return out
    for key, w in rl.items():
        if not isinstance(w, dict):
            continue
        try:
            if w.get("used_percentage") is not None:
                used = float(w["used_percentage"])
            elif w.get("utilization") is not None:   # 0..1 fraction in some payloads
                used = float(w["utilization"])
                used = used * 100 if used <= 1.0 else used
            else:
                continue
        except (TypeError, ValueError):
            continue
        out[key] = (used, parse_ts(w.get("resets_at")))
    return out


def detect_plan(data: dict, override: str = "auto") -> str:
    if override and override != "auto":
        return override
    try:
        with open(os.path.join(os.path.expanduser("~"), ".claude.json"), encoding="utf-8") as f:
            acct = json.load(f).get("oauthAccount") or {}
        blob = " ".join(str(acct.get(k) or "") for k in
                        ("organizationType", "organizationRateLimitTier", "billingType")).lower()
        for tag, label in (("max_20x", "Max 20x"), ("20x", "Max 20x"), ("max_5x", "Max 5x"),
                           ("5x", "Max 5x"), ("max", "Max"), ("team", "Team"),
                           ("enterprise", "Enterprise"), ("pro", "Pro")):
            if tag in blob:
                return label
    except Exception:
        pass
    if data.get("rate_limits"):
        return "Sub"
    return "API"


# --------------------------------------------------------------------------
# history
# --------------------------------------------------------------------------

def read_history() -> list:
    rows = []
    try:
        with open(p("history.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    except FileNotFoundError:
        pass
    return rows


def record_sample(data: dict, windows: dict, history: list, cfg: dict, now: float) -> list:
    """Append a sample if enough time passed or any window moved. Returns history incl. new row."""
    if not windows:
        return history
    row = {"t": round(now), "w": {k: [round(u, 2), round(r) if r else None] for k, (u, r) in windows.items()}}
    ctx = (data.get("context_window") or {}).get("used_percentage")
    if ctx is not None:
        row["ctx"] = ctx
    last = history[-1] if history else None
    if last:
        moved = any((last.get("w", {}).get(k) or [None])[0] != v[0] for k, v in row["w"].items())
        if not moved and now - last.get("t", 0) < cfg["sample_every_s"]:
            return history
    try:
        os.makedirs(home_dir(), exist_ok=True)
        with open(p("history.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
        history = history + [row]
        # occasional compaction
        cutoff = now - cfg["history_days"] * 86400
        if history and history[0].get("t", now) < cutoff - 86400:
            history = [r for r in history if r.get("t", 0) >= cutoff]
            tmp = p("history.jsonl.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                for r in history:
                    f.write(json.dumps(r, separators=(",", ":")) + "\n")
            os.replace(tmp, p("history.jsonl"))
    except OSError:
        pass
    return history


def series(history: list, key: str):
    """[(t, used, resets_at)] for one window, chronological."""
    out = []
    for r in history:
        w = (r.get("w") or {}).get(key)
        if w and w[0] is not None:
            out.append((r["t"], float(w[0]), w[1]))
    return out


def deltas(history: list, key: str):
    """[(t, delta_pct)] consumption increments; window resets handled."""
    out = []
    prev = None
    for t, u, r in series(history, key):
        if prev is not None:
            pt, pu, pr = prev
            same = (r is None or pr is None or abs(r - pr) < 900)
            d = u - pu if same else u
            if d > 0:
                out.append((t, d))
        prev = (t, u, r)
    return out


def bucket(dl, start: float, step: float, n: int):
    b = [0.0] * n
    for t, d in dl:
        i = int((t - start) // step)
        if 0 <= i < n:
            b[i] += d
    return b


# --------------------------------------------------------------------------
# analysis
# --------------------------------------------------------------------------

class Win:
    """Analysis of one rate-limit window."""

    def __init__(self, key: str, used: float, resets_at: float | None, history: list, now: float):
        self.key = key
        self.label = WINDOW_LABEL.get(key, key.replace("_", " "))
        self.used = used
        self.resets_at = resets_at
        self.length = window_len(key, resets_at, now)
        self.left = max(0.0, resets_at - now) if resets_at else None
        self.elapsed = (self.length - self.left) if self.left is not None else None
        self.elapsed_frac = (self.elapsed / self.length) if self.elapsed is not None else None
        self.pace_target = self.elapsed_frac * 100 if self.elapsed_frac is not None else None
        self.pace_delta = (used - self.pace_target) if self.pace_target is not None else None


        # recent burn (%/h) from history inside this same window
        look = 1800 if self.length <= 5 * 3600 else 6 * 3600
        self.burn = None
        self.burn_live = False
        pts = [(t, u) for t, u, r in series(history, key)
               if t >= now - look and (r is None or resets_at is None or abs(r - resets_at) < 900)]
        if len(pts) >= 2 and pts[-1][0] - pts[0][0] >= 120:
            self.burn = max(0.0, (pts[-1][1] - pts[0][1]) / ((pts[-1][0] - pts[0][0]) / 3600))
            self.burn_live = True
        elif self.elapsed and self.elapsed > 0:
            self.burn = used / (self.elapsed / 3600)

        # projection at the reset: blend the live burn (what you're doing now)
        # with the window average (what you've done so far)
        self.projected = None
        if self.elapsed is not None and self.elapsed > self.length * 0.04 and self.left is not None:
            avg = used / (self.elapsed / 3600)
            rate = (0.6 * self.burn + 0.4 * avg) if self.burn_live else avg
            self.projected = used + rate * self.left / 3600

        # when do we hit 100% at the recent burn?
        self.dry_in = None
        if self.burn and self.burn > 0.01 and used < LIMIT:
            self.dry_in = (100 - used) / self.burn * 3600
        self.dries_before_reset = (self.dry_in is not None and self.left is not None and self.dry_in < self.left)

        if used >= LIMIT:
            self.state = "critical"
        elif self.dries_before_reset and (self.projected or 0) >= 100:
            self.state = "critical"
        elif self.projected is None:
            self.state = "cool" if used < 50 else "steady"
        elif self.projected < 70:
            self.state = "cool"
        elif self.projected < 100:
            self.state = "steady"
        elif self.projected < 125:
            self.state = "hot"
        else:
            self.state = "critical"

    @property
    def color(self):
        return STATE_COLOR[self.state]


LIMIT = 99.5  # anything that displays as 100% counts as capped

STATE_RANK = {"idle": 0, "cool": 1, "steady": 2, "hot": 3, "critical": 4}


def order_keys(keys):
    pref = ["five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet"]
    return sorted(keys, key=lambda k: (pref.index(k) if k in pref else 99, k))


# --------------------------------------------------------------------------
# statusline rendering
# --------------------------------------------------------------------------

BAR_STYLE = "elapsed"
CONFIG_PLAN = "auto"


def set_bar_style(style: str):
    global BAR_STYLE
    BAR_STYLE = style if style in ("elapsed", "marker", "plain") else "elapsed"


def bar(w: Win, width: int, paint: Paint) -> str:
    """Usage bar measured against time. Three styles (config "bar_style"):

    elapsed  gradient ━ = used, red ━ = used beyond where time is (overspend),
             violet ━ = time passed without using quota, faint ─ = time ahead
    marker   gradient ━ = used, white ┃ = where even pacing would be now
    plain    gradient ━ = used, nothing else
    """
    filled = w.used / 100 * width
    now_at = round(w.pace_target / 100 * width) if w.pace_target is not None else None
    if BAR_STYLE != "elapsed":
        tick = min(width - 1, int(w.pace_target / 100 * width)) \
            if (BAR_STYLE == "marker" and w.pace_target is not None) else None
        cells = []
        for i in range(width):
            if i == tick:
                cells.append(paint.c("┃", WHITE, bold=True))
            elif i < filled:
                cells.append(paint.c("━" if i < int(filled) else "╸", grad((i + 0.5) / width)))
            else:
                cells.append(paint.c("─", FAINT))
        return "".join(cells)
    cells = []
    for i in range(width):
        if i < filled:
            ch = "━" if i < int(filled) else "╸"   # last cell may be partial
            if now_at is not None and i >= now_at:
                cells.append(paint.c(ch, RED, bold=True))
            else:
                cells.append(paint.c(ch, grad((i + 0.5) / width)))
        elif now_at is not None and i < now_at:
            cells.append(paint.c("━", ELAPSED))
        else:
            cells.append(paint.c("─", FAINT))
    return "".join(cells)


def orb(state: str, paint: Paint, now: float) -> str:
    frames = {"critical": "◉●◉●", "hot": "◉◎◉◎", "steady": "◉◎○◎", "cool": "◎○◌○", "idle": "○○○○"}
    ch = frames.get(state, "◉◉◉◉")[int(now) % 4]
    return paint.c(ch, STATE_COLOR.get(state, CYAN), bold=True)


def verdict(w: Win, paint: Paint) -> str:
    if w.used >= LIMIT:
        return paint.c(f"■ limit · back {fmt_when(w.resets_at)}" if w.resets_at else "■ limit", RED, bold=True)
    if w.dries_before_reset and w.dry_in is not None and (w.projected or 0) >= 100:
        when = fmt_dur(w.dry_in) if w.dry_in < 6 * 3600 else fmt_when(time.time() + w.dry_in)
        return paint.c(f"▲ dry {'in ' if w.dry_in < 6 * 3600 else ''}{when}", RED, bold=True)
    if w.projected is not None:
        sym = "✓" if w.projected < 100 else "▲"
        return paint.c(f"→{w.projected:.0f}% {sym}", w.color)
    return paint.c("warming up", DIM)


def pace_txt(w: Win, paint: Paint) -> str:
    if w.pace_delta is None:
        return ""
    d = w.pace_delta
    if abs(d) < 3:
        return paint.c("on pace", GREEN)
    if d > 0:
        return paint.c(f"+{d:.0f}% ahead", AMBER if d < 15 else RED)
    return paint.c(f"{d:.0f}% under", CYAN)


def render_statusline(data: dict, history: list, cfg: dict, paint: Paint, now: float) -> str:
    windows = extract_windows(data)
    wins = [Win(k, *windows[k], history, now) for k in order_keys(windows)]
    if not cfg.get("show_model_windows", True):
        wins = [w for w in wins if w.key in ("five_hour", "seven_day")]

    worst = max((w.state for w in wins), key=lambda s: STATE_RANK[s], default="idle")
    model = (data.get("model") or {}).get("display_name") or (data.get("model") or {}).get("id") or "Claude"
    plan = detect_plan(data, cfg.get("plan", "auto"))
    width = int(cfg.get("bar_width", 18))
    set_bar_style(cfg.get("bar_style", "elapsed"))

    ctx = (data.get("context_window") or {}).get("used_percentage")
    cost = (data.get("cost") or {}).get("total_cost_usd")

    def ctx_txt():
        if ctx is None or not cfg.get("show_context", True):
            return ""
        c = float(ctx)
        n = 8
        f = round(c / 100 * n)
        col = GREEN if c < 50 else AMBER if c < 80 else RED
        return (paint.c("ctx ", DIM) + paint.c("▰" * f, col) + paint.c("▱" * (n - f), FAINT)
                + " " + paint.c(fmt_pct(c), col))

    def cost_txt():
        if cost is None or not cfg.get("show_cost", True) or not float(cost):
            return ""
        return paint.c(f"${float(cost):.2f}", SOFT)

    sep = paint.c("  ", DIM)

    if cfg.get("layout") == "compact":
        parts = [orb(worst, paint, now) + " " + paint.c(model, WHITE, bold=True)]
        for w in wins[:2]:
            seg = [paint.c(w.label, SOFT) + " " + bar(w, max(6, width // 2), paint) + " "
                   + paint.c(fmt_pct(w.used), w.color, bold=True)]
            extras = cfg.get("compact_extras") or []
            if "pace" in extras and pace_txt(w, paint):
                seg.append(pace_txt(w, paint))
            if "burn" in extras and w.burn is not None:
                # weekly burn reads better per day than per hour
                seg.append(paint.c(f"{w.burn:.1f}%/h" if w.length <= 5 * 3600
                                   else f"{w.burn * 24:.1f}%/d", SOFT))
            if "projection" in extras:
                seg.append(verdict(w, paint))
            elif w.used >= LIMIT:
                seg.append(paint.c("■ limit", RED, bold=True))   # reset time is in the next cell
            elif w.dries_before_reset and (w.projected or 0) >= 100:
                seg.append(verdict(w, paint))   # always warn when running out
            parts.append(" ".join(seg))
            if w.left is not None:
                parts.append(paint.c("↺ " + fmt_dur(w.left), DIM))  # reset countdown, own cell
        if ctx_txt():
            parts.append(ctx_txt())
        return paint.c(" │ ", FAINT).join(parts)

    # rows layout
    head = [orb(worst, paint, now) + " " + paint.c("OUROBURN", VIOLET, bold=True),
            paint.c(model, WHITE, bold=True) + " " + paint.c(plan, DIM)]
    if ctx_txt():
        head.append(ctx_txt())
    if cost_txt():
        head.append(cost_txt())
    lines = [sep.join(head)]

    if not wins:
        lines.append(paint.c("  no quota data yet · it appears after your first reply on a subscription plan", DIM))
        return "\n".join(lines)

    label_w = max(len(w.label) for w in wins)
    for w in wins:
        seg = [paint.c(w.label.rjust(label_w), SOFT, bold=True) + " " + bar(w, width, paint) + " "
               + paint.c(fmt_pct(w.used).rjust(4), w.color, bold=True)]
        if w.left is not None:
            seg.append(paint.c("↺ " + fmt_dur(w.left), DIM))
        if cfg.get("show_spark", True):
            if w.length <= 5 * 3600:
                # last 2h in 10-minute buckets
                sp = bucket(deltas(history, w.key), now - 7200, 600, 12)
                if any(sp):
                    seg.append(spark(sp, paint))
                if w.burn is not None:
                    seg.append(paint.c(f"{w.burn:.1f}%/h", SOFT))
            elif w.key == "seven_day":
                # last 7 days, per day
                start = (now // 86400 - 6) * 86400
                sp = bucket(deltas(history, w.key), start, 86400, 7)
                if any(sp):
                    seg.append(spark(sp, paint))
        pt = pace_txt(w, paint)
        if pt:
            seg.append(pt)
        seg.append(verdict(w, paint))
        lines.append(sep.join(seg))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# live dashboard
# --------------------------------------------------------------------------

def ellipse_cells(cx, cy, rx, ry):
    """Distinct cells along an ellipse, clockwise from 12 o'clock."""
    cells, seen = [], set()
    for i in range(600):
        a = 2 * math.pi * i / 600
        c = (int(round(cx + rx * math.sin(a))), int(round(cy - ry * math.cos(a))))
        if c not in seen:
            seen.add(c)
            cells.append(c)
    return cells


def snake(canvas, colors, cx, cy, rx, ry, frac, pace, body, color_fn, head_color, now):
    """The ouroboros: a snake that grows clockwise from its tail at 12 o'clock.
    Its length is the share of the quota used; at 100 % the head bites the tail."""
    cells = ellipse_cells(cx, cy, rx, ry)
    n = len(cells)
    length = max(0, min(n, int(round(frac * n))))
    pace_i = min(n - 1, int(pace * n)) if pace is not None else None
    for i, (x, y) in enumerate(cells):
        if not (0 <= y < len(canvas) and 0 <= x < len(canvas[0])):
            continue
        if i < length:
            if i == length - 1:
                ch, col = "◉", head_color                      # head
            elif i < 2:
                ch, col = "∙•"[i], color_fn(i / n)             # tapering tail
            else:
                # scales ripple along the body towards the head
                wave = 0.5 + 0.5 * math.sin(i * 0.55 - now * 5)
                ch, col = body, lerp(color_fn(i / n), WHITE, 0.35 * wave)
            if i == pace_i and i != length - 1:
                ch, col = "◈", WHITE
        elif i == pace_i:
            ch, col = "◇", WHITE
        elif i == length and 0 < length < n:
            ch, col = "∘", lerp(FAINT, head_color, 0.5)         # next bite
        else:
            ch, col = "·", FAINT
        canvas[y][x], colors[y][x] = ch, col


def put(canvas, colors, x, y, text, color):
    for i, ch in enumerate(text):
        if 0 <= y < len(canvas) and 0 <= x + i < len(canvas[0]):
            canvas[y][x + i] = ch
            colors[y][x + i] = color


def ouroboros(wins: dict, paint: Paint, now: float):
    """Two ouroboros snakes: outer = weekly, inner = 5-hour."""
    W, H = 31, 15
    canvas = [[" "] * W for _ in range(H)]
    colors = [[None] * W for _ in range(H)]
    cx, cy = W // 2, H // 2
    wk, fh = wins.get("seven_day"), wins.get("five_hour")
    if wk:
        snake(canvas, colors, cx, cy, 14, 7, wk.used / 100, wk.elapsed_frac,
              "●", grad, wk.color, now)
    if fh:
        snake(canvas, colors, cx, cy, 8, 4, fh.used / 100, fh.elapsed_frac,
              "▪", lambda f: lerp(CYAN, PINK, f), fh.color, now)
    main = wk or fh
    if main:
        pulse = 0.6 + 0.4 * (0.5 + 0.5 * math.sin(now * 2.2))
        core_col = lerp(FAINT, main.color, pulse)
        put(canvas, colors, cx - 2, cy - 1, f"{main.used:>3.0f}%", core_col)
        put(canvas, colors, cx - 2, cy, "WEEK" if wk else " 5H ", DIM)
        put(canvas, colors, cx - 3, cy + 1, main.state.upper().center(6), main.color)
    out = []
    for y in range(H):
        row = []
        for x in range(W):
            ch, col = canvas[y][x], colors[y][x]
            row.append(paint.c(ch, col) if col else ch)
        out.append("".join(row))
    return out


def vis_len(s: str) -> int:
    n, i = 0, 0
    while i < len(s):
        if s[i] == "\x1b":
            j = s.find("m", i)
            i = j + 1 if j != -1 else len(s)
            continue
        n += 1
        i += 1
    return n


def pad(s: str, w: int) -> str:
    return s + " " * max(0, w - vis_len(s))


def stats_block(w: Win, paint: Paint, width: int):
    title = paint.c(f"{w.label.upper()} WINDOW", w.color, bold=True)
    lines = [title, bar(w, width, paint) + " " + paint.c(fmt_pct(w.used), w.color, bold=True)]

    def kv(k, v):
        lines.append(paint.c(f"{k:<10}", DIM) + v)

    if w.left is not None:
        kv("resets", paint.c(f"{fmt_when(w.resets_at)}", WHITE) + paint.c(f"  (in {fmt_dur(w.left)})", DIM))
    if w.pace_target is not None:
        kv("pace", paint.c(f"{w.pace_target:.0f}% elapsed  ", SOFT) + pace_txt(w, paint))
    if w.burn is not None:
        unit = f"{w.burn:.1f}%/h" if w.length <= 5 * 3600 else f"{w.burn:.2f}%/h · {w.burn * 24:.0f}%/day"
        kv("burn now", paint.c(unit, SOFT))
    if w.left and w.used < LIMIT:
        budget = (100 - w.used) / (w.left / 3600)
        kv("budget", paint.c(f"{budget:.2f}%/h to land at 100%", SOFT))
    kv("verdict", verdict(w, paint))
    return lines


def render_dashboard(data: dict, history: list, paint: Paint, now: float, data_age: float | None) -> str:
    cols, rows = shutil.get_terminal_size((100, 40))
    windows = extract_windows(data)
    wins = {k: Win(k, *windows[k], history, now) for k in order_keys(windows)}
    model = (data.get("model") or {}).get("display_name") or "—"
    plan = detect_plan(data, CONFIG_PLAN) if data else "—"
    worst = max((w.state for w in wins.values()), key=lambda s: STATE_RANK[s], default="idle")

    out = []
    head = (orb(worst, paint, now) + " " + paint.c("O U R O B U R N", VIOLET, bold=True)
            + paint.c("   the quota that eats its own tail", DIM))
    right = paint.c(f"{model} · {plan} · {datetime.now().strftime('%a %H:%M:%S')}", SOFT)
    out.append(pad(head, cols - vis_len(right) - 1) + right)
    out.append(paint.c("─" * (cols - 1), FAINT))

    # snakes + stats side by side
    rx = ouroboros(wins, paint, now)
    side = []
    bw = max(14, min(30, cols - 31 - 30))
    for k in ("five_hour", "seven_day"):
        if k in wins:
            side += stats_block(wins[k], paint, bw) + [""]
    for k, w in wins.items():
        if k not in ("five_hour", "seven_day"):
            side.append(paint.c(f"{w.label:<10}", DIM) + bar(w, bw, paint) + " "
                        + paint.c(fmt_pct(w.used), w.color, bold=True) + "  " + verdict(w, paint))
    if not wins:
        side = [paint.c("Waiting for Claude Code…", SOFT),
                paint.c("Samples arrive each time the status line refreshes", DIM),
                paint.c("on a subscription (Pro / Max) session.", DIM)]
    for i in range(max(len(rx), len(side))):
        left = rx[i] if i < len(rx) else " " * 31
        out.append(" " + left + "   " + (side[i] if i < len(side) else ""))

    # burn chart: last 5h, 10-min buckets
    out.append(paint.c("─" * (cols - 1), FAINT))
    n = max(10, min(30, (cols - 12) // 2))
    step = 18000 / 30
    start = now - n * step
    b = bucket(deltas(history, "five_hour"), start, step, n)
    top = max(b) if any(b) else 0
    out.append(paint.c("BURN", VIOLET, bold=True) + paint.c(f"  5-hour usage per 10 min · last {fmt_dur(n * step)}"
                                                            + (f" · peak {top:.1f}%" if top else ""), DIM))
    hgt = 5
    for lvl in range(hgt, 0, -1):
        row = []
        for v in b:
            if top <= 0:
                row.append("  ")
                continue
            h = v / top * hgt
            if h >= lvl:
                row.append(paint.c("██", grad(v / top)))
            elif h > lvl - 1 and v > 0:
                ch = SPARK[min(7, int((h - (lvl - 1)) * 8))]
                row.append(paint.c(ch * 2, grad(v / top)))
            else:
                row.append(paint.c(" ·" if lvl == 1 else "  ", FAINT))
        out.append("  " + "".join(row))
    axis = "".join((datetime.fromtimestamp(start + i * step).strftime("%H:%M") + " " * 7)[:12]
                   if i % 6 == 0 else "" for i in range(n))
    out.append("  " + paint.c(axis[: n * 2], DIM))

    # weekly heatmap
    if rows - len(out) >= 11:
        out.append(paint.c("─" * (cols - 1), FAINT))
        out.append(paint.c("HEATMAP", VIOLET, bold=True) + paint.c("  weekly-limit consumption by hour · last 7 days", DIM))
        dl = [(t, d) for t, d in deltas(history, "seven_day") if t >= now - 7 * 86400]
        grid = {}
        for t, d in dl:
            dt = datetime.fromtimestamp(t)
            key = (dt.date(), dt.hour)
            grid[key] = grid.get(key, 0) + d
        mx = max(grid.values()) if grid else 0
        cw = 2 if cols >= 60 else 1
        hours_hdr = "".join((f"{h:<2}" if h % 3 == 0 else "  ")[:cw] if cw == 2 else ("|" if h % 6 == 0 else " ")
                            for h in range(24))
        out.append("       " + paint.c(hours_hdr, DIM))
        today = datetime.fromtimestamp(now).date()
        for back in range(6, -1, -1):
            day = datetime.fromtimestamp(now - back * 86400).date()
            row = []
            total = 0.0
            for h in range(24):
                v = grid.get((day, h), 0)
                total += v
                if v <= 0:
                    row.append(paint.c("·".ljust(cw), FAINT))
                else:
                    lvl = v / mx
                    ch = "░▒▓█"[min(3, int(lvl * 3.999))]
                    row.append(paint.c(ch * cw, grad(lvl)))
            lbl = day.strftime("%a") + (" ◂" if day == today else "  ")
            out.append(" " + paint.c(lbl, SOFT if day == today else DIM) + " " + "".join(row)
                       + "  " + paint.c(f"{total:5.1f}%" if total else "    —", SOFT))

    # footer
    out.append(paint.c("─" * (cols - 1), FAINT))
    age = (f"last signal {fmt_dur(data_age)} ago" if data_age is not None and data_age >= 60
           else "live" if data_age is not None else "no signal yet")
    foot = paint.c(f" {len(history)} samples · {age} · ", DIM) + paint.c("◇", WHITE) + paint.c(" pace   ", DIM) + paint.c("◉", WHITE) + paint.c(" head = used  ·  q quits", DIM)
    out.append(foot)
    return "\n".join(o for o in out[: rows - 1])


def load_last():
    try:
        st = os.stat(p("last.json"))
        with open(p("last.json"), encoding="utf-8") as f:
            return json.load(f), st.st_mtime
    except Exception:
        return {}, None


def watch(interval: float = 1.0, cfg: dict | None = None):
    global CONFIG_PLAN
    cfg = cfg or load_config()
    paint = Paint(cfg.get("color", "auto"))
    set_bar_style(cfg.get("bar_style", "elapsed"))
    CONFIG_PLAN = cfg.get("plan", "auto")
    out = sys.stdout
    restore = None
    try:
        import termios
        import tty
        import select
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        restore = lambda: termios.tcsetattr(fd, termios.TCSADRAIN, old)

        def key_pressed(timeout):
            r, _, _ = select.select([sys.stdin], [], [], timeout)
            return sys.stdin.read(1) if r else None
    except Exception:
        try:
            import msvcrt

            def key_pressed(timeout):
                end = time.time() + timeout
                while time.time() < end:
                    if msvcrt.kbhit():
                        return msvcrt.getwch()
                    time.sleep(0.05)
                return None
        except Exception:
            def key_pressed(timeout):
                time.sleep(timeout)
                return None

    out.write("\x1b[?1049h\x1b[?25l")
    try:
        hist_cache, hist_mtime = [], None
        while True:
            now = time.time()
            data, mtime = load_last()
            try:
                hm = os.stat(p("history.jsonl")).st_mtime
            except OSError:
                hm = None
            if hm != hist_mtime:
                hist_cache, hist_mtime = read_history(), hm
            frame = render_dashboard(data, hist_cache, paint, now, (now - mtime) if mtime else None)
            out.write("\x1b[H" + frame.replace("\n", "\x1b[K\n") + "\x1b[K\x1b[J")
            out.flush()
            k = key_pressed(interval)
            if k and k.lower() == "q":
                break
    except KeyboardInterrupt:
        pass
    finally:
        out.write("\x1b[?25h\x1b[?1049l")
        out.flush()
        if restore:
            restore()


# --------------------------------------------------------------------------
# install / uninstall
# --------------------------------------------------------------------------

def settings_path() -> str:
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"),
                        "settings.json")


def install():
    os.makedirs(home_dir(), exist_ok=True)
    target = p("ouroburn.py")
    src = os.path.abspath(__file__)
    if os.path.abspath(target) != src:
        shutil.copyfile(src, target)
    if not os.path.exists(p("config.json")):
        with open(p("config.json"), "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)

    sp = settings_path()
    settings = {}
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            settings = json.load(f)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copyfile(sp, p(f"settings.backup.{stamp}.json"))
    prev = settings.get("statusLine")
    if prev and "ouroburn" not in json.dumps(prev):
        with open(p("previous_statusline.json"), "w", encoding="utf-8") as f:
            json.dump(prev, f, indent=2)

    py = "py -3" if os.name == "nt" else "python3"
    settings["statusLine"] = {"type": "command", "command": f'{py} "{target}"', "padding": 0}
    os.makedirs(os.path.dirname(sp), exist_ok=True)
    tmp = sp + ".ouroburn.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")
    os.replace(tmp, sp)
    print(f"OUROBURN {VERSION} installed → {target}")
    print(f"statusLine set in {sp}")
    if prev and "ouroburn" not in json.dumps(prev):
        print("previous statusLine saved; `ouroburn.py uninstall` restores it")
    print("live dashboard:  python3 ~/.ouroburn/ouroburn.py watch")


def uninstall():
    sp = settings_path()
    with open(sp, encoding="utf-8") as f:
        settings = json.load(f)
    prev = None
    try:
        with open(p("previous_statusline.json"), encoding="utf-8") as f:
            prev = json.load(f)
    except FileNotFoundError:
        pass
    if prev:
        settings["statusLine"] = prev
    else:
        settings.pop("statusLine", None)
    tmp = sp + ".ouroburn.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")
    os.replace(tmp, sp)
    print("statusLine " + ("restored to the previous one" if prev else "removed"))
    print(f"history kept in {home_dir()} (delete it to wipe)")


# --------------------------------------------------------------------------
# demo & doctor
# --------------------------------------------------------------------------

def demo_payload(now: float, scenario: str):
    import random
    rnd = random.Random(7)
    wk_reset = now + 2.6 * 86400
    fh_reset = now + 1.9 * 3600
    hist = []
    wk, fh, fh_r = 0.0, 0.0, None
    t = wk_reset - 7 * 86400
    heavy = 1.5 if scenario == "hot" else 0.8
    while t < now:
        dt = datetime.fromtimestamp(t)
        active = 9 <= dt.hour <= 23 and rnd.random() < 0.85
        r5 = fh_reset - math.ceil((fh_reset - t) / 18000) * 18000 + 18000
        if fh_r != r5:
            fh, fh_r = 0.0, r5
        if active:
            burst = rnd.random() ** 2 * heavy * (2.2 if dt.hour in (10, 11, 15, 16, 21) else 1)
            fh = min(100, fh + burst * 4.2)
            wk = min(100, wk + burst * 0.36)
        hist.append({"t": round(t), "w": {"five_hour": [round(fh, 2), round(r5)],
                                          "seven_day": [round(wk, 2), round(wk_reset)],
                                          "seven_day_opus": [round(wk * 0.62, 2), round(wk_reset)]}})
        t += 300
    last = hist[-1]["w"]
    data = {
        "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
        "context_window": {"used_percentage": 37},
        "cost": {"total_cost_usd": 4.18},
        "rate_limits": {k: {"used_percentage": v[0], "resets_at": v[1]} for k, v in last.items()},
    }
    return data, hist


def demo(args):
    """Synthetic data; ignores your config and account so output is the same for everyone.
    Flags: --hot  --weekly-only  --compact  --watch  --dashboard  --set key=value (repeatable)."""
    global CONFIG_PLAN
    now = time.time()
    scenario = "hot" if "--hot" in args else "normal"
    data, hist = demo_payload(now, scenario)
    if "--weekly-only" in args:
        data["rate_limits"] = {"seven_day": data["rate_limits"]["seven_day"]}
        for r in hist:
            r["w"] = {"seven_day": r["w"]["seven_day"]}
    cfg = dict(DEFAULT_CONFIG, plan="Max")
    if "--compact" in args:
        cfg["layout"] = "compact"
    for i, a in enumerate(args):
        if a == "--set" and i + 1 < len(args) and "=" in args[i + 1]:
            k, v = args[i + 1].split("=", 1)
            try:
                cfg[k] = json.loads(v)
            except ValueError:
                cfg[k] = v
    CONFIG_PLAN = cfg["plan"]
    set_bar_style(cfg.get("bar_style", "elapsed"))
    paint = Paint(cfg.get("color", "auto"))
    if "--watch" in args:
        import tempfile
        d = tempfile.mkdtemp(prefix="ouroburn-demo-")
        os.environ["OUROBURN_HOME"] = d
        with open(p("last.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)
        with open(p("history.jsonl"), "w", encoding="utf-8") as f:
            for r in hist:
                f.write(json.dumps(r) + "\n")
        watch(cfg=cfg)
        shutil.rmtree(d, ignore_errors=True)
        return
    if "--dashboard" in args:  # one static frame
        print(render_dashboard(data, hist, paint, now, 5))
        return
    print(render_statusline(data, hist, cfg, paint, now))


def show_config():
    cfg = load_config()
    print(f"# {p('config.json')}")
    print(json.dumps(cfg, indent=2))


def doctor():
    data, mtime = load_last()
    print(f"OUROBURN {VERSION}  home={home_dir()}")
    print(f"settings: {settings_path()}")
    try:
        with open(settings_path(), encoding="utf-8") as f:
            print("statusLine:", json.dumps(json.load(f).get("statusLine")))
    except Exception as e:
        print("statusLine: (unreadable)", e)
    print(f"history samples: {len(read_history())}")
    if mtime:
        print(f"last payload: {fmt_dur(time.time() - mtime)} ago")
        print("rate_limits:", json.dumps(data.get("rate_limits"), indent=2))
    else:
        print("last payload: none yet (start a Claude Code session)")


# --------------------------------------------------------------------------
# entry
# --------------------------------------------------------------------------

def statusline_main():
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}
    cfg = load_config()
    now = time.time()
    try:
        if not data:
            raise OSError("empty payload, keep the last good one")
        os.makedirs(home_dir(), exist_ok=True)
        tmp = p("last.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, p("last.json"))
    except OSError:
        pass
    try:
        history = read_history()
        history = record_sample(data, extract_windows(data), history, cfg, now)
        sys.stdout.write(render_statusline(data, history, cfg, Paint(cfg.get("color", "auto")), now))
    except Exception:
        # a status line must never crash the host
        model = (data.get("model") or {}).get("display_name", "")
        sys.stdout.write(f"◉ OUROBURN {model}")


def main(argv):
    if len(argv) > 1:
        cmd, rest = argv[1], argv[2:]
        if cmd == "watch":
            return watch()
        if cmd == "install":
            return install()
        if cmd == "uninstall":
            return uninstall()
        if cmd == "demo":
            return demo(rest)
        if cmd == "config":
            return show_config()
        if cmd == "doctor":
            return doctor()
        if cmd in ("-v", "--version", "version"):
            print(VERSION)
            return
        if cmd in ("-h", "--help", "help"):
            print(__doc__)
            return
    if sys.stdin.isatty():
        print(__doc__)
        return
    statusline_main()


if __name__ == "__main__":
    main(sys.argv)
