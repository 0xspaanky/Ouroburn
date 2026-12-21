#!/usr/bin/env python3
"""
OUROBURN - the quota that eats its own tail. Live Claude Code consumption HUD.

  * statusline  : Claude Code pipes its status JSON on stdin; we render a
                  multi-window quota HUD (5-hour + weekly + per-model weekly)
                  with pace, burn rate, projections and run-dry warnings.
  * watch       : full-screen live dashboard (twin ouroboros snakes, burn chart,
                  weekly heatmap). `watch --agent codex|gemini` to focus another CLI.
  * status      : one line for every agent, for tmux / shell prompts.
                  flags: --agent NAME  --plain  --tmux
  * install     : point ~/.claude/settings.json at this script (backs up and
                  remembers your previous statusLine). `update` is an alias.
  * uninstall   : restore the previous statusLine.
  * demo        : render with synthetic data (never touches your real state).
                  flags: --compact --hot --weekly-only --agents --status
                         --watch --dashboard --focus codex|gemini
                         --set key=value
  * config      : print the active config (~/.ouroburn/config.json).
  * sdk         : install Anthropic's Python SDK into ~/.ouroburn/sdk; only the
                  dashboard's API-key panel needs it.
  * doctor      : show what OUROBURN sees.

Also reads OpenAI Codex CLI and Google Gemini CLI session logs (no hooks needed).

Zero dependencies. Python 3.8+.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone

VERSION = "0.4.1"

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
    "agents": "auto",          # other CLIs to show: auto | [] | ["codex", "gemini"]
    "gemini_daily_requests": 0,  # your Gemini daily request limit; 0 = just count
    "keys_panel": "auto",      # API-key usage in the dashboard: auto (if an admin key is set) | true | false
    "admin_key_file": "",      # file holding an Admin API key; or set OUROBURN_ADMIN_KEY
    "keys_refresh_min": 15,    # how often the dashboard re-reads per-key usage
    "keys_rows": 8,            # how many keys the panel lists
    "key_budgets": {},         # weekly USD budget per key name or id, e.g. {"alice": 100}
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
        if mode not in ("truecolor", "256", "none", "tmux"):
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
        if self.mode == "tmux":
            return f"#[fg=#{r:02x}{g:02x}{b:02x}]"
        if self.mode == "256":
            return f"\x1b[38;5;{16 + 36 * round(r / 255 * 5) + 6 * round(g / 255 * 5) + round(b / 255 * 5)}m"
        return f"\x1b[38;2;{r};{g};{b}m"

    @property
    def reset(self) -> str:
        return {"none": "", "tmux": "#[default]"}.get(self.mode, "\x1b[0m")

    @property
    def bold(self) -> str:
        return {"none": "", "tmux": "#[bold]"}.get(self.mode, "\x1b[1m")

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


def fmt_tokens(n: float) -> str:
    n = float(n or 0)
    for unit, div in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if n >= div:
            return f"{n / div:.1f}{unit}"
    return f"{n:.0f}"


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

WINDOW_LEN = {"five_hour": 5 * 3600, "daily": 86400}
WINDOW_LABEL = {
    "five_hour": "5h",
    "seven_day": "7d",
    "seven_day_opus": "7d·opus",
    "seven_day_sonnet": "7d·sonnet",
    "daily": "day",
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

def hist_file(agent: str = "claude") -> str:
    return p("history.jsonl" if agent == "claude" else f"history-{agent}.jsonl")


def read_history(agent: str = "claude") -> list:
    rows = []
    try:
        with open(hist_file(agent), encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    except FileNotFoundError:
        pass
    return rows


def record_sample(windows: dict, history: list, cfg: dict, now: float,
                  agent: str = "claude", ctx=None) -> list:
    """Append a sample if enough time passed or any window moved. Returns history incl. new row."""
    if not windows:
        return history
    row = {"t": round(now), "w": {k: [round(u, 2), round(r) if r else None] for k, (u, r) in windows.items()}}
    if ctx is not None:
        row["ctx"] = ctx
    last = history[-1] if history else None
    if last:
        moved = any((last.get("w", {}).get(k) or [None])[0] != v[0] for k, v in row["w"].items())
        if not moved and now - last.get("t", 0) < cfg["sample_every_s"]:
            return history
    path = hist_file(agent)
    try:
        os.makedirs(home_dir(), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
        history = history + [row]
        # occasional compaction
        cutoff = now - cfg["history_days"] * 86400
        if history and history[0].get("t", now) < cutoff - 86400:
            history = [r for r in history if r.get("t", 0) >= cutoff]
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in history:
                    f.write(json.dumps(r, separators=(",", ":")) + "\n")
            os.replace(tmp, path)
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
# other CLIs: OpenAI Codex and Google Gemini
# --------------------------------------------------------------------------
# Ouroburn reads the session logs these CLIs already write, so nothing is
# installed into them. (Recent Codex also has MCP status-line providers.)

def codex_home() -> str:
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


def gemini_home() -> str:
    return os.environ.get("OUROBURN_GEMINI_DIR") or os.path.join(os.path.expanduser("~"), ".gemini")


def roll(windows: dict, now: float) -> dict:
    """A window whose reset time has passed is back to 0 %."""
    return {k: ((0.0, None) if r and r <= now else (u, r)) for k, (u, r) in windows.items()}


def _tail_lines(path: str, max_bytes: int = 512 * 1024):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            chunk = f.read()
    except OSError:
        return []
    lines = chunk.decode("utf-8", "replace").splitlines()
    return lines[1:] if size > max_bytes and lines else lines   # first line may be cut


def _codex_files(now: float):
    """Recent rollout files, newest first. Codex has used sessions/YYYY/MM/DD/rollout-*.jsonl;
    newer versions reorganise storage, so search any depth and skip folders idle for 9+ days."""
    base = os.path.join(codex_home(), "sessions")
    if not os.path.isdir(base):
        return []
    cutoff = now - 9 * 86400
    found = []
    for root, dirs, files in os.walk(base):
        keep = []
        for d in dirs:
            try:
                if os.path.getmtime(os.path.join(root, d)) >= cutoff:
                    keep.append(d)
            except OSError:
                pass
        dirs[:] = keep
        for name in files:
            if name.endswith(".jsonl"):
                full = os.path.join(root, name)
                try:
                    mt = os.path.getmtime(full)
                except OSError:
                    continue
                if mt >= cutoff:
                    found.append((mt, full))
    return [f for _, f in sorted(found, reverse=True)]


def _codex_key(minutes):
    if not minutes:
        return None
    m = int(minutes)
    if abs(m - 300) <= 30:
        return "five_hour"
    if abs(m - 10080) <= 120:
        return "seven_day"
    if m % 1440 == 0:
        return f"{m // 1440}d"
    if m % 60 == 0:
        return f"{m // 60}h"
    return f"{m}m"


def codex_snapshot(now: float):
    """Last rate-limit reading Codex wrote: event_msg / token_count / rate_limits."""
    for path in _codex_files(now)[:6]:
        rl = model = None
        info, ev_ts = {}, None
        for line in reversed(_tail_lines(path)):
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            pl = obj.get("payload") if isinstance(obj.get("payload"), dict) else \
                obj.get("msg") if isinstance(obj.get("msg"), dict) else obj
            typ = pl.get("type") or obj.get("type")      # turn_context keeps its type outside payload
            if typ == "token_count" and rl is None and isinstance(pl.get("rate_limits"), dict):
                rl = pl["rate_limits"]
                info = pl.get("info") or {}
                ev_ts = parse_ts(obj.get("timestamp")) or os.path.getmtime(path)
            elif "turn_context" in (typ, obj.get("type")) and model is None and pl.get("model"):
                model = pl["model"]
            if rl is not None and model is not None:
                break
        if rl is None:
            continue
        windows, lengths = {}, {}
        for slot in ("primary", "secondary"):
            w = rl.get(slot)
            if not isinstance(w, dict) or w.get("used_percent") is None:
                continue
            key = _codex_key(w.get("window_minutes")) or slot
            reset = parse_ts(w.get("resets_at"))
            if reset is None and w.get("resets_in_seconds") is not None:
                reset = ev_ts + float(w["resets_in_seconds"])
            windows[key] = (float(w["used_percent"]), reset)
            if w.get("window_minutes"):
                lengths[key] = int(w["window_minutes"]) * 60
        if not windows:
            continue
        ctx = None
        last = info.get("last_token_usage") or {}
        if info.get("model_context_window") and last.get("input_tokens") is not None:
            ctx = min(100.0, last["input_tokens"] / info["model_context_window"] * 100)
        plan = rl.get("plan_type")
        return {"agent": "codex", "model": model, "plan": plan.title() if isinstance(plan, str) else None,
                "windows": windows, "lengths": lengths, "updated": ev_ts, "ctx": ctx, "note": None}
    return None


def pacific_day(now: float):
    """Gemini quotas reset at midnight Pacific time: (start, end) of today there."""
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.fromtimestamp(now, ZoneInfo("America/Los_Angeles"))
        start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return start.timestamp(), (start + timedelta(days=1)).timestamp()
    except Exception:   # no tz database: assume UTC-8
        off = -8 * 3600
        day0 = ((now + off) // 86400) * 86400 - off
        return day0, day0 + 86400


def _gemini_files(now: float, max_age: float):
    base = os.path.join(gemini_home(), "tmp")
    out = []
    try:
        projects = os.listdir(base)
    except OSError:
        return []
    def scan(folder, depth):
        try:
            names = os.listdir(folder)
        except OSError:
            return
        for n in names:
            full = os.path.join(folder, n)
            if n.endswith((".json", ".jsonl")):
                try:
                    if os.path.getmtime(full) >= now - max_age:
                        out.append(full)
                except OSError:
                    pass
            elif depth and os.path.isdir(full):
                scan(full, depth - 1)     # subagents: chats/<parent-session>/<id>.jsonl

    for proj in projects:
        scan(os.path.join(base, proj, "chats"), 1)
    return out


def _gemini_records(path: str):
    """Message records from a chat file: one JSON document, or JSON lines."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    try:
        docs = [json.loads(text)]
    except ValueError:
        docs = []
        for line in text.splitlines():
            try:
                docs.append(json.loads(line))
            except ValueError:
                pass
    # Gemini CLI writes JSONL patches: a message is re-written by id as it
    # updates (tokens arrive last), and {"$set": {"messages": [...]}} replaces
    # the lot. Keep the latest version of each id so nothing counts twice.
    by_id, loose = {}, []

    def take(m):
        if not isinstance(m, dict):
            return
        if m.get("id") is not None:
            by_id[str(m["id"])] = {**by_id.get(str(m["id"]), {}), **m}
        else:
            loose.append(m)

    for d in docs:
        if isinstance(d, dict) and isinstance((d.get("$set") or {}).get("messages"), list):
            for m in d["$set"]["messages"]:
                take(m)
        elif isinstance(d, dict) and isinstance(d.get("messages"), list):
            for m in d["messages"]:
                take(m)
        elif isinstance(d, list):
            for m in d:
                take(m)
        elif isinstance(d, dict) and "$rewindTo" not in d:
            take(d)
    return list(by_id.values()) + loose


def gemini_snapshot(now: float, cfg: dict):
    """Requests and tokens since midnight Pacific. A % only if you set your daily limit."""
    files = _gemini_files(now, 2 * 86400)
    if not files:
        return None
    day0, day1 = pacific_day(now)
    req, tok, model, last_ts = 0, 0.0, None, 0.0
    for path in files:
        mt = os.path.getmtime(path)
        for r in _gemini_records(path):
            t = r.get("tokens")
            if not isinstance(t, dict) or r.get("type") not in (None, "gemini"):
                continue
            ts = parse_ts(r.get("timestamp")) or mt
            if ts >= day0:
                req += 1
                total = t.get("total")
                if total is None:
                    total = sum(float(t.get(k) or 0) for k in ("input", "output", "thoughts", "tool"))
                tok += float(total or 0)
            if ts >= last_ts:
                last_ts, model = ts, r.get("model") or model
    if not last_ts:
        return None
    windows, lengths = {}, {}
    limit = float(cfg.get("gemini_daily_requests") or 0)
    if limit > 0:
        windows["daily"] = (min(100.0, req / limit * 100), day1)
        lengths["daily"] = 86400
    return {"agent": "gemini", "model": model, "plan": None, "windows": windows, "lengths": lengths,
            "updated": last_ts, "ctx": None, "note": f"{req} req · {fmt_tokens(tok)} tok today",
            "requests": req}


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def agent_snapshot(agent: str, cfg: dict, now: float):
    """Cached by the files' size and mtime, so the status line stays fast."""
    try:
        if agent == "codex":
            files, extra = _codex_files(now)[:6], None
        else:
            files, extra = _gemini_files(now, 2 * 86400), [pacific_day(now)[0], cfg.get("gemini_daily_requests")]
        if not files:
            return None
        sig = [[f, os.path.getmtime(f), os.path.getsize(f)] for f in sorted(files)] + [extra]
        cache = _read_json(p("agents-cache.json")) or {}
        ent = cache.get(agent) or {}
        if ent.get("sig") == sig:
            snap = ent.get("snap")
        else:
            snap = codex_snapshot(now) if agent == "codex" else gemini_snapshot(now, cfg)
            cache[agent] = {"sig": sig, "snap": snap}
            os.makedirs(home_dir(), exist_ok=True)
            tmp = p("agents-cache.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cache, f)
            os.replace(tmp, p("agents-cache.json"))
        if not snap:
            return None
        snap["windows"] = roll({k: tuple(v) for k, v in snap["windows"].items()}, now)
        return snap
    except Exception:
        return None


def enabled_agents(cfg: dict):
    a = cfg.get("agents", "auto")
    if a == "auto":
        out = []
        if os.path.isdir(os.path.join(codex_home(), "sessions")):
            out.append("codex")
        if os.path.isdir(os.path.join(gemini_home(), "tmp")):
            out.append("gemini")
        return out
    return [x for x in (a if isinstance(a, list) else []) if x in ("codex", "gemini")]


def worth_showing(snap: dict, now: float) -> bool:
    """Keep the status line quiet about CLIs you haven't touched lately."""
    if snap["agent"] == "gemini":
        return snap.get("requests", 0) > 0
    recent = now - (snap.get("updated") or 0) < 86400
    return recent or any(u > 0 for u, _ in snap["windows"].values())


def other_agents(cfg: dict, now: float, only_active: bool = True):
    """Snapshots of Codex / Gemini with their sample history (recording a new sample)."""
    out = []
    for a in enabled_agents(cfg):
        snap = agent_snapshot(a, cfg, now)
        if not snap or (only_active and not worth_showing(snap, now)):
            continue
        hist = read_history(a)
        snap["history"] = record_sample(snap["windows"], hist, cfg, now, a, snap.get("ctx"))
        out.append(snap)
    return out


def claude_snap(data: dict, mtime, history: list, now: float, plan_override: str = "auto") -> dict:
    m = data.get("model") or {}
    return {"agent": "claude", "model": m.get("display_name") or m.get("id"),
            "plan": detect_plan(data, plan_override) if data else None,
            "windows": roll(extract_windows(data), now), "lengths": {}, "history": history,
            "updated": mtime, "ctx": (data.get("context_window") or {}).get("used_percentage"), "note": None}


# --------------------------------------------------------------------------
# API keys: per-key usage for a Claude Console organization (Admin API)
# --------------------------------------------------------------------------
# Only the dashboard uses this. It needs Anthropic's Python SDK (`ouroburn sdk`)
# and an Admin API key; the status line never touches it.

def admin_key(cfg: dict):
    k = os.environ.get("OUROBURN_ADMIN_KEY", "").strip()
    if k:
        return k
    f = (cfg.get("admin_key_file") or "").strip()
    if f:
        try:
            with open(os.path.expanduser(f), encoding="utf-8") as fh:
                return fh.read().strip() or None
        except OSError:
            return None
    return None


def keys_enabled(cfg: dict) -> bool:
    v = cfg.get("keys_panel", "auto")
    if v in (False, "false", "off", 0):
        return False
    return bool(admin_key(cfg)) or v in (True, "true", "on")


def sdk_dir() -> str:
    return p("sdk")


def import_sdk():
    """The Anthropic SDK from this Python, or from Ouroburn's own venv (`ouroburn sdk`)."""
    import glob
    for sp in glob.glob(os.path.join(sdk_dir(), "lib", "python*", "site-packages")) + \
            glob.glob(os.path.join(sdk_dir(), "Lib", "site-packages")):
        if sp not in sys.path:
            sys.path.insert(0, sp)   # ahead of the system's (often older) typing_extensions & co.
    import anthropic
    return anthropic


def sdk_cmd():
    """Create ~/.ouroburn/sdk and install the SDK there (system Python often refuses pip)."""
    import subprocess
    import venv
    d = sdk_dir()
    print(f"creating {d} …")
    venv.EnvBuilder(with_pip=True, clear=False).create(d)
    py = os.path.join(d, "Scripts" if os.name == "nt" else "bin", "python")
    r = subprocess.run([py, "-m", "pip", "install", "--upgrade", "--quiet", "anthropic"])
    if r.returncode:
        print("pip failed; try:  pip install anthropic")
        return
    try:
        a = import_sdk()
        print(f"anthropic {a.__version__} ready for the dashboard's API-key panel")
    except ImportError:
        print("installed, but this Python can't load it (version mismatch?); try:  pip install anthropic")


def _dt(v) -> float:
    if hasattr(v, "timestamp"):
        return v.timestamp()
    return parse_ts(v) or 0.0


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def week_window(now: float, week_reset):
    """(start, reset) of the current week. Follows Claude's weekly reset when known,
    so every "week" in Ouroburn means the same thing; else Monday 00:00 UTC."""
    if week_reset and week_reset > now:
        return week_reset - 7 * 86400, week_reset
    if week_reset:                       # a reset in the past: roll forward in 7-day steps
        k = math.ceil((now - week_reset) / (7 * 86400)) or 1
        nxt = week_reset + k * 7 * 86400
        return nxt - 7 * 86400, nxt
    day0 = (now // 86400) * 86400
    monday = day0 - datetime.fromtimestamp(now, timezone.utc).weekday() * 86400
    return monday, monday + 7 * 86400


def fetch_keys(cfg: dict, now: float, week_reset=None) -> dict:
    """This week (since the weekly reset), today and this month per API key: USD and tokens."""
    anthropic = import_sdk()
    client = anthropic.Anthropic(api_key=admin_key(cfg), timeout=60,
                                 default_headers={"User-Agent": f"ouroburn/{VERSION}"})
    an = client.beta.organization.analytics
    week0, reset = week_window(now, week_reset)
    today0 = (now // 86400) * 86400                       # UTC midnight
    d = datetime.fromtimestamp(now, timezone.utc)
    month0 = datetime(d.year, d.month, 1, tzinfo=timezone.utc).timestamp()

    per, refreshed = {}, []

    def slot(kid):
        return per.setdefault(kid or "", {"week_c": 0.0, "today_c": 0.0, "month_c": 0.0,
                                         "week_tok": 0, "week_req": 0})

    def totals(start, cost_field, usage=False):
        # ranges without a bucket width round down to the hour, so skip one under an hour old
        if now - start < 3600:
            return
        rng = dict(starting_at=_iso(start), ending_at=_iso(now), group_by=["api_key_id"], limit=1000)
        page = an.cost.list(**rng)
        refreshed.append(page.data_refreshed_at)
        for row in page:
            slot(row.group.api_key_id)[cost_field] += float(row.cost.amount or 0)
        if usage:
            for row in an.usage.list(**rng):
                e = slot(row.group.api_key_id)
                e["week_tok"] += int(row.usage.total_tokens or 0)
                e["week_req"] += int(row.usage.requests or 0)

    totals(week0, "week_c", usage=True)
    totals(today0, "today_c")
    totals(month0, "month_c")

    names = {}
    for k in client.beta.organization.api_keys.list(limit=100):
        names[k.id] = (k.name, k.status)
    keys = []
    for kid, e in per.items():
        name, status = names.get(kid, (None, None))
        label = name or ("no key · Console/WIF" if not kid else kid[-8:])
        keys.append(dict(e, id=kid, name=label, status=status))
    keys.sort(key=lambda k: (k["week_c"], k["month_c"]), reverse=True)
    ref = [_dt(r) for r in refreshed if r]
    return {"fetched_at": now, "refreshed_at": min(ref) if ref else None, "week0": week0, "reset": reset,
            "keys": keys, "error": None}


def keys_error(e) -> str:
    try:
        a = import_sdk()
    except ImportError:
        return "Anthropic SDK missing: run `ouroburn sdk`"
    if isinstance(e, a.AuthenticationError):
        return "admin key rejected (401): check OUROBURN_ADMIN_KEY / admin_key_file"
    if isinstance(e, a.PermissionDeniedError):
        return "this key can't read usage (403): it must be an Admin API key (sk-ant-admin…)"
    if isinstance(e, a.NotFoundError):
        return "usage analytics not available to this organization (404)"
    if isinstance(e, a.RateLimitError):
        return "rate limited (429): will retry"
    if isinstance(e, a.APIStatusError):
        return f"API error {e.status_code}"
    if isinstance(e, a.APIConnectionError):
        return "can't reach api.anthropic.com"
    return f"{type(e).__name__}: {e}"


class KeysFeed:
    """Background refresher for the dashboard; results cached in keys-cache.json."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.state = _read_json(p("keys-cache.json")) or {}
        self.busy = False
        self.tried = 0.0

    def tick(self, now: float, week_reset=None):
        if self.busy or not keys_enabled(self.cfg):
            return
        fetched = self.state.get("fetched_at") or 0
        stale = now - fetched > float(self.cfg.get("keys_refresh_min", 15)) * 60
        new_week = self.state.get("week0") and week_window(now, week_reset)[0] != self.state.get("week0")
        if not (stale or new_week) or now - self.tried < 120:
            return
        import threading
        self.busy, self.tried = True, now
        threading.Thread(target=self._run, args=(now, week_reset), daemon=True).start()

    def _run(self, now: float, week_reset=None):
        try:
            if not admin_key(self.cfg):
                raise RuntimeError("no admin key: set OUROBURN_ADMIN_KEY or admin_key_file")
            st = fetch_keys(self.cfg, now, week_reset)
            self.state = st
            os.makedirs(home_dir(), exist_ok=True)
            tmp = p("keys-cache.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(st, f)
            os.replace(tmp, p("keys-cache.json"))
        except ImportError:
            self.state = dict(self.state, error="Anthropic SDK missing: run `ouroburn sdk`")
        except Exception as e:  # keep the last good numbers, show what went wrong
            self.state = dict(self.state, error=keys_error(e) if not isinstance(e, RuntimeError) else str(e))
        finally:
            self.busy = False


def money(cents: float) -> str:
    d = cents / 100
    if d >= 1000:
        return f"${d / 1000:.1f}k"
    return f"${d:.2f}" if d < 100 else f"${d:.0f}"


def key_budget(k: dict, budgets: dict):
    """Weekly USD budget for a key, by name or id (names compared case-insensitively)."""
    if not budgets:
        return None
    if k.get("id") in budgets:
        return float(budgets[k["id"]])
    low = {str(n).lower(): v for n, v in budgets.items()}
    v = low.get(str(k.get("name", "")).lower())
    return float(v) if v is not None else None


def budget_cell(k: dict, budget: float, state: dict, paint: Paint, now: float, bw: int) -> str:
    """The quota treatment for a key: bar against the week's clock, then a verdict."""
    used = k["week_c"] / 100 / budget * 100 if budget > 0 else 0.0
    w = Win("seven_day", used, state.get("reset"), [], now, 7 * 86400)
    txt = paint.c(f"{used:>3.0f}% of ${budget:g}", w.color, bold=w.used >= LIMIT)
    if w.used >= LIMIT:
        txt += " " + paint.c("■ over", RED, bold=True)
    elif w.dries_before_reset and w.dry_in is not None and (w.projected or 0) >= 100:
        txt += " " + paint.c(f"▲ over {fmt_when(now + w.dry_in)}", RED, bold=True)
    elif w.projected is not None:
        txt += " " + paint.c(f"→{w.projected:.0f}%", w.color)
    return bar(w, bw, paint) + " " + txt


def render_keys_panel(state: dict, paint: Paint, cols: int, now: float, max_rows: int,
                      busy: bool = False, budgets: dict | None = None):
    head = paint.c("API KEYS", VIOLET, bold=True)
    keys = state.get("keys") or []
    bits = []
    if state.get("reset"):
        left = state["reset"] - now
        bits.append(f"this week · resets {fmt_when(state['reset'])}" + (f" (in {fmt_dur(left)})" if left > 0 else ""))
    if state.get("refreshed_at"):
        bits.append(f"data as of {datetime.fromtimestamp(state['refreshed_at']).strftime('%a %H:%M')}")
    if busy:
        bits.append("refreshing…")
    out = [head + paint.c("  " + (" · ".join(bits) or "per-key usage of your Console organization"), DIM)]
    if state.get("error"):
        out.append("  " + paint.c("! " + state["error"], AMBER))
    if not keys:
        if not state.get("error"):
            out.append("  " + paint.c("fetching… (usage data lags 4–24 h behind real time)" if busy
                                      else "no usage this week yet", DIM))
        return out
    budgets = budgets or {}
    total = sum(k["week_c"] for k in keys)
    name_w = max(8, min(20, max(len(k["name"]) for k in keys)))
    sw = 10                                                 # share bar
    has_budget = any(key_budget(k, budgets) for k in keys)
    bw = 10                                                 # budget bar
    out.append("  " + paint.c(f"{'key':<{name_w}}  {'share of week':<{sw + 5}}  {'week':>8}  "
                              + (f"{'budget':<{bw + 30}}" if has_budget else "")
                              + f"{'today':>8} {'month':>8} {'tokens':>7}", DIM))
    for k in keys[:max_rows]:
        share = k["week_c"] / total if total else 0.0
        n = round(share * sw)
        sbar = paint.c("━" * n, grad(share)) + paint.c("─" * (sw - n), FAINT)
        col = SOFT if k.get("status") in (None, "active") else DIM
        b = key_budget(k, budgets)
        bcell = ""
        if has_budget:
            bcell = pad(budget_cell(k, b, state, paint, now, bw) if b else paint.c("no budget", FAINT), bw + 30)
        out.append("  " + paint.c(f"{k['name'][:name_w]:<{name_w}}", col) + "  " + sbar
                   + paint.c(f" {share * 100:>3.0f}%", SOFT) + "  "
                   + paint.c(f"{money(k['week_c']):>8}", WHITE, bold=True) + "  " + bcell
                   + paint.c(f"{money(k['today_c']):>8} {money(k['month_c']):>8}", SOFT)
                   + paint.c(f" {fmt_tokens(k['week_tok']):>7}", DIM))
    if len(keys) > max_rows:
        rest = keys[max_rows:]
        out.append("  " + paint.c(f"+ {len(rest)} more keys · {money(sum(k['week_c'] for k in rest))} this week", DIM))
    out.append("  " + paint.c(f"{'total':<{name_w}}  {'':<{sw + 5}}  ", DIM)
               + paint.c(f"{money(total):>8}", WHITE, bold=True) + "  "
               + (" " * (bw + 30) if has_budget else "")
               + paint.c(f"{money(sum(k['today_c'] for k in keys)):>8} {money(sum(k['month_c'] for k in keys)):>8}", SOFT))
    return out


# --------------------------------------------------------------------------
# analysis
# --------------------------------------------------------------------------

class Win:
    """Analysis of one rate-limit window."""

    def __init__(self, key: str, used: float, resets_at: float | None, history: list, now: float,
                 length: int | None = None):
        self.key = key
        self.label = WINDOW_LABEL.get(key, key.replace("_", " "))
        self.used = used
        self.resets_at = resets_at
        self.length = length or window_len(key, resets_at, now)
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


def agent_wins(snap: dict, now: float):
    lengths = snap.get("lengths") or {}
    return [Win(k, *snap["windows"][k], snap.get("history") or [], now, lengths.get(k))
            for k in order_keys(snap["windows"])]


def burn_txt(w: Win, paint: Paint) -> str:
    # up to a day reads best per hour; the week per day
    return paint.c(f"{w.burn:.1f}%/h" if w.length <= 86400 else f"{w.burn * 24:.1f}%/d", SOFT)


def compact_cells(w: Win, label: str, cfg: dict, paint: Paint, width: int):
    seg = [paint.c(label, SOFT) + " " + bar(w, max(6, width // 2), paint) + " "
           + paint.c(fmt_pct(w.used), w.color, bold=True)]
    extras = cfg.get("compact_extras") or []
    if "pace" in extras and pace_txt(w, paint):
        seg.append(pace_txt(w, paint))
    if "burn" in extras and w.burn is not None:
        seg.append(burn_txt(w, paint))
    if "projection" in extras:
        seg.append(verdict(w, paint))
    elif w.used >= LIMIT:
        seg.append(paint.c("■ limit", RED, bold=True))   # reset time is in the next cell
    elif w.dries_before_reset and (w.projected or 0) >= 100:
        seg.append(verdict(w, paint))   # always warn when running out
    cells = [" ".join(seg)]
    if w.left is not None:
        cells.append(paint.c("↺ " + fmt_dur(w.left), DIM))  # reset countdown, own cell
    return cells


def row_line(w: Win, label: str, label_w: int, history: list, cfg: dict, paint: Paint,
             width: int, now: float, sep: str) -> str:
    seg = [paint.c(label.rjust(label_w), SOFT, bold=True) + " " + bar(w, width, paint) + " "
           + paint.c(fmt_pct(w.used).rjust(4), w.color, bold=True)]
    if w.left is not None:
        seg.append(paint.c("↺ " + fmt_dur(w.left), DIM))
    if cfg.get("show_spark", True):
        if w.length <= 5 * 3600:
            sp = bucket(deltas(history, w.key), now - 7200, 600, 12)   # last 2 h, 10-min buckets
            if any(sp):
                seg.append(spark(sp, paint))
            if w.burn is not None:
                seg.append(burn_txt(w, paint))
        elif w.length >= 6 * 86400:
            start = (now // 86400 - 6) * 86400                          # last 7 days, per day
            sp = bucket(deltas(history, w.key), start, 86400, 7)
            if any(sp):
                seg.append(spark(sp, paint))
    pt = pace_txt(w, paint)
    if pt:
        seg.append(pt)
    seg.append(verdict(w, paint))
    return sep.join(seg)


def worst_state(wins) -> str:
    return max((w.state for w in wins), key=lambda s: STATE_RANK[s], default="idle")


def render_statusline(data: dict, history: list, cfg: dict, paint: Paint, now: float, others=()) -> str:
    windows = extract_windows(data)
    wins = [Win(k, *windows[k], history, now) for k in order_keys(windows)]
    if not cfg.get("show_model_windows", True):
        wins = [w for w in wins if w.key in ("five_hour", "seven_day")]
    other = [(s, agent_wins(s, now)) for s in others]

    worst = worst_state(wins + [w for _, ws in other for w in ws])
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
            parts += compact_cells(w, w.label, cfg, paint, width)
        if ctx_txt():
            parts.append(ctx_txt())
        for snap, ws in other:
            for w in ws[:2]:
                parts += compact_cells(w, f"{snap['agent']} {w.label}", cfg, paint, width)
            if not ws and snap.get("note"):
                parts.append(paint.c(snap["agent"], SOFT) + " " + paint.c(snap["note"], DIM))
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
        if not other:
            return "\n".join(lines)

    labels = [w.label for w in wins] + [f"{s['agent']}·{w.label}" for s, ws in other for w in ws] \
        + [s["agent"] for s, ws in other if not ws]
    label_w = max(len(x) for x in labels)
    for w in wins:
        lines.append(row_line(w, w.label, label_w, history, cfg, paint, width, now, sep))
    for snap, ws in other:
        for w in ws:
            lines.append(row_line(w, f"{snap['agent']}·{w.label}", label_w, snap.get("history") or [],
                                  cfg, paint, width, now, sep))
        if snap.get("note"):
            note = paint.c(snap["note"], DIM)
            if ws:
                lines[-1] += sep + note
            else:
                lines.append(paint.c(snap["agent"].rjust(label_w), SOFT, bold=True) + " " + note)
    return "\n".join(lines)


def render_status(snaps, cfg: dict, paint: Paint, now: float) -> str:
    """`ouroburn status`: one compact line covering every agent."""
    width = int(cfg.get("bar_width", 18))
    set_bar_style(cfg.get("bar_style", "elapsed"))
    parts, all_wins = [], []
    for snap in snaps:
        ws = agent_wins(snap, now)
        all_wins += ws
        for w in ws[:2]:
            parts += compact_cells(w, f"{snap['agent']} {w.label}", cfg, paint, width)
        if not ws and snap.get("note"):
            parts.append(paint.c(snap["agent"], SOFT) + " " + paint.c(snap["note"], DIM))
    if not parts:
        return paint.c("ouroburn · no usage data yet", DIM)
    return orb(worst_state(all_wins), paint, now) + " " + paint.c(" │ ", FAINT).join(parts)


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


def main_pair(ws):
    """(short, long) windows for the dashboard: five_hour / seven_day when present,
    otherwise the shortest / longest. Per-model windows never take the main spot."""
    if not ws:
        return None, None
    by = {w.key: w for w in ws}
    general = [w for w in ws if not w.key.startswith("seven_day_")] or ws
    long_w = by.get("seven_day") or max(general, key=lambda w: w.length)
    short = by.get("five_hour") or min(general, key=lambda w: w.length)
    return (short if short is not long_w else None), long_w


def ouroboros(ws, paint: Paint, now: float):
    """Two ouroboros snakes: outer = longest window (the week), inner = shortest (5 hours)."""
    W, H = 31, 15
    canvas = [[" "] * W for _ in range(H)]
    colors = [[None] * W for _ in range(H)]
    cx, cy = W // 2, H // 2
    inner, outer = main_pair(ws)
    if outer:
        snake(canvas, colors, cx, cy, 14, 7, outer.used / 100, outer.elapsed_frac,
              "●", grad, outer.color, now)
    if inner:
        snake(canvas, colors, cx, cy, 8, 4, inner.used / 100, inner.elapsed_frac,
              "▪", lambda f: lerp(CYAN, PINK, f), inner.color, now)
    if outer:
        pulse = 0.6 + 0.4 * (0.5 + 0.5 * math.sin(now * 2.2))
        core_col = lerp(FAINT, outer.color, pulse)
        name = "WEEK" if outer.length >= 6 * 86400 else outer.label.upper()[:4].center(4)
        put(canvas, colors, cx - 2, cy - 1, f"{outer.used:>3.0f}%", core_col)
        put(canvas, colors, cx - 2, cy, name, DIM)
        put(canvas, colors, cx - 4, cy + 1, outer.state.upper().center(8), outer.color)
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
        unit = f"{w.burn:.1f}%/h" if w.length <= 86400 else f"{w.burn:.2f}%/h · {w.burn * 24:.0f}%/day"
        kv("burn now", paint.c(unit, SOFT))
    if w.left and w.used < LIMIT:
        budget = (100 - w.used) / (w.left / 3600)
        kv("budget", paint.c(f"{budget:.2f}%/h to land at 100%", SOFT))
    kv("verdict", verdict(w, paint))
    return lines


WAITING = {'claude': ['Waiting for Claude Code…', 'Samples arrive each time the status line refreshes', 'on a subscription (Pro / Max / Team) session.'], 'codex': ['Waiting for Codex…', 'Ouroburn reads the rate limits Codex writes to', '~/.codex/sessions after each reply.'], 'gemini': ['Waiting for Gemini CLI…', "Ouroburn counts today's requests from ~/.gemini/tmp.", 'Set gemini_daily_requests in config.json for a % bar.']}


def render_dashboard(main: dict, others, paint: Paint, now: float, keys=None) -> str:
    """`keys`: (state, max_rows, busy, budgets) for the API-key panel, or None to leave it out."""
    cols, rows = shutil.get_terminal_size((100, 40))
    history = main.get("history") or []
    ws = agent_wins(main, now) if main.get("windows") else []
    wins = {w.key: w for w in ws}
    other = [(s, agent_wins(s, now)) for s in others]
    worst = worst_state(ws + [w for _, x in other for w in x])
    data_age = (now - main["updated"]) if main.get("updated") else None

    out = []
    head = (orb(worst, paint, now) + " " + paint.c("O U R O B U R N", VIOLET, bold=True)
            + paint.c("   the quota that eats its own tail", DIM))
    bits = [main["agent"], main.get("model") or "—"] + ([main["plan"]] if main.get("plan") else [])
    right = paint.c(" · ".join(bits + [datetime.now().strftime("%a %H:%M:%S")]), SOFT)
    out.append(pad(head, cols - vis_len(right) - 1) + right)
    out.append(paint.c("─" * (cols - 1), FAINT))

    # snakes + stats side by side
    rx = ouroboros(ws, paint, now)
    side = []
    bw = max(14, min(30, cols - 31 - 30))
    short_w, long_w = main_pair(ws)
    main_keys = [w.key for w in (short_w, long_w) if w]
    for k in main_keys:
        side += stats_block(wins[k], paint, bw) + [""]
    for k, w in wins.items():
        if k not in main_keys:
            side.append(paint.c(f"{w.label:<10}", DIM) + bar(w, bw, paint) + " "
                        + paint.c(fmt_pct(w.used), w.color, bold=True) + "  " + verdict(w, paint))
    if main.get("note"):
        side.append(paint.c(f"{'usage':<10}", DIM) + paint.c(main["note"], SOFT))
    if not ws:
        side = [paint.c(WAITING[main["agent"]][0], SOFT)] + [paint.c(x, DIM) for x in WAITING[main["agent"]][1:]] \
            + ([""] + [paint.c(main["note"], SOFT)] if main.get("note") else [])
    if other:
        side += ["", paint.c("OTHER AGENTS", VIOLET, bold=True)]
        for snap, x in other:
            for w in x[:2]:
                left = paint.c(f"  ↺ {fmt_dur(w.left)}", DIM) if w.left is not None else ""
                side.append(paint.c(f"{snap['agent'] + ' ' + w.label:<10}", DIM) + bar(w, max(10, bw // 2), paint)
                            + " " + paint.c(fmt_pct(w.used), w.color, bold=True) + left)
            if snap.get("note") and not x:
                side.append(paint.c(f"{snap['agent']:<10}", DIM) + paint.c(snap["note"], SOFT))
    for i in range(max(len(rx), len(side))):
        left = rx[i] if i < len(rx) else " " * 31
        out.append(" " + left + "   " + (side[i] if i < len(side) else ""))

    # burn chart: the shortest window, 10-min buckets over 5 h
    short = short_w or long_w
    out.append(paint.c("─" * (cols - 1), FAINT))
    n = max(10, min(30, (cols - 12) // 2))
    step = 18000 / 30
    start = now - n * step
    b = bucket(deltas(history, short.key), start, step, n) if short else [0.0] * n
    top = max(b) if any(b) else 0
    label = short.label if short else "5h"
    out.append(paint.c("BURN", VIOLET, bold=True) + paint.c(f"  {label} usage per 10 min · last {fmt_dur(n * step)}"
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

    # API keys (Console organization), when configured
    if keys is not None:
        out.append(paint.c("─" * (cols - 1), FAINT))
        state, max_rows, busy, budgets = keys
        out += render_keys_panel(state, paint, cols, now, max_rows, busy, budgets)

    # heatmap: the longest window, by day x hour
    if rows - len(out) >= 11:
        out.append(paint.c("─" * (cols - 1), FAINT))
        what = "weekly-limit" if (long_w and long_w.length >= 6 * 86400) else (long_w.label if long_w else "usage")
        out.append(paint.c("HEATMAP", VIOLET, bold=True) + paint.c(f"  {what} consumption by hour · last 7 days", DIM))
        dl = [(t, d) for t, d in deltas(history, long_w.key) if t >= now - 7 * 86400] if long_w else []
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
    foot = (paint.c(f" {len(history)} samples · {age} · ", DIM) + paint.c("◇", WHITE) + paint.c(" pace   ", DIM)
            + paint.c("◉", WHITE) + paint.c(" head = used  ·  q quits", DIM))
    out.append(foot)
    return "\n".join(o for o in out[: rows - 1])


def load_last():
    try:
        st = os.stat(p("last.json"))
        with open(p("last.json"), encoding="utf-8") as f:
            return json.load(f), st.st_mtime
    except Exception:
        return {}, None


def live_snaps(cfg: dict, now: float, cache: dict) -> dict:
    """Every agent's current snapshot, keyed by name (Claude from the status line's last payload)."""
    data, mtime = load_last()
    try:
        hm = os.stat(hist_file()).st_mtime
    except OSError:
        hm = None
    if hm != cache.get("hm"):
        cache["hist"], cache["hm"] = read_history(), hm
    snaps = {"claude": claude_snap(data, mtime, cache.get("hist") or [], now, cfg.get("plan", "auto"))}
    for s in other_agents(cfg, now, only_active=False):
        snaps[s["agent"]] = s
    return snaps


def pick(snaps: dict, focus: str):
    main = snaps.get(focus) or {"agent": focus, "windows": {}, "history": []}
    rest = [s for a, s in snaps.items() if a != focus and (s.get("windows") or s.get("note"))]
    return main, rest


def watch(interval: float = 1.0, cfg: dict | None = None, focus: str = "claude", provider=None,
          keys_state: dict | None = None):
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

    feed = None if keys_state is not None else (KeysFeed(cfg) if keys_enabled(cfg) else None)
    out.write("\x1b[?1049h\x1b[?25l")
    try:
        cache = {}
        while True:
            now = time.time()
            snaps = provider(now) if provider else live_snaps(cfg, now, cache)
            rows_k = int(cfg.get("keys_rows", 8))
            budgets = cfg.get("key_budgets") or {}
            if feed:
                wk = (snaps.get("claude") or {}).get("windows", {}).get("seven_day")
                feed.tick(now, wk[1] if wk else None)
                keys = (feed.state, rows_k, feed.busy, budgets)
            else:
                keys = (keys_state, rows_k, False, budgets) if keys_state is not None else None
            frame = render_dashboard(*pick(snaps, focus), paint, now, keys)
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


def python_cmd() -> str:
    """How the status line should start Python on this machine."""
    if os.name == "nt":
        return "py -3" if shutil.which("py") else f'"{sys.executable}"'
    return "python3" if shutil.which("python3") else f'"{sys.executable}"'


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

    settings["statusLine"] = {"type": "command", "command": f'{python_cmd()} "{target}"', "padding": 0}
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
    found = enabled_agents(load_config())
    if found:
        print("also tracking: " + ", ".join(found) + " (read from their session logs, nothing installed there)")
    run = f'{python_cmd()} "{target}"'
    print(f"live dashboard:     {run} watch      (or: npx ouroburn watch)")
    print(f"one line for tmux:  {run} status")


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

def demo_payload(now: float, scenario: str, seed: int = 7):
    import random
    rnd = random.Random(seed)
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


def demo_others(now: float, cfg: dict):
    """Synthetic Codex and Gemini snapshots for the demo."""
    cdata, chist = demo_payload(now - 1500, "normal", seed=3)
    for r in chist:
        r["w"] = {"five_hour": [round(r["w"]["five_hour"][0] * 0.55, 2), r["w"]["five_hour"][1]],
                  "seven_day": [round(r["w"]["seven_day"][0] * 0.7, 2), r["w"]["seven_day"][1]]}
    last = chist[-1]["w"]
    codex = {"agent": "codex", "model": "gpt-5.5-codex", "plan": "Plus",
             "windows": {k: (v[0], v[1]) for k, v in last.items()},
             "lengths": {"five_hour": 18000, "seven_day": 604800}, "history": chist,
             "updated": now - 1500, "ctx": 22, "note": None}
    day0, day1 = pacific_day(now)
    req = 212
    limit = float(cfg.get("gemini_daily_requests") or 0)
    gemini = {"agent": "gemini", "model": "gemini-3-pro", "plan": None, "history": [],
              "windows": {"daily": (min(100.0, req / limit * 100), day1)} if limit else {},
              "lengths": {"daily": 86400}, "updated": now - 600, "ctx": None,
              "note": f"{req} req · {fmt_tokens(3.4e6)} tok today", "requests": req}
    return [codex, gemini]


DEMO_BUDGETS = {"alice-research": 150, "bob-backend": 60, "sara-prototype": 40}


def demo_keys(now: float, week_reset=None) -> dict:
    """Synthetic per-key usage for the demo (week / today / month in cents)."""
    week0, reset = week_window(now, week_reset)
    rows = [("alice-research", 9820, 1210, 41250, 9.1e6), ("bob-backend", 6100, 950, 18800, 5.2e6),
            ("ci-pipeline", 2300, 410, 9420, 3.3e6), ("sara-prototype", 1730, 0, 5130, 1.4e6),
            ("no key · Console/WIF", 120, 0, 980, 0.1e6), ("old-intern", 0, 0, 310, 0)]
    keys = [{"id": f"apikey_{i}", "name": n, "status": "inactive" if n == "old-intern" else "active",
             "week_c": w, "today_c": t, "month_c": m, "week_tok": int(tok), "week_req": 0}
            for i, (n, w, t, m, tok) in enumerate(rows)]
    return {"fetched_at": now - 300, "refreshed_at": now - 3 * 3600, "week0": week0, "reset": reset,
            "keys": keys, "error": None}


def demo(args):
    """Synthetic data; ignores your config and account so output is the same for everyone.
    Flags: --hot --weekly-only --agents --keys --compact --status --watch --dashboard
           --focus codex|gemini   --set key=value (repeatable)."""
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
    others = demo_others(now, cfg) if "--agents" in args or "--focus" in args or "--status" in args else []
    focus = args[args.index("--focus") + 1] if "--focus" in args and args.index("--focus") + 1 < len(args) else "claude"
    snaps = {"claude": dict(claude_snap(data, now - 5, hist, now, "Max"))}
    snaps.update({s["agent"]: s for s in others})
    kstate = None
    if "--keys" in args:
        wk = snaps["claude"]["windows"].get("seven_day")
        kstate = demo_keys(now, wk[1] if wk else None)
        cfg.setdefault("key_budgets", {})
        if not cfg["key_budgets"]:
            cfg["key_budgets"] = dict(DEMO_BUDGETS)
    if "--watch" in args:
        watch(cfg=cfg, focus=focus, provider=lambda t: snaps, keys_state=kstate)
        return
    if "--dashboard" in args:  # one static frame
        print(render_dashboard(*pick(snaps, focus), paint, now,
                               (kstate, int(cfg.get("keys_rows", 8)), False, cfg.get("key_budgets") or {})
                               if kstate else None))
        return
    if "--status" in args:
        print(render_status(list(snaps.values()), cfg, paint, now))
        return
    print(render_statusline(data, hist, cfg, paint, now, others))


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
    cfg = load_config()
    now = time.time()
    print(f"codex  home={codex_home()}  sessions={'yes' if os.path.isdir(os.path.join(codex_home(), 'sessions')) else 'no'}")
    print(f"gemini home={gemini_home()}  chats={'yes' if os.path.isdir(os.path.join(gemini_home(), 'tmp')) else 'no'}")
    print(f"agents setting: {cfg.get('agents')!r} → tracking {enabled_agents(cfg) or 'none'}")
    try:
        sdk = f"anthropic {import_sdk().__version__}"
    except ImportError:
        sdk = "not installed (`ouroburn sdk`)"
    print(f"api-key panel: {'on' if keys_enabled(cfg) else 'off'} · admin key {'set' if admin_key(cfg) else 'not set'} · SDK {sdk}")
    for a in enabled_agents(cfg):
        snap = agent_snapshot(a, cfg, now)
        print(f"  {a}: " + (json.dumps({k: list(v) for k, v in snap['windows'].items()}) + (f"  {snap['note']}" if snap.get('note') else "")
                             if snap else "no readable session data yet"))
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
        ctx = (data.get("context_window") or {}).get("used_percentage")
        history = record_sample(extract_windows(data), history, cfg, now, "claude", ctx)
        others = other_agents(cfg, now)
        sys.stdout.write(render_statusline(data, history, cfg, Paint(cfg.get("color", "auto")), now, others))
    except Exception:
        # a status line must never crash the host
        model = (data.get("model") or {}).get("display_name", "")
        sys.stdout.write(f"◉ OUROBURN {model}")


def status_cmd(args):
    cfg = load_config()
    if "--plain" in args:
        cfg["color"] = "none"
    if "--tmux" in args:
        cfg["color"] = "tmux"
    only = args[args.index("--agent") + 1] if "--agent" in args and args.index("--agent") + 1 < len(args) else None
    now = time.time()
    snaps = live_snaps(cfg, now, {})
    if not snaps["claude"].get("windows"):
        snaps.pop("claude")
    chosen = [s for a, s in snaps.items() if only in (None, a) and (s.get("windows") or s.get("note"))]
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(render_status(chosen, cfg, Paint(cfg.get("color", "auto")), now))


def main(argv):
    if len(argv) > 1:
        cmd, rest = argv[1], argv[2:]
        if cmd == "watch":
            focus = rest[rest.index("--agent") + 1] if "--agent" in rest and rest.index("--agent") + 1 < len(rest) else "claude"
            return watch(focus=focus)
        if cmd == "status":
            return status_cmd(rest)
        if cmd in ("install", "update"):
            return install()
        if cmd == "uninstall":
            return uninstall()
        if cmd == "demo":
            return demo(rest)
        if cmd == "config":
            return show_config()
        if cmd == "sdk":
            return sdk_cmd()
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
