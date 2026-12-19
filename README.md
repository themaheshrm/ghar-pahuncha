# Lit Home

**No friend lost in the fog.**

Friends leaving a winter night party hold their lantern to leave and get a fog-adjusted ETA. If someone doesn't
make it home in time, Lit Home checks in with them gently, and only tells the group if they don't answer.

![Lit Home: four friends heading home through dense fog](docs/screenshots/board-alert-1440.png)

## Live demo

**https://ghar-pahuncha.d223tre9ml2x0r.amplifyapp.com**: live on AWS (Amplify Hosting, with the API on Lambda + API Gateway in ap-south-1, Mumbai).

It also runs locally with SAM CLI + LocalStack.
Judges can run the whole night on their own machine in a few minutes: see [Demo mode](#demo-mode).

## The problem

Every friend group has the same ritual: "reached ghar?" "reached 👍". It works only if the person who left
remembers to text, and someone else stays awake to notice when they don't. On a foggy December night in
North India or a New Year's Eve in Bengaluru, that's exactly when people forget, phones die, and rides take
twice as long. **Lit Home notices for you.**

## How it works

1. **Leave.** Hold your lantern to leave. Your ETA is your normal ride stretched by tonight's fog
   (Open-Meteo visibility at the party: dense fog under 200 m makes a 16 min ride ~30 min).
2. **Nudge.** If you're late beyond a grace period, only you get a gentle check-in: "Fog's thick tonight.
   Sab theek?" Tap **I'm home** or **Stopped, all good**.
3. **Group alert.** No answer for 8 minutes, and your friends see "Check on Meher", with how long ago you
   left, the fog, and your last known status.
4. **Reached.** Your lantern drifts into your house's window. When every window is lit: *Everyone's home.*

Each friend's lantern walks a path across a foggy street from the party to their house, so the whole group
can see the night at a glance.

## The hard part: a real delay, a dead phone, or a chai stop?

A safety app that cries wolf gets muted by the second night, and one that stays quiet when it shouldn't is
worse than nothing. So the escalation is deliberately layered:

- **Grace periods scale with the ride.** You're "late" at your ETA, but nobody is nudged until
  max(5 min, 20% of the fog-adjusted ride) after it. A 40-minute ride in fog is allowed more slack than a 10-minute one.
- **Ask the person first, the group second.** A nudge goes only to you. The group hears about it only after
  8 minutes of silence following that nudge. A nudge can never jump straight to a group alert.
- **Anti-spam.** At most one nudge per member per 8 minutes, and at most one notification per member per
  escalation level, claimed in the same conditional write as the decision, so retries and races can't double-send.
- **The stopped-trip loophole, closed.** "Stopped, all good" pushes your ETA back (by 5 to 120 minutes) and
  resets the ladder. But a stopped trip stays on the checker's list: if you stop and then go silent past the
  new ETA, the ladder starts again. Saying "stopped" once can't mute you forever.
- **A 30-minute hard floor, from the current ETA.** 30 minutes past the ETA that currently stands, with no
  reply since it was set, the group is always alerted. Because it's measured from the current ETA, a chai
  stop that pushed the ETA back doesn't trigger it early, and a stop can't hide you past it either.
- **Hybrid: rules are the floor, the agent makes the judgement calls.** Pure-function rules
  (`backend/src/common/escalation.py`) propose a candidate. Only then is a **Strands agent** (Gemini) asked,
  with tools to read the trip and the group (names, home *areas*, timings; never coordinates or tokens). It
  can choose to wait a bit longer, word the nudge kindly, or point out that a friend lives on the same
  route. Code then enforces the floor on its answer. **The agent can never downgrade a hard-floor alert**
  or skip the nudge. If there's no key, the model errors, or it takes over 8 s, the rules' decision stands.
  Every decision is tagged `agent`, `rules` or `hard-floor` and shown on the board.

## Where AWS fits

| Service | What it does here | Why this service |
|---|---|---|
| **Strands Agents** | The escalation agent: tools, structured `wait / nudge / alert_group` output | A small, model-agnostic agent loop with typed structured output, so the decision is data the safety code can check |
| **AWS Lambda** | One function per API route, plus the checker (and a demo-only `GET /debug/hood` for the "under the hood" panel) | A party app is idle 23 hours a day; pay per request, and each route stays small |
| **Amazon API Gateway** (HTTP API) | The REST API with CORS | The cheapest, lowest-latency way to put Lambda behind HTTPS |
| **Amazon DynamoDB** | Groups, Members, Trips; GSI `ByJoinCode`, GSI `ActiveByStatus`; conditional writes and transactions | Single-digit-ms key lookups. Transactions make the house claim atomic (two friends joining at once never share a house), and conditional writes make sure a member's reply always beats the checker |
| **Amazon EventBridge Scheduler** | Runs the checker every minute | Nobody has to keep a tab open for the safety checks to happen |
| **Amazon SNS** | One topic per party; email with a per-member filter policy | Fan-out with routing built in: one publish reaches exactly the right friends |
| **AWS Amplify Hosting** | Serves the React build (`amplify.yml`) | Git-connected static hosting with HTTPS and a CDN, no servers |

Diagram and request path: [docs/architecture.md](docs/architecture.md).

![Architecture](docs/architecture.png)

## Privacy

- **No live GPS tracking.** Lit Home never knows where you are on the way home. It knows when you left, your
  ETA, and your replies.
- **Home is an area, not an address.** Coordinates are rounded to 2 decimals (~1 km) before they're stored,
  with a label like "Indiranagar". Only the party's rounded location (~11 km cell) is sent to Open-Meteo.
- **Tokens are stored hashed** (SHA-256). There are no accounts; each browser keeps its own member token.
- **Alerts never include a location**, only who, how long since they left, the fog, and the last known status.
- **Email is optional**, used only for nudges and alerts, and confirmed once by the person themselves.

## Notifications

Every nudge and alert from the checker goes through one notifier (`backend/src/common/notify.py`). Each
channel is tried on its own, so a failing channel never blocks the others or the checker.

| Channel | Nudge goes to | Alert goes to |
|---|---|---|
| In-app (the board, always on, the source of truth) | the member | everyone |
| Browser notification (service worker) | the member | everyone else |
| Email via Amazon SNS (if they gave one) | the member | everyone else |

**SNS emails each person once to confirm the subscription; nothing reaches them until they click that
link.** Locally `SNS_ENABLED` is off and the fast runner prints `would email ...` instead. Browser
notifications need the board open in a tab (background is fine); there's no Web Push yet.

## Fog-adjusted ETA

The leave handler asks [Open-Meteo](https://open-meteo.com/) (free, no key) for the hourly visibility at the party:

| Visibility | Level | ETA × |
|---|---|---|
| over 5 km | clear | 1.0 |
| 2 to 5 km | haze | 1.1 |
| 1 to 2 km | mist | 1.25 |
| 500 m to 1 km | fog | 1.4 |
| 200 to 500 m | fog | 1.6 |
| under 200 m | dense | 1.85 |

A reported fog code (WMO 45 or 48) means at least ×1.4. Lookups are cached for 30 minutes. If Open-Meteo is slow
(3 s timeout) or down, the factor is 1.0 and leaving still works.

## Demo mode

Real nights don't always have fog, and real rides take half an hour. Two environment variables fake both,
**for demos and recordings only**. While either is set, the board shows a "Demo mode · fog simulated · time
×20" chip and the fast runner prints `DEMO MODE`.

| Variable | Effect |
|---|---|
| `DEMO_FOG_OVERRIDE` | `clear`, `haze`, `mist`, `fog` or `dense`: use that level instead of real weather |
| `DEMO_TIME_SCALE` | e.g. `20`: every duration (rides, grace, nudge wait, hard floor) is divided by it, so a 25-minute ride takes ~75 s. Shown minutes stay real-world ones |

**The demo video uses both** (`dense`, `×20`), driven by the demo scripts:

```
$env:DEMO_FOG_OVERRIDE="dense"; $env:DEMO_TIME_SCALE="20"; scripts\dev-api-fast.ps1 -Memory
scripts\demo-seed.ps1     # "New Year's Eve at Koramangala": Asha, Kabir, Rohan, Meher; prints a sign-in link each
scripts\demo-run.ps1      # drives the night: all leave, Asha home, Rohan stops for chai,
                          # Kabir nudged then home, Meher silent, group alert, everyone home (~3 min)
```

macOS/Linux: `scripts/demo-seed.sh`, `scripts/demo-run.sh`. Open each friend's link in its own browser
profile or private window (each window keeps one signed-in friend). `demo-run --step` waits for Enter
before each act; `--wait-for-holds` lets you hold-to-leave on camera first. Member tokens are saved to
`backend/.demo-party.json` (gitignored). For the deployed stack, switch modes with one command each
(see [Deploy](#deploy)): `sam deploy --config-env demo` for recording, `sam deploy` to go back.

### Under the hood (for the demo video)

Add `?hood=1` to a board URL (e.g. `/g/<groupId>?hood=1`) and a slim panel beside the street shows, live
from the backend: the checker's last run and what started it (EventBridge Scheduler on AWS, the local loop
here), the last decisions with who made them (**AGENT** via Strands and the model id, **RULES**, or
**SAFETY RULE**) and the route each took, the DynamoDB tables being read with item counts, the fog source
(Open-Meteo or the demo override), and what each notification channel answered (in-app, browser, SNS email).

It reads `GET /debug/hood?groupId=...`, which **only answers in demo mode** (404 otherwise) and returns
nothing secret: no tokens, emails, coordinates or keys. Without `?hood=1` the panel isn't rendered at all.

## Run locally

#### Prerequisites

- Python 3.12+ (Lambda runs 3.12; a newer local Python is fine for the fast runner and tests)
- Node.js 20+
- For the official SAM path: [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
  (Windows: `winget install --id Amazon.SAM-CLI -e`) and Docker
- LocalStack for a persistent local DynamoDB: `docker run -d -p 4566:4566 localstack/localstack`

One-time backend setup:

```
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt     # macOS/Linux: .venv/bin/pip
```

#### Backend, option 1: fast dev runner (day-to-day development)

`backend/local_server.py` serves the real Lambda handlers on http://localhost:3000. Each route builds an
API Gateway-style event and calls the same handler function Lambda runs, so nothing is duplicated.
It starts in about a second, with no build step.

```
scripts\dev-api-fast.ps1            # DynamoDB on LocalStack (DYNAMODB_ENDPOINT, default http://localhost:4566)
scripts\dev-api-fast.ps1 -Memory    # in-memory DynamoDB, no Docker needed (data is lost on restart)
```

macOS/Linux: `scripts/dev-api-fast.sh` (add `--memory` for in-memory). The tables from `template.yaml`
are created in LocalStack if they're missing.

#### Backend, option 2: SAM local (the official AWS path)

Builds inside the Lambda Python 3.12 container, so your local Python version doesn't matter, then runs the
API with `sam local start-api` on http://localhost:3000 against LocalStack. Needs Docker running.

```
scripts\dev-api.ps1                 # macOS/Linux: scripts/dev-api.sh
```

The build command on its own, also for deploying:

```
cd backend
sam validate --lint
sam build --use-container
sam deploy                          # settings in samconfig.toml (stack lit-home, ap-south-1)
```

#### Tests

```
cd backend
.venv\Scripts\python -m pytest     # unit and handler tests (moto, no Docker)
scripts\smoke-test.ps1              # end-to-end over HTTP against whichever API is running on :3000
scripts\smoke-test.ps1 https://<api-id>.execute-api.ap-south-1.amazonaws.com   # or a deployed stack
```

macOS/Linux: `scripts/smoke-test.sh [base-url]`.

#### Frontend

```
cd frontend
npm install
npm run dev          # http://localhost:5173, talks to the API on :3000
```

Set `VITE_API_URL` (see `frontend/.env.example`) to point at a deployed API instead. `/preview` shows the
scene components with fake data.

The escalation scenario (3 friends, decision timeline printed) is `backend/scenario_escalation.py`.

## Configuration

Settings live in `backend/.env` (gitignored); see `backend/.env.example` for every name. The model key is
the only secret:

```
MODEL_PROVIDER=gemini        # or bedrock (uses the Lambda role), anthropic, openai, litellm
MODEL_API_KEY=your-key       # for a deployed stack: the NoEcho ModelApiKey parameter, given to the checker only
```

Without a key the rules decide on their own, with template messages.

## Deploy

`backend/samconfig.toml` holds the stack settings (stack `lit-home`, region `ap-south-1`) and two
environments. It has no secrets.

1. **Backend, first deploy.** Pass the Gemini key once, as the NoEcho `ModelApiKey` parameter, from
   `backend/.env` (it never goes into samconfig.toml or git):
   ```
   cd backend
   sam build
   sam deploy --parameter-overrides ModelProvider=gemini AgentTimeoutS=25 ModelApiKey=<key from .env>
   ```
   Later deploys keep the key: SAM reuses the previous value of any parameter it isn't given.
2. **Normal or demo mode:**
   ```
   sam deploy                      # normal: real weather, real ride times
   sam deploy --config-env demo    # demo: dense fog, trips x20 faster, "under the hood" panel on
   ```
   Set `AllowedOrigin` and `AppUrl` in both environments of samconfig.toml to the frontend URL.
3. **Frontend:** in the Amplify console, connect the repo. `amplify.yml` builds `frontend/`. Set
   `VITE_API_URL` to the stack's `ApiUrl` output, and add a rewrite of
   `</^[^.]+$|\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json|webp)$)([^.]+$)/>` to
   `/index.html` (200) so `/g/<groupId>` survives a refresh.
4. Run `scripts/smoke-test.sh <ApiUrl>` against it.

Dependencies are built once into a shared Lambda layer (`backend/layer/requirements.txt`); the functions
hold only the app code.

## Known limits and next steps

- **Web Push for closed tabs.** Browser notifications currently come from the open board's polling (background
  tabs are fine, closed tabs aren't). Web Push with VAPID keys would reach a closed browser.
- **Cognito auth.** Today a member is a random token in localStorage, which is simple and private but tied to
  one browser. Cognito (or passkeys) would let you rejoin from another device.
- **Real route data.** The base ride time is straight-line distance times a road factor, at a fixed city speed. A routing API (e.g.
  Amazon Location Service) would give real road times, and traffic on top of fog.
- SMS or WhatsApp alerts, since many people won't confirm an email at 1 a.m.
- SNS email delivery is deployed but needs each friend to confirm the subscription email before alerts reach them.

## Screenshots

All in [docs/screenshots](docs/screenshots), at 390 px (phone) and 1440 px (desktop), taken from a demo run.

| | Phone (390) | Desktop (1440) |
|---|---|---|
| Home: opening shot | [landing-390](docs/screenshots/landing-390.png) | [landing-1440](docs/screenshots/landing-1440.png) |
| Home: the whole scroll story, frame by frame | [home-story-390](docs/screenshots/home-story-390.jpg) | [home-story-1440](docs/screenshots/home-story-1440.jpg) |
| Join | [join-390](docs/screenshots/join-390.png) | [join-1440](docs/screenshots/join-1440.png) |
| Before leaving | [board-before-leaving-390](docs/screenshots/board-before-leaving-390.png) | [board-before-leaving-1440](docs/screenshots/board-before-leaving-1440.png) |
| On the way, Rohan stopped | [board-travelling-390](docs/screenshots/board-travelling-390.png) | [board-travelling-1440](docs/screenshots/board-travelling-1440.png) |
| Nudge | [board-nudge-390](docs/screenshots/board-nudge-390.png) (Kabir's phone) | [board-nudge-note-1440](docs/screenshots/board-nudge-note-1440.png) (the reason on his lantern) |
| Group alert | [board-alert-390](docs/screenshots/board-alert-390.png), [board-alerted-me-390](docs/screenshots/board-alerted-me-390.png) (Meher's view) | [board-alert-1440](docs/screenshots/board-alert-1440.png) |
| Everyone's home | [everyone-home-390](docs/screenshots/everyone-home-390.png) | [everyone-home-1440](docs/screenshots/everyone-home-1440.png) |
| Under the hood (`?hood=1`) | [hood-390](docs/screenshots/hood-390.png) | [hood-1440](docs/screenshots/hood-1440.png) |

<p>
  <img src="docs/screenshots/board-nudge-390.png" width="260" alt="Kabir's phone: Lit Home is checking in">
  <img src="docs/screenshots/board-alerted-me-390.png" width="260" alt="Meher's phone: your friends were told">
  <img src="docs/screenshots/everyone-home-390.png" width="260" alt="Everyone's home">
</p>

## Repository layout

```
backend/    AWS SAM: Lambda handlers, shared code (rules, fog, notifier), Strands agent, tests, demo.py
frontend/   React 19 + Vite + TypeScript + Tailwind; the fog scene; service worker for notifications
docs/       architecture, writeup, demo video script, screenshots
scripts/    dev runners, smoke test, demo seed and run (PowerShell + bash)
```
