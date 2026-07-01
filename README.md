# 🏋️ LIFTLOG

A self-hosted workout tracker that runs on your local network. Log sessions, track PRs, generate AI workout plans, and earn achievements — all from any browser on your home network.

---

## What's included

| File | Purpose |
|------|---------|
| `server.py` | Python backend — serves the app and stores all data in SQLite |
| `liftlog.html` | The full app — one file, no build step needed |
| `liftlog.db` | Created automatically on first run — your workout data |

---

## Requirements

- Python 3.8 or newer
- That's it. No pip installs, no Node, no npm.

Check your version:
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
# On this machine:   http://localhost:8000/liftlog.html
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

Create a systemd service so LiftLog starts whenever your server does:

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

Enable and start:
```bash
sudo systemctl enable liftlog
sudo systemctl start liftlog

# Check it's running
sudo systemctl status liftlog
```

Common commands:
```bash
sudo systemctl stop liftlog      # stop the server
sudo systemctl restart liftlog   # restart after updating files
sudo systemctl disable liftlog   # stop auto-starting on boot
```

---

## Updating

When you get a new `liftlog.html` or `server.py`:

```bash
# Copy the new file(s) to your liftlog folder, then:
sudo systemctl restart liftlog

# Then hard-refresh your browser:
# Ctrl + Shift + R   (Windows / Ubuntu)
# Or open in a private/incognito window to bypass cache
```

**liftlog.html only** — no restart needed, just hard-refresh the browser.

**server.py** — always restart the service. The server automatically migrates your database on startup — your data is never lost.

---

## Accessing from other devices

Any device on the same network can use LiftLog:

1. Find your server's local IP:
   ```bash
   hostname -I   # Ubuntu
   ipconfig      # Windows — look for IPv4 Address
   ```

2. Open `http://<ip>:8000/liftlog.html` on any browser

3. Bookmark it — the address stays the same as long as your server's IP doesn't change

**Tip:** Set a static local IP for your server in your router's admin panel (usually at `192.168.1.1`) under DHCP reservations. This keeps the address permanent.

---

## AI Workout Planner

The Plan tab generates personalised weekly programs using your actual training data.

**Setup (one time):**
1. Go to **Settings → AI Setup**
2. Pick a provider — **Groq is recommended** (free, fast)
3. Get a free Groq key at [console.groq.com/keys](https://console.groq.com/keys)
4. Paste the key and click **Test** to verify it works
5. Set your equipment in **Settings → Equipment** — the AI only suggests exercises you can actually do

**Generating a plan:**
1. Go to **Plan → AI Planner**
2. Describe your goal, pick your training days and experience level
3. Hit **Generate** — the AI sees your PRs, recent training frequency, and equipment
4. Save individual days as templates to load them in the Log Session screen

---

## Data & backups

All data is stored in `liftlog.db` (SQLite) in the same folder as `server.py`.

**Manual backup:**
```bash
cp ~/liftlog/liftlog.db ~/liftlog/liftlog.db.backup
```

**Export from the app:**
Go to **Settings → Export** to download:
- Workout history as CSV (opens in Excel / Google Sheets)
- Body weight log as CSV  
- Full JSON backup of everything

**Recommended:** Export monthly as a habit, and keep a copy of `liftlog.db` somewhere safe (Google Drive, USB drive).

---

## Features

| Feature | Where |
|---------|-------|
| Log workouts with per-set reps, weight, volume | Train → Log Session |
| Workout templates — save and load routines | Train → Templates |
| Plate calculator with visual barbell diagram | Train → Plates |
| Dashboard with volume trends and top exercises | Analyze → Dashboard |
| Progress charts and PR board per exercise | Analyze → Progress |
| Full session history with search/filter | Analyze → History |
| Body weight tracking with chart | Analyze → Body Weight |
| AI weekly program generator (Groq / OpenAI) | Plan → AI Planner |
| 1,800+ achievements that grow with your library | Achieve → Achievements |
| Equipment profile — controls AI suggestions | Settings → Equipment |
| AI provider setup with key tester | Settings → AI Setup |
| Exercise library with YouTube video links | Settings → Exercises |
| CSV and JSON data export | Settings → Export |

---

## Troubleshooting

**Port already in use:**
```bash
sudo fuser -k 8000/tcp
python3 server.py
```

**Blank white/purple page:**
The browser cached an old version. Open in a private/incognito window, or press `Ctrl+Shift+R` for a hard refresh.

**Can't reach from other devices:**
- Make sure the server is running (`sudo systemctl status liftlog`)
- Check you're using the right IP (`hostname -I` on the server)
- Make sure both devices are on the same network (wifi + ethernet on same router counts)
- Check your firewall isn't blocking port 8000:
  ```bash
  sudo ufw allow 8000
  ```

**Database issues on startup:**
The server migrates automatically. If you see migration messages in the terminal, that's normal — it's preserving your data while updating the schema.

---

## Tech stack

- **Backend:** Python 3 stdlib only — `http.server`, `sqlite3`, `json`. Zero dependencies.
- **Frontend:** React 18 + Babel (loaded from CDN). Single HTML file, no build step.
- **Database:** SQLite — a single file, no server process needed.
- **AI:** OpenAI-compatible API — works with Groq (free) or OpenAI.

---

*Built with Claude — claude.ai*
