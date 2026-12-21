# ◉ OUROBURN

*The quota that eats its own tail.*

**A live consumption monitor for Claude Code.** It tracks the 5‑hour window, the weekly window and the per‑model weekly windows. It tells you whether you are burning faster than the quota allows, and when you would run dry.

Claude subscriptions are now limited by a **weekly** quota on top of the 5‑hour one. Indicators that show only "5h used %" miss the limit that actually stops you on Thursday. OUROBURN keeps a local history of every reading Claude Code reports, so it can show how fast you are consuming and where that pace leads.

```
◉ OUROBURN  Opus 5.5 Max 20x  ctx ▰▰▰▱▱▱▱▱ 37%  $4.18
     5h ━━━━━━━━━━╸───────  61%  ↺ 1h54m  ▂██▁▁▅▁▆▁▁▂▁  3.2%/h  on pace  →79% ✓
     7d ━━━━━━━━━━━━━━━╸──  84%  ↺ 2d 14h  ··▇▇▇█▃  +21% ahead  ▲ dry Tue 03:23
7d·opus ━━━━━━━━━╸━───────  52%  ↺ 2d 14h  -11% under  →91% ✓
```

| Element | Meaning |
|---|---|
| `━━━━━━━━━─────` | Usage measured against time. **Gradient** = quota used. **Red** = quota used *beyond* how much of the window has passed (overspend). **Dim violet** = time that passed without using quota (room left on the table). **Faint** `─` = time still ahead. All violet, no red: you're under pace. Red at the end: you're burning too fast. |
| `↺ 1h54m` | Time until the window resets |
| `▃▅▃█▁▄` | 5h: consumption per 10 min over the last 2 h. 7d: consumption per day over the last 7 days. |
| `10.8%/h` | Live burn rate (slope of the last 30 min) |
| `+10% ahead` / `-11% under` / `on pace` | Used % minus elapsed % of the window |
| `→90% ✓` / `→116% ▲` | Projected usage at reset (live burn blended with the window average) |
| `▲ dry Tue 03:15` | At the current burn you hit 100 % **before** the reset, and this is when |
| `■ limit · back 14:42` | You are capped; this is when the window reopens |
| `◉` dot | Colour of the worst window: cyan cool · green steady · amber hot · red critical |

## Live dashboard

`python3 ~/.ouroburn/ouroburn.py watch` opens a full-screen instrument panel in a second terminal. Each quota window is an **ouroboros**, a snake that grows clockwise from its tail at 12 o'clock as you spend quota. Its head `◉` is where you are now, and `◇` is where linear pace would put you. When usage hits 100%, the head bites the tail. Scales ripple along the body while you watch. The outer snake is the weekly window and the inner one is the 5‑hour window. Below them are a 5‑hour burn chart and a 7‑day × 24‑hour heatmap of when you actually spend your weekly quota.

```
● O U R O B U R N   the quota that eats its own tail          Opus 5.5 · Max 20x · Mon 13:22:47
───────────────────────────────────────────────────────────────────────────────────────────────
           ·····∙•●●●●             5H WINDOW
       ·····         ●●●●●         ━━━━━━━━━━━━━━━━━━━╸────────── 63%
     ···                 ●●●       resets    15:16  (in 1h53m)
    ◉∘      ····∙•▪▪▪      ●●      pace      62% elapsed  on pace
   ●●     ···       ▪▪▪     ●●     burn now  3.6%/h
  ●●     ··           ▪▪     ●●    budget    19.25%/h to land at 100%
  ●     ··     84%     ▪▪     ●    verdict   →83% ✓
  ●     ·     WEEK      ▪     ●    
  ●     ··   CRITICAL  ▪▪     ●    7D WINDOW
  ●●     ··           ▪▪     ●●    ━━━━━━━━━━━━━━━━━━━━━━━━━╸──── 84%
   ●●     ·∘◉       ▪▪▪     ●●     resets    Thu 03:46  (in 2d 14h)
    ●●      ▪▪▪▪▪▪▪▪▪      ●●      pace      63% elapsed  +21 ahead
     ●●●                 ●●●       burn now  1.17%/h · 28%/day
       ◈●●●●         ●●●●●         budget    0.26%/h to land at 100%
           ●●●●●●●●●●●             verdict   ▲ dry Tue 03:23
                                   
                                   7d·opus   ━━━━━━━━━━━━━━━╸━━━─────────── 52%  →91% ✓
───────────────────────────────────────────────────────────────────────────────────────────────
BURN  5-hour usage per 10 min · last 5h00m · peak 9.2%
                          ██        ▂▂                        
                          ██    ▇▇  ████                      
                        ▃▃██▄▄  ██  ████  ▂▂▂▂                
          ▃▃      ▇▇▇▇▇▇██████▂▂██  ████▃▃████  ▂▂    ▃▃      
   · · ·▅▅████▇▇▂▂████████████████▆▆██████████▃▃██▄▄▆▆██▃▃▃▃▃▃
  08:22       09:22       10:22       11:22       12:22       
───────────────────────────────────────────────────────────────────────────────────────────────
HEATMAP  weekly-limit consumption by hour · last 7 days
       0     3     6     9     12    15    18    21    
 Tue   · · · · · · · · · · · · · · · · · · · · · · · ·       —
 Wed   · · · · · · · · · · · · · · · · · · · · · · · ·       —
 Thu   · · · · · · · · · ▒▒▓▓▓▓▓▓▒▒░░▓▓▒▒▒▒▒▒▒▒▒▒▓▓▒▒▒▒   19.0%
 Fri   · · · · · · · · · ▓▓░░██░░▒▒▒▒██▒▒▒▒▒▒▒▒▒▒▒▒▒▒░░   17.9%
 Sat   · · · · · · · · · ▒▒▒▒▓▓░░░░▒▒▒▒██▒▒▒▒░░▓▓▓▓▒▒░░   17.8%
 Sun   · · · · · · · · · ▒▒▓▓██▒▒▒▒▒▒████▓▓░░▒▒▒▒██░░▒▒   22.0%
 Mon ◂ · · · · · · · · · ▒▒████░░░░· · · · · · · · · ·     6.9%
───────────────────────────────────────────────────────────────────────────────────────────────
 1268 samples · live · ◇ pace   ◉ head = used  ·  q quits
```

## Install

Requires Python 3.8+ and no packages.

```bash
git clone <this repo> && cd Ouroburn
python3 ouroburn.py install      # copies to ~/.ouroburn, sets statusLine in ~/.claude/settings.json
```

`install` backs up `settings.json` to `~/.ouroburn/settings.backup.<time>.json` and remembers your previous `statusLine`. `python3 ~/.ouroburn/ouroburn.py uninstall` puts it back.

Try it without installing:

```bash
python3 ouroburn.py demo              # status line, synthetic data
python3 ouroburn.py demo --hot        # a week that went badly
python3 ouroburn.py demo --compact    # one-line layout
python3 ouroburn.py demo --watch      # live dashboard (q to quit)
python3 ouroburn.py doctor            # what OUROBURN currently sees
```

## How it works

- Claude Code runs the status line command and pipes it a JSON payload. OUROBURN reads every window under `rate_limits` (`five_hour`, `seven_day`, `seven_day_opus`, …) as `used_percentage` + `resets_at`. Epoch seconds, epoch ms and ISO dates are all accepted.
- Each reading is appended to `~/.ouroburn/history.jsonl`: at most one row per minute unless a value moves, compacted to the last 15 days. Burn rate, sparklines, the burn chart and the heatmap all come from this file. Window resets are detected, so they never count as negative consumption.
- The last payload is kept in `~/.ouroburn/last.json` for the dashboard.
- Plan badge (Pro / Max 5x / Max 20x / Team) comes from `~/.claude.json`. Your e‑mail is never shown.
- No network, no credentials, no tokens read. A status line must never break the host: any error falls back to a one-word line.

> Data only flows while Claude Code is running. OUROBURN measures your real usage from the readings Claude Code reports. It does not poll anything.

## Config — `~/.ouroburn/config.json`

| Key | Default | |
|---|---|---|
| `layout` | `rows` | `rows` (header + one row per window, full detail) or `compact` (one line: bar, %, reset countdown in its own cell; warns only when you're about to run dry) |
| `bar_width` | `18` | |
| `show_context` / `show_cost` / `show_spark` | `true` | |
| `show_model_windows` | `true` | show `7d·opus` / `7d·sonnet` rows when Claude reports them |
| `sample_every_s` | `60` | min seconds between history rows when nothing moves |
| `history_days` | `15` | |
| `color` | `auto` | `truecolor`, `256`, `none` (also honours `NO_COLOR`) |

Set `OUROBURN_HOME` to keep state somewhere other than `~/.ouroburn`.

## License

MIT
