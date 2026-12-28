# ThrowSim

**An ultimate frisbee play simulator.** Line up a stack, give your cutters their cuts, and watch the play run: the thrower holds while the cuts develop, picks a throw, and the disc flies with real lift, drag and curve while every defender races to stop it.

**[Try it live → throwsim.onrender.com](https://throwsim.onrender.com)**
<sub>Free hosting: if nobody has used it for a while, the first simulation can take up to a minute while the server wakes up.</sub>

![A play running: the DISC IN banner, every cutter makes a cut, the deep cutter beats their defender, the huck is caught in the end zone and confetti falls](docs/screenshots/huck.gif)

---

## What you can do

- **Set up any play.** Drag the 14 players anywhere, pick the handler, and shift-drag a cutter to aim their cut.
- **Choose the situation.** Man or zone defense, the mark's force (flick, backhand or none), the stall count, and wind in three directions.
- **Let the AI throw, or pick the target yourself.** The AI looks at every receiver, every release and how long to hold the disc, then takes the throw that gains the most ground among the safe ones.
- **Watch it play out.** A "DISC IN" banner, a live stall count that turns amber, orange then red at 8, 9 and 10, cuts and disc flight animated in real time, and confetti for a goal.
- **Read the result.** Every throw gets a completion rating (Excellent, Good, Contested, 50-50 or Incomplete) with its catch chance, the yards it gains, and how long the thrower held it.
- **Continue the possession.** After a catch, press **Next play** and the catcher becomes the new thrower, with everyone where the last play left them.
- **Save and share plays.** Name a play to get a link like `throwsim.onrender.com/?play=k3x9qa` that opens the same setup on any device.

| Setting up a play | The finished play |
|---|---|
| ![Setup: the offense spread across the field, each cutter with a cut arrow](docs/screenshots/setup.png) | ![Goal: the huck is caught in the end zone, with confetti](docs/screenshots/goal.png) |

<img src="docs/screenshots/phone.png" alt="ThrowSim on a phone" width="260" align="right">

It also works on a phone: the layout stacks, the field shrinks to fit, and players can be dragged by touch.

<br clear="right">

---

## How the simulation works

![A huck in flight: the deep cutter has beaten their defender while the result panel ranks every throw](docs/screenshots/huck-in-flight.png)

The interesting part is in [`backend/main.py`](backend/main.py). Everything is computed from physics and simple rules; nothing is random, so the same setup always gives the same result.

**The disc really flies.** Each throw is simulated step by step with aerodynamic lift and drag (they depend on the disc's angle of attack), the curve from the bank angle, and the wind. Flicks, backhands, inside-out and outside-in releases, hammers and scoobers each have their own launch settings. To hit a target, the simulator searches for the release speed and angle that land the disc there, rejecting throws that would skim the grass on the way.

**Players accelerate like athletes.** Everyone starts from standing, accelerates to a world-class sprint (7.5 m/s), and a cut lasts 2 seconds before the cutter pulls up. The thrower can hold the disc while the cuts develop. Holding longer can open a cutter up, but it costs stall count.

**Defenders don't know the play.** A defender guarding the receiver reacts in 0.15 s. Everyone else needs 0.5 s to read where the throw is going, unless it comes within a lunge of them. That is why the mark can't intercept a huck that goes over their head.

**Leading a cutter into space.** On long throws the AI can throw a floaty disc ahead of the cutter for them to run onto, like a real huck to the back of the stack.

**Beating your defender.** A cutter who starts ahead of their defender along the line of the cut has them beat. If the throw leads them, they catch it at least 90% of the time.

**Catch chance and outcome.** Each throw's catch chance comes from who gets to the disc first and by how much. At 50% or more the throw is caught, between 35% and 50% it falls incomplete, and below that the defense gets a block. Interceptions, throws out of bounds and Callahans (an interception in your own end zone) are also detected.

**How the AI chooses.** Among throws with at least a 75% catch chance, it takes the one that gains the most ground. If none is that safe, it takes the most likely throw. From stall 8 on, it just takes the surest throw.

---

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>React + TypeScript"] -- "POST /api/simulate<br/>/api/plays" --> A["FastAPI backend<br/>physics engine"]
    A -- "SQLAlchemy" --> D[("PostgreSQL<br/>saved plays")]
```

| Part | What it is | Where it runs |
|---|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind CSS; the field is drawn in SVG | Render static site |
| Backend | Python, FastAPI, Pydantic; the physics engine and the API | Render web service |
| Database | PostgreSQL through SQLAlchemy 2.0 (a local SQLite file in development) | Neon |

Settings come from environment variables, so the same code runs locally and online:

| Variable | Used by | Meaning |
|---|---|---|
| `DATABASE_URL` | backend | Database connection. When it's not set, a local SQLite file `backend/throwsim.db` is used. |
| `ALLOWED_ORIGINS` | backend | Which websites may call the API (CORS), comma-separated. Defaults to the local Vite servers. |
| `VITE_API_BASE` | frontend, at build time | The backend's address. Defaults to `http://localhost:8000`. |

Every push to `main` redeploys both the frontend and the backend.

---

## Run it locally

You need **Python 3.10+** and **Node.js 18+**. No accounts or keys are needed; locally, plays are saved in a SQLite file.

**1. Backend** (in one terminal):

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py                    # API on http://localhost:8000
```

Check it at http://localhost:8000/api/health. The interactive API docs are at http://localhost:8000/docs.

**2. Frontend** (in a second terminal):

```bash
cd frontend
npm install
npm run dev                       # app on http://localhost:5173
```

Then open **http://localhost:5173**. On macOS, Linux or Git Bash, `./run.sh` starts both at once.

---

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m unittest
```

There are **38 tests**. Most check the physics: Callahans, the force, zone defense, defenders reading the throw, hucks into space, the beat rule and how the AI chooses. The rest check the saved-play API and the settings. The API tests run against a throwaway in-memory database, so they never touch real data.

---

## API

| Method and path | What it does |
|---|---|
| `GET /api/health` | Returns `{"status": "ok"}` when the server is up. |
| `GET /api/field` | Field size and end zones (100 m × 37 m, end zones 18 m deep). |
| `POST /api/simulate` | Runs a play. The body has the players, `mode` (`"ai"` or `"user"`), `target_id`, `scheme` (`"man"` or `"cup"`, shown as Zone), `force`, `wind` and `stall_count`. It returns the chosen throw, the outcome, every option and where everyone ends up. |
| `POST /api/plays` | Saves a play (`name` and `data`) and returns it with its new 6-character `id`. |
| `GET /api/plays/{id}` | Loads one saved play, or returns 404. |
| `GET /api/plays` | Lists the 20 newest saved plays, without their setups. |

The full schema is at `/docs` on a running backend.

---

## Project structure

```
ThrowSim/
├── backend/
│   ├── main.py              # FastAPI app and the simulation engine
│   ├── db.py                # database connection and the Play table
│   ├── test_throws.py       # physics tests
│   ├── test_plays.py        # saved-play API and settings tests
│   ├── requirements.txt     # what the app needs
│   └── requirements-dev.txt # plus what the tests need
├── frontend/
│   └── src/
│       ├── App.tsx          # layout, controls and app state
│       ├── api.ts           # calls to the backend
│       ├── components/      # the field, result panel, player inspector, saved plays
│       └── types.ts         # shared types
├── docs/screenshots/        # images for this README
└── run.sh                   # start both servers (macOS / Linux / Git Bash)
```

---

## Known limits

- **Hucks fly flatter than real ones.** The flight model keeps long throws at about 2–3 m peak height; real hucks often go 5–10 m up.
- **One zone.** "Zone" is a cup-based zone; other zones (such as a 1-3-3) aren't modelled.
- **No randomness.** A 60% throw is always caught; a real one fails 4 times in 10. This keeps results repeatable, but it means the outcome follows the catch chance exactly.
- **Free hosting sleeps.** The backend sleeps after about 15 minutes without visits, so the first request after that is slow.
