# ◉ QUASAR

**A live consumption reactor for Claude Code.** It tracks the 5‑hour window, the weekly window and the per‑model weekly windows. It tells you whether you are burning faster than the quota allows, and when you would run dry.

Claude subscriptions are now limited by a **weekly** quota on top of the 5‑hour one. Indicators that show only "5h used %" miss the limit that actually stops you on Thursday. QUASAR keeps a local history of every reading Claude Code reports, so it can show how fast you are consuming and where that pace leads.

```
◉ QUASAR  Opus 5.5 Max 20x  ctx ▰▰▰▱▱▱▱▱ 37%  $4.18
     5h ━━━━━━━━━━━┃╸─────  72%  ↺ 1h54m  ▃▅▃█▁▄▄▁▁▃▁▃  10.8%/h  +10 ahead  →102% ▲
     7d ━━━━━━━━━━━┃━━━╸──  84%  ↺ 2d 14h  ··▇▇▇█▃  +21 ahead  ▲ dry Tue 03:16
7d·opus ━━━━━━━━━╸─┃──────  52%  ↺ 2d 14h  -11 under  →90% ✓
```

| Element | Meaning |
|---|---|
| `━━━━┃━╸───` | Used % as a gradient bar. The white `┃` is the **pace tick**: how far you would be if you spread usage evenly across the window. Fill past the tick means you are burning ahead of budget. |
| `↺ 1h54m` | Time until the window resets |
| `▃▅▃█▁▄` | 5h: consumption per 10 min over the last 2 h. 7d: consumption per day over the last 7 days. |
| `10.8%/h` | Live burn rate (slope of the last 30 min) |
| `+10 ahead` / `-11 under` / `on pace` | Used % minus elapsed % of the window |
| `→90% ✓` / `→116% ▲` | Projected usage at reset (live burn blended with the window average) |
| `▲ dry Tue 03:15` | At the current burn you hit 100 % **before** the reset, and this is when |
| `■ limit · back 14:42` | You are capped; this is when the window reopens |
| `◉` orb | Colour of the worst window: cyan cool · green steady · amber hot · red critical |

## Live dashboard

`python3 ~/.quasar/quasar.py watch` opens a full-screen instrument panel in a second terminal. The outer ring is the weekly window and the inner ring is the 5‑hour window; `◆` marks pace. Below the rings are a 5‑hour burn chart and a 7‑day × 24‑hour heatmap of when you actually spend your weekly quota.

```
● Q U A S A R   consumption reactor                           Opus 5.5 · Max 20x · Mon 12:49:05
───────────────────────────────────────────────────────────────────────────────────────────────
           ·····●●●●●●             5H WINDOW
        ···           ●●●          ━━━━━━━━━━━━━━━━━━┃━━╸──────── 72%
      ··                 ●●        resets    14:43  (in 1h53m)
    ··       ···■■■■       ●●      pace      62% elapsed  +10 ahead
   ●      ···       ■■■      ●     burn now  10.8%/h
  ●●     ··           ■■     ●●    budget    14.83%/h to land at 100%
  ●     ·      84%      ■     ●    verdict   →102% ▲
  ●     ·     WEEK      ■     ●    
  ●     ·    CRITICAL   ■     ●    7D WINDOW
  ●●     ■■           ■■     ●●    ━━━━━━━━━━━━━━━━━━┃━━━━━━╸──── 84%
   ●      ◆■■       ■■■     ●●     resets    Thu 03:13  (in 2d 14h)
    ●●       ■■■■■■■       ●●      pace      63% elapsed  +21 ahead
      ◆●                 ●●        burn now  1.14%/h · 27%/day
        ●●●           ●●●          budget    0.26%/h to land at 100%
           ●●●●●●●●●●●             verdict   ▲ dry Tue 03:16
                                   
                                   7d·opus   ━━━━━━━━━━━━━━━╸──┃─────────── 52%  →90% ✓
───────────────────────────────────────────────────────────────────────────────────────────────
BURN  5-hour usage per 10 min · last 5h00m · peak 11.5%
                                            ██                
                                ▅▅          ██                
                            ▆▆  ████    ▇▇  ██  ▂▂            
                            ██▄▄████  ▇▇██▅▅██  ████    ▃▃  ▅▅
   · · · · · · ·▆▆▇▇▆▆▆▆██▇▇████████▁▁████████▅▅████▁▁▃▃██▁▁██
  07:49       08:49       09:49       10:49       11:49       
───────────────────────────────────────────────────────────────────────────────────────────────
HEATMAP  weekly-limit consumption by hour · last 7 days
       0     3     6     9     12    15    18    21    
 Tue   · · · · · · · · · · · · · · · · · · · · · · · ·       —
 Wed   · · · · · · · · · · · · · · · · · · · · · · · ·       —
 Thu   · · · · · · · · · ▒▒▓▓▓▓▓▓▒▒░░▓▓▒▒▒▒▒▒▒▒▒▒▓▓▒▒▒▒   19.0%
 Fri   · · · · · · · · · ▓▓░░██░░▒▒▒▒██▒▒▒▒▒▒▒▒▒▒▒▒▒▒░░   17.9%
 Sat   · · · · · · · · · ▒▒▒▒▓▓░░░░▒▒▒▒██▒▒▒▒░░▓▓▓▓▒▒░░   17.8%
 Sun   · · · · · · · · · ▒▒▓▓██▒▒▒▒▒▒████▓▓░░▒▒▒▒██░░▒▒   22.0%
 Mon ◂ · · · · · · · · · ▒▒████░░· · · · · · · · · · ·     6.8%
───────────────────────────────────────────────────────────────────────────────────────────────
 1268 samples · live · ◆ = pace (where linear usage would be)  ·  q quits
```

## Install

Requires Python 3.8+ and no packages.

```bash
git clone <this repo> && cd quasar
python3 quasar.py install      # copies to ~/.quasar, sets statusLine in ~/.claude/settings.json
```

`install` backs up `settings.json` to `~/.quasar/settings.backup.<time>.json` and remembers your previous `statusLine`. `python3 ~/.quasar/quasar.py uninstall` puts it back.

Try it without installing:

```bash
python3 quasar.py demo              # status line, synthetic data
python3 quasar.py demo --hot        # a week that went badly
python3 quasar.py demo --compact    # one-line layout
python3 quasar.py demo --watch      # live dashboard (q to quit)
python3 quasar.py doctor            # what QUASAR currently sees
```

## How it works

- Claude Code runs the status line command and pipes it a JSON payload. QUASAR reads every window under `rate_limits` (`five_hour`, `seven_day`, `seven_day_opus`, …) as `used_percentage` + `resets_at`. Epoch seconds, epoch ms and ISO dates are all accepted.
- Each reading is appended to `~/.quasar/history.jsonl`: at most one row per minute unless a value moves, compacted to the last 15 days. Burn rate, sparklines, the burn chart and the heatmap all come from this file. Window resets are detected, so they never count as negative consumption.
- The last payload is kept in `~/.quasar/last.json` for the dashboard.
- Plan badge (Pro / Max 5x / Max 20x / Team) comes from `~/.claude.json`. Your e‑mail is never shown.
- No network, no credentials, no tokens read. A status line must never break the host: any error falls back to a one-word line.

> Data only flows while Claude Code is running. QUASAR measures your real usage from the readings Claude Code reports. It does not poll anything.

## Config — `~/.quasar/config.json`

| Key | Default | |
|---|---|---|
| `layout` | `rows` | `rows` (header + one row per window) or `compact` (one line) |
| `bar_width` | `18` | |
| `show_context` / `show_cost` / `show_spark` | `true` | |
| `show_model_windows` | `true` | show `7d·opus` / `7d·sonnet` rows when Claude reports them |
| `sample_every_s` | `60` | min seconds between history rows when nothing moves |
| `history_days` | `15` | |
| `color` | `auto` | `truecolor`, `256`, `none` (also honours `NO_COLOR`) |

Set `QUASAR_HOME` to keep state somewhere other than `~/.quasar`.

## License

MIT
