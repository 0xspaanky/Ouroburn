<div align="center">

# ◉ OUROBURN

**The quota that eats its own tail.**

A live, weekly‑aware usage meter for Claude Code. It shows how much quota you have used, whether you are spending faster than the week allows, and when you would run dry.

![python](https://img.shields.io/badge/python-3.8%2B-a78bfa?style=flat-square)
![dependencies](https://img.shields.io/badge/dependencies-none-22d3ee?style=flat-square)
![platforms](https://img.shields.io/badge/macOS%20·%20Linux%20·%20WSL%20·%20Windows-f472b6?style=flat-square)
![license](https://img.shields.io/badge/license-MIT-4ade80?style=flat-square)

<img src="assets/compact.svg" alt="Ouroburn compact status line">

</div>

---

## Why

Claude subscriptions are metered by a **weekly** quota, sometimes alongside a 5‑hour one. A meter that only shows the 5‑hour window tells you nothing about the limit that actually locks you out mid‑week.

Ouroburn reads every window Claude Code reports: `five_hour`, `seven_day`, `seven_day_opus`, `seven_day_sonnet` and any new one that appears. It records each reading locally, so beyond *how much* you have used, it also shows:

- **pace:** whether you are spending faster or slower than the time that has passed,
- **burn rate:** how fast you are consuming right now,
- **projection:** where you will land when the window resets,
- **dry time:** the moment you would hit 100 % at the current speed, if that comes before the reset.

No network calls, no tokens, no credentials. It only reads what Claude Code already hands to its status line.

---

## Quick start

```bash
git clone https://github.com/0xspaanky/ouroburn.git
cd ouroburn
python3 ouroburn.py install
```

That's it. The next Claude Code prompt shows the meter.

`install` copies the script to `~/.ouroburn/`, points `statusLine` in `~/.claude/settings.json` at it, backs up your settings to `~/.ouroburn/settings.backup.<time>.json` and remembers any status line you had before. `python3 ~/.ouroburn/ouroburn.py uninstall` puts the old one back.

On native Windows, use `py -3` instead of `python3`. The installer writes the right command for you.

**Try it before installing.** Demo mode uses synthetic data and touches nothing:

```bash
python3 ouroburn.py demo                 # full layout
python3 ouroburn.py demo --compact       # one line
python3 ouroburn.py demo --hot           # a week that went badly
python3 ouroburn.py demo --watch         # live dashboard, q to quit
```

---

## Reading the bar

Each bar measures **quota used against time passed** in the window:

<img src="assets/bars.svg" alt="bar styles: elapsed, marker, plain">

With the default style, `elapsed`:

| Colour | Meaning |
|---|---|
| **cyan → violet → pink** | quota you've used, within what the elapsed time allows |
| **dim violet** | time that has passed without you using quota: room you still have |
| **red** | quota used *beyond* where time is: you're overspending |
| **faint** | time still ahead |

All violet and no red means you're under pace. Red at the tip means slow down.

The other two styles are for people who prefer something else:
- **`marker`** draws a white `┃` where even pacing would be now.
- **`plain`** is just the fill.

---

## Layouts

### `rows` (default): everything, one row per window

<img src="assets/rows.svg" alt="rows layout">

| Element | Meaning |
|---|---|
| `●` dot | Worst state across windows: **cyan** cool · **green** steady · **amber** hot · **red** critical. It pulses between refreshes. |
| `Opus 5.5 Max` | Model and plan (Pro / Max 5x / Max 20x / Team, read from `~/.claude.json`; your e‑mail is never shown) |
| `ctx ▰▰▰▱▱` | How full the current conversation's context window is |
| `$4.18` | Session cost reported by Claude Code |
| `↺ 2d 14h` | Time until that window resets |
| `▃▅▃█▁▄` | **5h:** usage per 10 min over the last 2 h. **7d:** usage per day over the last 7 days. |
| `4.3%/h` | Live burn rate (last 30 min) |
| `+21% ahead` / `-9% under` / `on pace` | Used % minus elapsed % of the window |
| `→71% ✓` / `→112% ▲` | Projected usage at reset (live burn blended with the window average) |
| `▲ dry Tue 03:18` | At this pace you hit 100 % **before** the reset, at this time |
| `■ limit · back 15:30` | You're capped; this is when the window reopens |

### `compact`: one line, only what matters

<img src="assets/compact.svg" alt="compact layout">

Bar, percentage, and the reset countdown in its own `│ ↺ … │` cell. Pace, burn and projection are hidden. Warnings still appear when you are about to run dry or are capped.

Many accounts currently report only the weekly window. In that case the line is even shorter:

<img src="assets/compact-weekly.svg" alt="compact layout, weekly only">

Want some of the detail back on the single line? Use `compact_extras`:

<img src="assets/compact-extras.svg" alt="compact layout with extras">

### When it gets tight

<img src="assets/limit.svg" alt="at the limit">

---

## Live dashboard

```bash
python3 ~/.ouroburn/ouroburn.py watch
```

Run it in a second terminal or a split pane:

<img src="assets/dashboard.svg" alt="ouroburn watch dashboard">

- **The snakes.** Each window is an *ouroboros* that grows clockwise from its tail at 12 o'clock as you spend quota. The head `◉` is where you are, `◇` is where even pacing would put you, and at 100 % the head bites the tail. The outer snake is the week, the inner one the 5 hours. Its scales ripple while you watch.
- **Side panel.** Reset time, elapsed %, live burn, the *budget* (how many %/h you can still afford to land exactly on 100 %), and the verdict.
- **BURN.** 5‑hour usage in 10‑minute buckets.
- **HEATMAP.** When during the week you actually spend your quota, by day × hour.

---

## Make it yours

Settings live in `~/.ouroburn/config.json`, created on install. Changes apply on the next refresh; no restart needed. `python3 ~/.ouroburn/ouroburn.py config` prints the current values.

| Key | Default | Options |
|---|---|---|
| `layout` | `"rows"` | `"rows"`, `"compact"` |
| `bar_style` | `"elapsed"` | `"elapsed"`, `"marker"`, `"plain"` |
| `bar_width` | `18` | any number (compact uses half, min 6) |
| `compact_extras` | `[]` | any of `"pace"`, `"burn"`, `"projection"` |
| `show_context` | `true` | context‑window gauge |
| `show_cost` | `true` | session cost (`rows`) |
| `show_spark` | `true` | sparklines and burn rate (`rows`) |
| `show_model_windows` | `true` | `7d·opus` / `7d·sonnet` rows when reported |
| `plan` | `"auto"` | or any label to display, e.g. `"Max"` |
| `color` | `"auto"` | `"truecolor"`, `"256"`, `"none"` (also honours `NO_COLOR`) |
| `sample_every_s` | `60` | min seconds between history rows when nothing changes |
| `history_days` | `15` | how much history to keep |

### Recipes

**Minimal:** a bar and a number.
```json
{ "layout": "compact", "bar_style": "plain", "show_context": false }
```

**Compact but informed:** one line with pace and projection.
```json
{ "layout": "compact", "compact_extras": ["pace", "projection"] }
```

**Classic marker:** the full view with a pace tick instead of colours.
```json
{ "layout": "rows", "bar_style": "marker" }
```

**Older terminal or tmux without true colour:**
```json
{ "color": "256" }
```

**Monochrome / screen readers / logs:**
```json
{ "color": "none" }
```

Preview any combination without touching your config:
```bash
python3 ouroburn.py demo --compact --set bar_style=marker --set 'compact_extras=["pace"]'
```

---

## How it works

1. Claude Code runs the status‑line command and pipes it a JSON payload. Ouroburn reads `rate_limits.<window>.used_percentage` and `resets_at`, accepting epoch seconds, epoch milliseconds or ISO dates.
2. Each reading is appended to `~/.ouroburn/history.jsonl`: at most one row a minute unless a value moves, trimmed to `history_days`. Window resets are detected, so they never count as negative usage.
3. Pace, burn, projections, sparklines and the dashboard are all computed from that file.
4. The latest payload is kept in `~/.ouroburn/last.json` for the dashboard.

Data only flows while Claude Code is running: Ouroburn measures, it does not poll. A status line must never break its host, so any error falls back to a one‑word line.

## Commands

| Command | |
|---|---|
| `ouroburn.py install` | install / update, set as Claude Code status line |
| `ouroburn.py uninstall` | restore your previous status line (history is kept) |
| `ouroburn.py watch` | live dashboard |
| `ouroburn.py demo [flags]` | synthetic preview: `--compact --hot --weekly-only --watch --dashboard --set key=value` |
| `ouroburn.py config` | print the active config |
| `ouroburn.py doctor` | what Ouroburn sees: settings, sample count, the raw `rate_limits` |

Set `OUROBURN_HOME` to keep state somewhere other than `~/.ouroburn`, and `CLAUDE_CONFIG_DIR` if your Claude settings live elsewhere.

## Troubleshooting

- **"no quota data yet".** Quota windows appear after the first reply on a subscription plan (Pro / Max / Team). API‑key sessions have no quota to show.
- **Only a `7d` row.** That's normal: your account currently reports only the weekly window.
- **Burn rate `0.0`, no sparkline.** Ouroburn needs a few readings with movement. Give it some prompts.
- **Odd glyphs.** Use a font with box‑drawing characters (Cascadia, JetBrains Mono, SF Mono, Fira Code…).
- **Anything else.** Run `python3 ~/.ouroburn/ouroburn.py doctor`.

## Contributing

One file, standard library only. Run the demos before sending a change. The screenshots are generated from the real renderer:

```bash
python3 scripts/screenshots.py      # rewrites assets/*.svg
```

## License

[MIT](LICENSE)
