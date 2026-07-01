# 🏋️ LIFTLOG

A self-hosted workout tracker that runs on your local network. Log sessions, track PRs, manage nutrition, plan progressive overload programs, and earn achievements — all from any browser on your home network.

---

## What's included

| File | Purpose |
|------|---------|
| `server.py` | Python backend — serves the app and stores all data in SQLite |
| `liftlog.html` | The full app — one file, no build step needed |
| `liftlog.db` | Created automatically on first run — your data lives here |

---

## Requirements

- Python 3.8 or newer
- That's it. No pip installs, no Node, no npm.

```bash
python3 --version
```

Ubuntu has Python 3 pre-installed. Windows users can download from [python.org](https://python.org) — tick **"Add Python to PATH"** during install.

---

## Quick start

```bash
# 1. Put both files in the same folder
mkdir ~/liftlog
cp server.py liftlog.html ~/liftlog/
cd ~/liftlog

# 2. Start the server
python3 server.py

# 3. Open in your browser
# On this machine:    http://localhost:8000/liftlog.html
# From other devices: http://<your-ip>:8000/liftlog.html
```

The server prints your network address on startup:
```
🏋️  LiftLog server running
  Local:   http://localhost:8000/liftlog.html
  Network: http://192.168.1.30:8000/liftlog.html
  DB:      /home/you/liftlog/liftlog.db
```

---

## Run automatically on boot (Ubuntu)

```bash
sudo nano /etc/systemd/system/liftlog.service
```

Paste this (update the path to match where your files are):

```ini
[Unit]
Description=LiftLog Workout Tracker
After=network.target

[Service]
WorkingDirectory=/home/YOUR_USERNAME/liftlog
ExecStart=python3 /home/YOUR_USERNAME/liftlog/server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable liftlog
sudo systemctl start liftlog
sudo systemctl status liftlog   # verify it's running
```

Common commands:
```bash
sudo systemctl stop liftlog      # stop
sudo systemctl restart liftlog   # restart after updating files
sudo systemctl disable liftlog   # stop auto-starting on boot
```

---

## Updating

When you get a new `liftlog.html` or `server.py`, copy the file(s) to your liftlog folder then:

**liftlog.html only** — hard-refresh the browser (`Ctrl+Shift+R`). No restart needed.

**server.py changed** — restart the service, then hard-refresh:
```bash
sudo systemctl restart liftlog
```

The server automatically migrates your database on every restart. Your data is never lost.

---

## Accessing from other devices

1. Find your server's local IP:
   ```bash
   hostname -I   # Ubuntu
   ipconfig      # Windows — look for IPv4 Address
   ```
2. Open `http://<ip>:8000/liftlog.html` on any browser on the same network
3. Bookmark it — the address stays the same as long as your server's IP doesn't change

**Tip:** Set a static local IP for your server in your router's DHCP reservations to keep the address permanent.

---

## Navigation

| Group | Tabs |
|-------|------|
| **Dashboard** | Daily snapshot — body weight, water, calories in/out, today's workout, achievements, trends |
| **Track** | Log Session, Plates, Body Weight, Water, Nutrition |
| **Analyze** | Progress, Stats, History |
| **Plan** | AI Planner, Periodization, Templates |
| **Achieve** | Achievements |
| **Settings** | Equipment, AI Setup, Exercises, Food Database, Recipes, Export |

---

## Features

### Dashboard
A daily snapshot every time you open the app:
- Today's body weight, water intake (vs goal), calories consumed, and calories burned
- Today's workout or last session exercises
- Recently unlocked achievements
- This week vs last week (volume, sessions, sets)
- 30-day body weight trend chart

### Track
- **Log Session** — per-set reps, weight, and volume. Ghost placeholders show your last session's numbers when you select an exercise. Optional manual duration override for calorie estimation.
- **Plates** — plate calculator with visual barbell diagram. Supports standard and EZ curl bars, saves your bar weight preferences.
- **Body Weight** — log daily weight, view chart history
- **Water** — quick-add buttons (glass, bottle, large, gallon), custom amounts, daily goal with body-weight-based recommendations (standard ½ BW or athletic ⅔ BW in oz)
- **Nutrition** — macro rings (calories, protein, carbs, fat) vs daily targets. Log foods and recipes by meal type. Target calculator using Mifflin-St Jeor BMR formula.

### Analyze
- **Progress** — PR board with estimated 1RM (Epley formula), per-exercise line charts (max weight or est. 1RM over time), plateau detection (flags exercises with no new PR in last 5 sessions)
- **Stats** — pure numbers, no charts. Lifetime all-time stats + period breakdown (week/month/year) with ← older / newer → navigation. Compare to previous period toggle shows side-by-side columns with % change.
- **History** — full session log searchable by date, exercise, or body part. Inline set editing. Per-session calorie estimate and duration.

### Plan
- **AI Planner** — generates personalised weekly programs using your actual PRs, recent training frequency, and equipment profile. Save days as templates.
- **Periodization** — Double Progression method. Set a rep range (e.g. 8–12) and weight increment per exercise. The app tracks your progress from actual logged history and tells you when you've earned a weight increase. Includes:
  - Import exercises from an existing template
  - 🏋️ Train Today button — loads the correct weights directly into Log Session (bumped if earned, same if not)
  - Session history table — last 8 sessions per exercise, color-coded by whether you hit your rep range
  - Completion reports — planned vs actual, suggested starting weights for your next program
- **Templates** — save and load workout routines

### AI features
The AI Planner and Food Database AI lookup both use the same key. Supports:
- **Groq** (recommended — free): llama-3.3-70b, llama3-8b, mixtral, gemma2
- **OpenAI**: gpt-4o, gpt-4o-mini, gpt-3.5-turbo

Setup: **Settings → AI Setup** → pick provider → paste key → click Test.

Get a free Groq key at [console.groq.com/keys](https://console.groq.com/keys).

### Nutrition & Food Database
- **Food Database** (Settings) — searchable database seeded with 25 common foods. Add manually or use AI lookup (type a food name, pick a unit, AI returns macros). Each food has a base unit (cup, oz, g, item, etc.) — logged quantities scale linearly.
- **Recipes** (Settings) — combine multiple foods into a named recipe with servings. Per-serving macros auto-calculated. Recipes appear in the Nutrition search alongside individual foods.
- **Nutrition tab** — log foods and recipes by meal type. Macro rings update live. Cup-fraction preset buttons (¼ ⅓ ½ ¾ 1 1.5 2) appear for cup-based foods.

### Achievements
1,700+ achievements across categories including Getting Started, Session Milestones, Consistency, Volume, Variety, Personal Records, Body Part Volume, and Your Exercises. The Your Exercises category auto-generates a full achievement ladder for every exercise in your library — session milestones, weight steps every 5lb, volume tiers, and set count milestones. Filter by category and drill down to a specific exercise.

---

## AI Setup

1. Go to **Settings → AI Setup**
2. Pick **Groq** (free) or OpenAI
3. Get a free Groq key at [console.groq.com/keys](https://console.groq.com/keys)
4. Paste the key and click **Test**
5. Set your equipment in **Settings → Equipment** — the AI only suggests exercises you can actually do

---

## Data & backups

All data is stored in `liftlog.db` (SQLite) in the same folder as `server.py`.

```bash
# Manual backup
cp ~/liftlog/liftlog.db ~/liftlog/liftlog.db.backup
```

Export from the app at **Settings → Export**:
- Workout history as CSV
- Body weight log as CSV
- Full JSON backup

Recommended: export monthly and keep a copy of `liftlog.db` somewhere safe.

---

## Troubleshooting

**Port already in use:**
```bash
sudo fuser -k 8000/tcp
python3 server.py
```

**Blank or broken page:**
Hard-refresh: `Ctrl+Shift+R` (Windows/Linux) or `Cmd+Shift+R` (Mac). Or open in a private/incognito window.

**Can't reach from other devices:**
- Check the server is running: `sudo systemctl status liftlog`
- Check your IP: `hostname -I`
- Make sure both devices are on the same network
- Allow the port through the firewall:
  ```bash
  sudo ufw allow 8000
  ```

**Database messages on startup:**
Normal. The server prints migration messages when it updates the schema — your data is preserved.

---

## Tech stack

- **Backend:** Python 3 stdlib only — `http.server`, `sqlite3`, `json`. Zero dependencies.
- **Frontend:** React 18 + Babel (loaded from CDN). Single HTML file, no build step.
- **Database:** SQLite — one file, no server process needed.
- **AI:** OpenAI-compatible API — works with Groq (free) or OpenAI.

---

*Built with Claude — claude.ai*
