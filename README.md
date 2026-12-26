# Edvanta — Private Student Learning Gap Analyzer

**Edvanta** is an open-access, interactive **student-only** learning gap analyzer where every engineering student gets their own **private workspace** — no public profile lists, adaptive diagnostics, live readiness simulation, and **server-enforced inactivity auto-logout** to protect accounts on shared devices.

## Key Features
- **Private Student Accounts (No Public Profile List):** Each student signs up or logs in with their own email & password (`scrypt` salted hash + SQLite sessions). Students only ever see their own scores, study plan, and reports. A single isolated demo account (`demo@edvanta.app` / `demo1234`) is available for quick previews.
- **Silent Backend Auto-Logout:** Fixed **2-minute** inactivity timeout enforced cleanly in the backend (`backend/auth.py` + SQLite `sessions` table, configurable via `SESSION_TIMEOUT_MINUTES=2`). No distracting countdown timers or popups are shown to students — expired sessions redirect cleanly to Sign In on the next request.
- **Clean New-User Experience:** New accounts start genuinely empty (no fake baseline scores or pre-filled topic mastery map) until the student completes the 6-question diagnostic quiz or logs their first score.
- **Interactive Gap Radar & What-If Simulator:** Slide your weakest subjects upward to preview your projected mastery jump and simulated radar polygon live.
- **Topic Mastery Map & Study Drawer:** Click any topic tile to view prerequisites, key concepts, update confidence inline, open matched free resources, or launch targeted practice.
- **6-Question Diagnostic & Adaptive Practice:** Auto-detect weak areas across DSA, OS, DBMS, CN, DM, and DLD, or drill fresh parametric problems with hints, instant explanations, and streak tracking.
- **Study Plan, CSV Import & Printable Reports:** Persistent weekly recovery checklist, TF-IDF resource recommendations, personal score entry & CSV upload, CSV/JSON export, and print-to-PDF layout.

---

## Quick Run (Local)
```bash
./start.sh
```
Or manually:
```bash
pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```
Open `http://localhost:8000`.

---

## Easy 1-Click Deployment

### Option 1: Render (`render.yaml` included)
1. Push this folder to a GitHub repository.
2. Go to [render.com](https://render.com) → **New + → Blueprint** and select the repo.
3. Render reads `render.yaml`, builds automatically, and gives you a live HTTPS URL.
   *(Tip: attach a Render Persistent Disk at `/var/data` and set `EDVANTA_DB_PATH=/var/data/edvanta.db` to keep student accounts across redeploys.)*

### Option 2: Railway (`railway.json` & `Procfile` included)
1. Push to GitHub.
2. Go to [railway.app](https://railway.app) → **New Project → Deploy from GitHub Repo**.
3. Railway detects `railway.json` / `Procfile` and deploys immediately with health checks at `/api/health`.

### Option 3: Docker (`Dockerfile` included)
```bash
docker build -t edvanta .
docker run -p 8000:8000 -v edvanta_data:/app/data edvanta
```

### Environment Variables
See `.env.example` for `PORT`, `EDVANTA_DB_PATH`, `SESSION_TIMEOUT_MINUTES`, `SEED_DEMO_DATA`, and `CORS_ORIGINS`.
