# <img src="resources/favicon.png" alt="Hevy Fatigue icon" width="18" height="18"> Hevy Fatigue

A self-hosted training app for strength athletes who use the [Hevy](https://hevy.com) workout logger. It tracks
fatigue from your daily check-ins and your training, logs workouts, and has an optional AI coach.

> Requires a Hevy PRO subscription for API access.

## Contents

- [Philosophy](#philosophy)
- [How it fits together](#how-it-fits-together)
- [Getting started](#getting-started)
- [FAQ](#faq)
- [How the numbers work](#how-the-numbers-work)
- [Exercise mappings](#exercise-mappings)
- [Exercise pictures](#exercise-pictures)
- [For developers](#for-developers)

## Philosophy

Most readiness tools treat fatigue as something a device measures: heart-rate variability, sleep scores, a recovery number from a watch. This app treats fatigue as something you report and your training shows.

- **What you feel.** Check-ins cover tiredness, stress, soreness, joints and, before lifting, motivation.
- **What the bar told you.** Every set can record the RPE you were aiming for and the RPE you actually hit, and the gap between the two carries the signal.
- **What you did.** Training stress comes from your own logged sets, measured against your own history.

There are no wearables, connected devices or watch scores. That's deliberate. Self-reported measures follow changes in training load more reliably than common objective measures such as heart rate and blood markers (Saw, Main & Gastin, *British Journal of Sports Medicine*, 2016). RPE-based training works the same way: effort is judged by how the bar feels that day, not by a fixed number.

There's a practical reason too. A watch score can override what a lifter feels ("my watch says I'm recovered, so I must be"). This app does the opposite: it asks you how you feel and expects you to act on the answer. The coach follows trends, not single readings. Unless a joint complaint is severe, it only changes the plan after it keeps coming up over several sessions, so one bad day doesn't overturn a program.

## How it fits together

There are three parts. Check-ins and logging work without the coach.

### 1. Daily check-in

Tap **Check in** on the Dashboard and rate tiredness, fatigue/stress, upper and lower joints, and soreness by
movement pattern, each from 0 (fine) to 4 (worst). The app syncs with Hevy, then updates your scores:

- **Readiness** shows a fatigue score out of 20 (higher means more fatigued), built mostly from your answers and
  partly from recent training.
- **Pattern stress** shows load, soreness and trend for Knee, Hip, Push, Pull and Arms.
- **Joint advisories** appear separately when a joint rating warrants one. Joint answers don't change the fatigue score.

Past check-ins are under **Check-in History**.

### 2. Logging a workout

**Log Workout** is the gym screen. Start an empty workout, or a day from a **microcycle** (one round of your
training days, done at your own pace, not tied to the calendar). You can build microcycles on the Microcycles page.

Before your working sets, a short check-in asks about soreness and motivation. Then log weight, reps and RPE for
each set, with target and performed RPE kept apart. The screen also has rest timers, a plate loader, your
previous performance and suggested loads. When you finish, you can rate the whole session (Session RPE).

Workouts are saved on your server first. A copy is then sent to Hevy if you have turned that on (see the
[FAQ](#why-arent-my-workouts-showing-up-in-hevy)). Workouts you log in Hevy itself are imported by syncing.

Other training pages: **Progress** (bodyweight, estimated max, strength score), **Stress** (training stress per
movement) and **RPE Charts**.

### 3. AI Coach (optional)

The coach uses your own API key with OpenRouter, OpenAI, Anthropic, Google Gemini and others, or any server that
speaks the OpenAI chat format, including one on your own network. Set it up under **Settings → AI Settings**.
Your training data is sent to the provider you choose.

With a provider set up, the coach can:

- give a short daily recommendation on the Readiness card after you check in;
- review a finished microcycle and suggest the next one;
- review your training and answer questions on the **AI Coach** page.

It only suggests. Your plan changes when you accept a suggestion, or when you edit it yourself. You can tell it
which equipment you have on the AI Coach page.

## Getting started

You need a Hevy PRO account, an API key from `hevy.com → Settings → Developer`, and either Docker (recommended)
or Python 3.12+.

### Docker

```bash
git clone https://github.com/bross84/hevy-fatigue.git
cd hevy-fatigue
docker compose up -d
```

Open `http://localhost:8125`. From another device, use your server's address in place of `localhost`.

Your data is kept in two Docker volumes, so it survives updates and rebuilds:

| Volume | Holds |
| --- | --- |
| `hevy-data` | Check-ins, imported history, settings, your encrypted keys and the key file that unlocks them |
| `training-data` | Workouts, microcycles and everything else from the training pages |

Before you start, you may want to change `TZ=America/New_York` in `docker-compose.yml` to your own time zone.

### First run

1. Open **Settings**, paste your Hevy API key and save it. It is stored encrypted on your server.
2. Under **Hevy Sync**, run a sync to import your history.
3. Check in from the **Dashboard**.
4. Optionally, set up the AI Coach under **Settings → AI Settings**.

Recommendations need some history first: three complete check-ins in a row, and at least three training days
spread over 28 days or more. Until then the app says **Continue Training as Normal** and tells you why.

### Updating

```bash
git pull
docker compose pull
docker compose up -d
```

### Run without Docker

```bash
git clone https://github.com/bross84/hevy-fatigue.git
cd hevy-fatigue
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

Choose where the key that protects your saved API keys lives, somewhere outside the project folder:

```bash
# macOS / Linux
export FERNET_KEY_PATH="$HOME/.hevy-fatigue/app.key"
# Windows PowerShell
$env:FERNET_KEY_PATH = "$env:USERPROFILE\.hevy-fatigue\app.key"
```

Then start the app and open `http://localhost:8000`:

```bash
uvicorn main:app
```

Instead of saving the Hevy key in Settings, you can supply it with `HEVY_API_KEY_FILE` or `HEVY_API_KEY`
(a `.env` file is read if present). `python importer.py` runs a one-off import without the web page.

## FAQ

### Why aren't my workouts showing up in Hevy?

Sending workouts to Hevy is off until you allow it. With Docker, create a file named `.env` next to
`docker-compose.yml` containing `HEVY_WRITES_ENABLED=1`, then run `docker compose up -d`. Also check that
**Settings → Hevy backup** is **On**.

### Do I lose a workout if Hevy is down?

No. It is saved on your server first and the Hevy copy is retried later. If the app can't tell whether Hevy
received a workout, it asks you instead of sending it again and risking a duplicate.

### If I delete a workout here, is it deleted in Hevy?

No. Hevy's API can't delete workouts, so remove that copy in Hevy yourself. A workout deleted here is kept hidden
and can be restored.

### Why does it say "Continue Training as Normal"?

There isn't enough to go on: today's check-in is missing or incomplete, there isn't enough training history yet,
or you are returning after more than seven days without a check-in. It means follow your existing plan.

### Is there a login?

No. The app is built for one person and has no accounts or password. Anyone who can reach it can see and change
your data, so don't expose it to the internet on its own. Keep it on your home network, or put it behind a VPN or
an authenticating proxy.

### How do I use it on my phone?

Open the address in your phone's browser and add it to your Home Screen.

### How do I back it up?

Stop the app, copy both data folders out of the container, and start it again:

```bash
docker compose stop
docker compose cp hevy-fatigue:/data ./backup-data
docker compose cp hevy-fatigue:/training-data ./backup-training
docker compose start
```

Keep the backup private: it contains your training data, your encrypted API keys and the key that unlocks them.

### Do I need the AI Coach?

No. Check-ins, scores, logging and charts work without it.

## How the numbers work

The app's **Docs** page (in the menu) has more on the methods and references.

### Daily fatigue and recommendation

The raw score combines 80% subjective fatigue and 20% objective load. Objective load compares tonnage from the
seven completed days before a check-in with the 180-day weekly baseline. Same-day and future workouts are excluded.

When fatigue worsens, it takes effect immediately. When it improves, the fatigue trend retains 65% of its previous
value and incorporates 35% of today's raw score. The five recommendations, by trend score out of 20:

| Fatigue trend | Recommendation |
| --- | --- |
| 6 or below | Large Increase |
| above 6 to 8 | Increase |
| above 8 to 13 | Continue |
| above 13 to 14 | Decrease |
| above 14 | Large Decrease |

A move to an easier band needs two consecutive check-ins at least 0.5 points below the threshold, and advances one
level at a time.

Initial monitoring, and returns after more than seven days without valid data, need three consecutive complete
check-ins. Shorter gaps show the fallback on missing days and break increase confirmation, but keep established
fatigue memory. Workouts logged during a monitoring break stay in the load baseline. The initial workout minimum
is three training dates with at least 28 days since the oldest within the 180-day window. These are provisional
product rules, not validated recovery timelines.

### Training stress

Two stress signals are calculated from your logged sets:

- **Intensity Load:** heavier, higher-effort work drives this up faster.
- **Volume Load:** total work accumulated across sets and reps.

Both come from an RPE table and your logged reps, not from set counting. Warm-up sets, and exercises marked
"Exclude from stress calculations", are left out.

### Pattern stress

The card shows three separate signals for Knee, Hip, Push, Pull and Arms:

- **Load:** recent training stress (7-day and 42-day weighted averages, shown as `ATL / (2 × CTL)`, capped at 1),
  so leftover load stays visible on rest days. Today's workouts count from the following morning.
- **Soreness:** your actual 0–4 rating (None, Mild, Moderate, Significant, Severe), without smoothing.
- **Trend:** the higher of load and soreness, rising immediately and recovering gradually (35% current signal, 65%
  previous trend).

A missing rating is unknown, not zero. Trend needs three consecutive observations at startup or after gaps over
seven days, plus at least three training dates for that pattern with 28 days since the oldest in the prior 180
days. These are descriptive, provisional settings, not measured recovery rates.

## Exercise mappings

Each exercise is split across five movement patterns: Knee (also labelled Quad), Hip, Push, Pull and Arms. The app
classifies them automatically, and you can review and edit them on the **Patterns** page.

- Custom splits affect the pattern readings only; they don't change the daily fatigue score directly.
- Excluding an exercise from stress calculations removes it from stress totals entirely.

## Exercise pictures

You can give any exercise your own pictures. On the **Exercises** page every exercise has a thumbnail. Click it and add a
**finish** picture (the hard position, such as the bottom of a squat) and, if you like, a **start** picture. It saves by
itself as soon as there is a finish picture. To add many at once, or for an exercise you haven't logged yet, use
**Settings → Add pictures**.
The finish picture is the thumbnail, and shows on the exercise's tile in Log. Both fade back and forth under its **Info** button.

Pictures that come with the app show without any upload, and your own upload replaces one. To make ones
that match each other, use the prompts below in Gemini or any image
generator that accepts reference images. For the pose reference, pause a YouTube video of the lift and take a
screenshot of each position, or take a quick photo of yourself. The prompts use it only for the body position, so the
person and scene don't carry over.

**1. Finish picture.** Attach your screenshot or photo of the finish position, fill in the brackets and send:

```text
Use the attached image only as a reference for body position and equipment setup. Create a new illustration, not a
cartoon version of it, and don't copy the person, clothes or background.

Exercise: [name, for example "safety bar squat"], shown at the [position, for example "bottom of the squat"].

Style: clean modern cartoon illustration, bold dark outlines, flat colors with soft simple shading.
Character: an athletic man with short dark hair and a short beard, black long-sleeve top, black shorts, white socks
and white sneakers.
Background: one plain flat light gray (#DBDBDB), with only a soft shadow under the feet or equipment. No gym, walls,
floor lines or other objects.
Framing: square image, three-quarter view from the front, whole body and all equipment in frame, some space above
the head.
No text, logos or brand marks anywhere.
```

**2. Start picture.** In the same chat, attach the picture it just made and your screenshot or photo of the start position:

```text
The first image is the finished illustration. Keep its character, clothes, equipment, camera angle, framing, size,
background and art style exactly.
The second image is only a reference for body position. Don't copy its person, clothes or background.
Redraw the first illustration in the second image's position: [describe it, for example "standing fully upright,
legs straight, bar higher"]. Keep whatever doesn't move in the lift in exactly the same place and at the same size.
The body and the weight should move as far as they do in the reference.
```

Before saving, flip between the two. If the feet or bench jump, or the weight barely moves, tell the generator what is
wrong and have it redo that one picture. A hold or stretch only needs the finish picture. Change the character line if
you want someone else, and keep it the same across exercises for a matching set.

## For developers

| Layer | Technology |
| --- | --- |
| Backend | Python, FastAPI (SQLAlchemy for monitoring, sqlite3 for logging) |
| Database | SQLite, two separate files |
| Frontend | Vanilla HTML, CSS, JS, Chart.js |
| Deployment | Docker / Docker Compose |

Run the tests:

```bash
python -m pip install -r requirements-dev.txt
python -X utf8 -m unittest discover -s tests
python -X utf8 -m unittest discover -s training/tests -t .
node tests/test_recommendation_ui.cjs
```

Tests use temporary databases and never sync with Hevy. `python -m uvicorn tools.preview_app:app` runs a
disposable preview with a mocked Hevy.

Further reading: [training integration](docs/training-integration.md), [release and rollback](docs/release-and-rollback.md)
and the maintainer's [production deployment file](deploy/README.md).

## Acknowledgements

The project is heavily inspired by Mike Tuchscherer's RTS / TRAC ideas and broader RPE-based autoregulation concepts.

This app is not an RTS product and does not claim to reproduce TRAC exactly.
