<div align="center">

# ◉ OUROBURN

**Your Claude Code quota, live in the status line, with Codex and Gemini alongside.**

![python](https://img.shields.io/badge/python-3.8%2B-a78bfa?style=flat-square)
![dependencies](https://img.shields.io/badge/dependencies-none-22d3ee?style=flat-square)
![platforms](https://img.shields.io/badge/macOS%20·%20Linux%20·%20WSL%20·%20Windows-f472b6?style=flat-square)
![license](https://img.shields.io/badge/license-MIT-4ade80?style=flat-square)
![npm](https://img.shields.io/badge/npx-ouroburn-fbbf24?style=flat-square)

<img src="assets/compact.svg" alt="Ouroburn compact status line">

</div>

---

## What it does

You work, and Ouroburn keeps an eye on your quota. It sits in Claude Code's status line and answers the questions you'd otherwise keep guessing at:

- **How much have I used?** Weekly, 5‑hour and per‑model: whatever windows your account reports.
- **Am I going too fast?** The bar shows your usage against how much of the week has passed.
- **How fast am I spending right now?** A live burn rate.
- **Where will I end up?** A projection for the moment the window resets.
- **Will I run out?** If you're on track to hit 100 % before the reset, it tells you when.

Use Codex CLI or Gemini CLI too? Ouroburn picks them up automatically and shows them next to Claude.

Gave API keys to other people? The dashboard can also show [what each key spends this week](#api-keys-usage-per-person), with an optional weekly budget per person.

For the bigger picture, open the live dashboard in a second terminal.

Everything stays on your machine. The status line only reads what Claude Code already passes to it, so no network, no tokens, no setup beyond one command. The only part that calls Anthropic's API is the optional API-keys panel, and only once you give it an Admin key.

---

## Quick start

```bash
npx ouroburn install
```

That's it. The next Claude Code prompt shows the meter.

Prefer git, or no Node around?

```bash
git clone https://github.com/0xspaanky/ouroburn.git
cd ouroburn
python3 ouroburn.py install
```

Either way you need **Python 3.8+**. Node is only used for the `npx` install; the status line itself runs on Python. To update, run `npx ouroburn@latest install` again (or `git pull` + `install`).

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

## Codex and Gemini

If you also use **OpenAI Codex CLI** or **Google Gemini CLI**, Ouroburn finds them and adds them to the same views:

<img src="assets/agents.svg" alt="Claude Code, Codex and Gemini together">

Ouroburn doesn't install anything into them. It reads the session logs they already write:

| CLI | Where Ouroburn looks | What you get |
|---|---|---|
| **Codex** | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (or `$CODEX_HOME`) | Your real **5‑hour and weekly** limits: Codex records them after every reply. Same bars, pace, burn and projections as Claude. |
| **Gemini** | `~/.gemini/tmp/*/chats/` | **Requests and tokens since midnight Pacific**, when Gemini's daily quota resets. Gemini doesn't report a percentage, so set `gemini_daily_requests` to your plan's daily limit and you get a bar too. |

Where they show up:

- **in Claude Code's status line**, next to Claude, when you've used them in the last day (`"agents": []` turns this off),
- **in the dashboard**: `ouroburn watch --agent codex` puts Codex in the snakes, with the others listed below,
- **anywhere else** with `ouroburn status`, the one‑liner below.

### `ouroburn status`: for tmux, prompts and bars

One line covering every agent:

<img src="assets/status.svg" alt="ouroburn status">

```bash
ouroburn status                    # colours for your terminal
ouroburn status --agent codex      # just one agent
ouroburn status --plain            # no colours
ouroburn status --tmux             # tmux colour codes
```

**tmux**, live in the status bar:

```tmux
set -g status-interval 30
set -g status-right '#(ouroburn status --tmux)'
```

**Shell prompt** (bash/zsh), printed before each prompt:

```bash
PROMPT_COMMAND='ouroburn status --agent codex'      # bash
precmd() { ouroburn status --agent codex }          # zsh
```

Installed with `npx` or git rather than `npm i -g`? Use `python3 ~/.ouroburn/ouroburn.py status` in place of `ouroburn status`.

---

## Live dashboard

```bash
python3 ~/.ouroburn/ouroburn.py watch                 # or: npx ouroburn watch
python3 ~/.ouroburn/ouroburn.py watch --agent codex   # focus another CLI
```

Run it in a second terminal or a split pane:

<img src="assets/dashboard.svg" alt="ouroburn watch dashboard">

- **The snakes.** Each window is an *ouroboros* that grows clockwise from its tail at 12 o'clock as you spend quota. The head `◉` is where you are, `◇` is where even pacing would put you, and at 100 % the head bites the tail. The outer snake is the week, the inner one the 5 hours. Its scales ripple while you watch.
- **Side panel.** Reset time, elapsed %, live burn, the *budget* (how many %/h you can still afford to land exactly on 100 %), and the verdict.
- **BURN.** 5‑hour usage in 10‑minute buckets.
- **HEATMAP.** When during the week you actually spend your quota, by day × hour.
- **OTHER AGENTS.** The rest of your CLIs at a glance.
- **API KEYS.** With an Admin key set: each key's spend this week, its share and its budget. See [API keys: usage per person](#api-keys-usage-per-person).

<img src="assets/dashboard-codex.svg" alt="dashboard focused on Codex">

---

## API keys: usage per person

Gave API keys to other people from your Claude Console organization? The dashboard shows **how much each key spends this week**, with its share of the week, today and the month, and optionally **a weekly budget per person**.

<img src="assets/dashboard-keys.svg" alt="API keys panel in the dashboard">

It reads Anthropic's [Usage and Cost Analytics API](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api), which needs:

- a **Claude Console organization** (platform.claude.com), not a claude.ai plan,
- an **Admin API key** (`sk-ant-admin…`): an org admin creates one in the Console under **Settings → Admin keys**. Give Ouroburn its own key, with an expiry date.

Setup, once:

```bash
ouroburn sdk                                   # installs Anthropic's Python SDK into ~/.ouroburn/sdk
printf '%s' 'sk-ant-admin…' > ~/.ouroburn/admin.key && chmod 600 ~/.ouroburn/admin.key
```

and in `~/.ouroburn/config.json`:

```json
{ "admin_key_file": "~/.ouroburn/admin.key" }
```

(or `export OUROBURN_ADMIN_KEY=…` in the terminal that runs `watch`). Don't put the admin key in `ANTHROPIC_API_KEY`: Claude Code would pick it up.

**The week follows your Claude weekly reset**, so "this week" means the same thing everywhere in Ouroburn. API keys don't have a weekly limit of their own; they're billed per token. Lining them up with your reset just gives everything one clock. Without a Claude reading yet, the week starts Monday 00:00 UTC.

**Weekly budgets**, by key name (any letter case) or key id, in dollars:

```json
{ "key_budgets": { "alice-research": 150, "bob-backend": 60 } }
```

Each budgeted key gets the same treatment as your quota: a bar measured against the week's clock (dim violet = room left, red = spending faster than the budget allows), then `→69%` (projected at reset), `▲ over Thu 00:49` (on track to pass the budget, and when), or `■ over`. Budgets are for watching only; Ouroburn doesn't block anything. To actually cap spending, use spend limits in the Console.

Good to know:

- **Not real time.** Anthropic's usage data lands **within about 4 hours, sometimes up to 24**. The panel says how fresh it is ("data as of…") and re-reads every 15 minutes in the background.
- **Today and month are UTC days**, like Anthropic's billing; the week runs from reset to reset.
- Requests made without an API key (Console workbench, Claude Code signed in without a key, workload identity) show up as **"no key"**.
- Only the dashboard uses this. The status line stays dependency-free and never calls the API.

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
| `agents` | `"auto"` | other CLIs to show: `"auto"` (whatever is installed), `["codex"]`, `["codex", "gemini"]`, `[]` for none |
| `gemini_daily_requests` | `0` | your Gemini daily request limit; `0` just counts requests and tokens |
| `keys_panel` | `"auto"` | API‑key panel in the dashboard: `"auto"` (when an admin key is set), `true`, `false` |
| `admin_key_file` | `""` | file holding your Admin API key (or set `OUROBURN_ADMIN_KEY`) |
| `key_budgets` | `{}` | weekly USD budget per key name or id, e.g. `{"alice": 100}` |
| `keys_refresh_min` / `keys_rows` | `15` / `8` | how often the panel re-reads, how many keys it lists |
| `color` | `"auto"` | `"truecolor"`, `"256"`, `"none"`, `"tmux"` (also honours `NO_COLOR`) |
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

**Claude only:** keep Codex and Gemini out of the status line.
```json
{ "agents": [] }
```

**Gemini with a bar:** e.g. a 1,000‑requests‑a‑day plan.
```json
{ "gemini_daily_requests": 1000 }
```

Preview any combination without touching your config:
```bash
python3 ouroburn.py demo --compact --set bar_style=marker --set 'compact_extras=["pace"]'
python3 ouroburn.py demo --agents --compact      # with Codex and Gemini
python3 ouroburn.py demo --dashboard --keys      # the API-key panel
```

---

## How it works

1. Claude Code runs the status‑line command and pipes it a JSON payload. Ouroburn reads `rate_limits.<window>.used_percentage` and `resets_at`, accepting epoch seconds, epoch milliseconds or ISO dates.
2. Each reading is appended to `~/.ouroburn/history.jsonl`: at most one row a minute unless a value moves, trimmed to `history_days`. Window resets are detected, so they never count as negative usage.
3. Pace, burn, projections, sparklines and the dashboard are all computed from that file.
4. The latest payload is kept in `~/.ouroburn/last.json` for the dashboard.
5. Codex and Gemini are read from their own session logs, with the results cached by file size and mtime so the status line stays fast. Their samples go to `history-codex.jsonl` / `history-gemini.jsonl`.

Data only flows while Claude Code is running: Ouroburn measures, it does not poll. A status line must never break its host, so any error falls back to a one‑word line.

## Commands

| Command | |
|---|---|
| `ouroburn.py install` | install / update, set as Claude Code status line (`update` does the same) |
| `ouroburn.py uninstall` | restore your previous status line (history is kept) |
| `ouroburn.py watch [--agent codex\|gemini]` | live dashboard |
| `ouroburn.py status [--agent X] [--plain\|--tmux]` | one line for every agent |
| `ouroburn.py demo [flags]` | synthetic preview: `--compact --hot --weekly-only --agents --status --watch --dashboard --focus codex --set key=value` |
| `ouroburn.py config` | print the active config |
| `ouroburn.py sdk` | install Anthropic's Python SDK for the API‑key panel |
| `ouroburn.py doctor` | what Ouroburn sees: settings, sample count, the raw `rate_limits`, Codex/Gemini detection |

With `npm i -g ouroburn` every command is just `ouroburn <command>`; with `npx`, `npx ouroburn <command>`.

Set `OUROBURN_HOME` to keep state somewhere other than `~/.ouroburn`, `CLAUDE_CONFIG_DIR` if your Claude settings live elsewhere, `CODEX_HOME` for Codex, and `OUROBURN_GEMINI_DIR` for a non-default Gemini folder.

## Troubleshooting

- **"no quota data yet".** Quota windows appear after the first reply on a subscription plan (Pro / Max / Team). API‑key sessions have no quota to show.
- **Only a `7d` row.** That's normal: your account currently reports only the weekly window.
- **Burn rate `0.0`, no sparkline.** Ouroburn needs a few readings with movement. Give it some prompts.
- **Codex not showing.** It appears after your first Codex reply on a ChatGPT plan (that's when Codex writes its limits). Check `doctor`: it shows whether `~/.codex/sessions` was found.
- **API‑key panel shows an error.** `401`: the admin key is wrong or expired. `403`: it's a regular key, not an Admin key. "SDK missing": run `ouroburn sdk`. `doctor` shows whether the key and SDK are found.
- **Gemini shows counts but no bar.** Set `gemini_daily_requests`. Gemini doesn't publish a usage percentage.
- **Odd glyphs.** Use a font with box‑drawing characters (Cascadia, JetBrains Mono, SF Mono, Fira Code…).
- **Anything else.** Run `python3 ~/.ouroburn/ouroburn.py doctor`.

## Contributing

`ouroburn.py` is the whole tool: one file, standard library only. `bin/ouroburn.js` is the npm launcher that finds Python. Run the demos before sending a change. The screenshots are generated from the real renderer:

```bash
python3 scripts/screenshots.py      # rewrites assets/*.svg
```

## License

[MIT](LICENSE)
