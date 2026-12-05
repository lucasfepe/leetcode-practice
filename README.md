# LeetCode practice + coach

A web app for practising LeetCode problems in Python. The **coach** helps a
learner turn a problem into a plain-English plan first, then translate the plan
into Python without errors. It never gives solution code unless the learner
explicitly asks for it.

It runs as one hosted site with many learners. The admin creates each account
(username + email) and gets a one-time link to send. The learner opens the link
and picks their own password. Every learner's files, chats, checks and progress
are their own.

## How it works

- **Backend:** FastAPI (Python). Data in Postgres ([Neon](https://neon.tech)) when
  `DATABASE_URL` is set, otherwise SQLite at `data/local.db` (for development).
- **Frontend:** React + TypeScript (Vite), with a CodeMirror editor.
- **Running code:** "Check my file" runs the learner's Python **in their browser**
  with [Pyodide](https://pyodide.org) (Python compiled to WebAssembly), in a Web
  Worker that is stopped after `RUN_TIMEOUT` seconds. The app serves the Pyodide
  files itself. Learners' code never runs on the server, so it can't read the
  server's secrets.
- **Coach:** the Anthropic API, using the site's `ANTHROPIC_API_KEY`. Every learner
  can use it, up to `COACH_DAILY_LIMIT` requests a day each.
- **Hosting:** Render's free plan, from the `Dockerfile`, set up by `render.yaml`.

## Deploying to Render + Neon (free)

You need a GitHub account (the repo), a [Neon](https://neon.tech) account and a
[Render](https://render.com) account, all on their free plans.

1. **Database.** In Neon, create a project. Copy its connection string
   (`postgresql://…?sslmode=require`).
2. **Web service.** In Render: **New → Blueprint**, pick this repo. Render reads
   `render.yaml` and asks for:
   - `DATABASE_URL`: the Neon connection string;
   - `ANTHROPIC_API_KEY`: your key from
     [console.anthropic.com → API Keys](https://console.anthropic.com/settings/keys).

   It builds the Docker image and gives you a URL like
   `https://leetcode-coach.onrender.com`. The app creates its tables on first start.
3. **Your admin account.** On your own computer, in the repo folder, with the
   Neon connection string in `DATABASE_URL` (PowerShell shown):

   ```powershell
   $env:DATABASE_URL = "postgresql://...?sslmode=require"
   .venv\Scripts\python -m app.manage create-user --admin --username YOU --email YOU@EXAMPLE.COM --site https://leetcode-coach.onrender.com
   ```

   It prints a set-password link. Open it, pick a password, and you're signed in.
4. **Bring your old progress over (once).** Still with `DATABASE_URL` set:

   ```powershell
   .venv\Scripts\python -m app.migrate_legacy --username YOU
   ```

   It copies `data/coach.db` (chats, stages, slips, checks, quizzes, settings, the
   problem cache) and the matching `problems/*.py` files into your account. It only
   reads the old files, and it refuses to run twice.
5. **Add learners.** Sign in, open **Accounts**, enter a username and email, and
   click **Create account**. Copy the link it shows and send it to them. It works
   once and expires after `INVITE_DAYS` (7) days. If they lose it or forget their
   password, click **New invite link** / **Password reset link** for a fresh one
   (the old one stops working). **Disable** signs them out and blocks sign-in.

Every push to `master` redeploys. The free plan sleeps after about 15 minutes with
no visits, so the first visit after that takes 30–60 seconds.

To run the same admin commands from your computer later: `python -m app.manage
list-users`, `python -m app.manage invite --username NAME --site URL`.

## Settings

Set these in Render's **Environment** tab (or in `.env` locally, see `.env.example`).

| Variable | Default | |
| --- | --- | --- |
| `DATABASE_URL` | (none: SQLite `data/local.db`) | Postgres connection string |
| `ANTHROPIC_API_KEY` | (none) | required for the coach |
| `COACH_MODEL` | `claude-sonnet-5-5` | any Claude model ID |
| `COACH_DAILY_LIMIT` | `200` | coach requests per learner per UTC day; `0` = no limit |
| `RUN_TIMEOUT` | `10` | seconds before "Check my file" stops the code |
| `SESSION_DAYS` | `30` | how long a sign-in lasts |
| `INVITE_DAYS` | `7` | how long a set-password link works |
| `COOKIE_SECURE` | on when `RENDER` is set | sign-in cookie only over HTTPS |

With the default model, the app turns on Anthropic's server-side refusal fallback
(`fallbacks: "default"`, beta). If the model declines a message, the API retries
it on a fallback model inside the same request.

## Security notes

- Passwords are hashed with scrypt. Sign-in sessions and set-password links are
  random tokens; the database stores only their SHA-256, so a database copy can't
  be used to sign in.
- The session cookie is HttpOnly, SameSite=Lax and (on Render) Secure. Requests
  that change data must also carry an `X-Requested-With: coach` header, which a
  cross-site form can't send.
- After 10 failed sign-ins in 15 minutes for one account (by username or email),
  sign-in to that account pauses for 15 minutes. The count is kept in memory, so
  a restart clears it.
- Learners can only read and change their own data. A problem pasted by hand
  belongs to the learner who pasted it.
- Never put `DATABASE_URL` or `ANTHROPIC_API_KEY` in the repo. `.env` is ignored by Git.
- `data/coach.db` and `problems/` hold the original single-user history (chats and
  solutions). They're only used by `app.migrate_legacy`. Anyone who can read the
  repo can read them, so make the repo private, or delete them once you've migrated.

## Local development

You need **Python 3.10+** and **Node.js 16+**.

- **Windows:** `powershell -ExecutionPolicy Bypass -File .\start.ps1`
- **macOS / Linux:** `./start.sh`

The start script pulls, installs what changed, builds the UI and starts the app at
`http://127.0.0.1:8765`, using SQLite at `data/local.db` (not committed). Create
an account the first time:

```bash
.venv/Scripts/python -m app.manage create-user --admin --username me --email me@example.com --site http://127.0.0.1:8765   # Windows
.venv/bin/python -m app.manage create-user --admin --username me --email me@example.com --site http://127.0.0.1:8765       # macOS/Linux
```

```bash
# backend tests (no network needed)
.venv/Scripts/python -m pytest      # Windows
.venv/bin/python -m pytest          # macOS/Linux

# the same tests against Postgres (the database's tables are dropped first!)
TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres .venv/bin/python -m pytest

# UI with hot reload (needs the app running on 8765 for /api)
cd frontend && npm run dev

# the production image
docker build -t leetcode-coach . && docker run -p 10000:10000 -e DATABASE_URL=... leetcode-coach
```

## Features

- **Find problems**:
  - browse free problems by difficulty and topic;
  - fetch one by URL, slug or number;
  - get a suggested next problem, from topics you've practised less and the patterns you've listed as known.

  Problems come from LeetCode's public GraphQL endpoint and are cached in the
  database (shared by all learners). Paid-only problems are skipped. If LeetCode
  can't be reached, the app uses the cached list, and you can paste a problem in by hand.
- **Practice file**, one per learner per problem, named like `0080_remove_duplicates_ii.py`
  (zero-padded LeetCode number + snake_case name; `custom_` for problems not from LeetCode):
  - built from `_template.py`;
  - the statement goes in the docstring, followed by an empty *Plain-English plan:* section and empty *Time:* / *Space:* lines;
  - the method stub contains only `pass`;
  - the examples become `assert`s, checking both the return value and the in-place array (`nums[:k]`). Linked-list and tree problems get TODO comments instead.

  It opens in the editor (Code tab), saves itself as you type (Ctrl+S saves now),
  and **Download .py** gives you a copy.
- **Coaching chat** (`claude-sonnet-5-5` by default). It works in six stages:
  1. solve the first example by hand;
  2. name each thing you're tracking;
  3. write the plain-English plan;
  4. translate English to Python;
  5. write the code;
  6. review.

  The current stage is highlighted, and you can click a stage to move. Ask for
  *multiple choice* to get a clickable quiz. The coach sees your file whenever it
  has changed since its last look.
- **Check my file**:
  - runs the file in your browser, with a 10 s timeout;
  - shows each assert as passed or failed, with actual vs expected values;
  - points out common slips, such as Java syntax, `i + 1` past the end or a missing `return`;
  - sends the code and results to the coach for a review. The review traces your code but doesn't fix it.
- **Progress**: problems solved by topic, your most frequent slips, attempts, dates and the pattern used.
- **Accounts** (admins): create learners, make set-password links, disable accounts.

```
app/                FastAPI backend
  main.py           routes (/api/...), serves frontend/dist
  auth.py           accounts, invite links, sessions, password hashing
  db.py             schema; Postgres or SQLite
  manage.py         command-line account admin
  migrate_legacy.py copies data/coach.db + problems/ into an account
  coach.py          system prompt, stages, tools, Anthropic API calls
  leetcode.py       GraphQL client + HTML-to-text parsing
  generator.py      builds the practice file
  _harness.py       runs a practice file assert by assert (in the browser, via Pyodide)
  runner.py         turns the harness's events into a check result
  slips.py          static checks for common slips
  suggest.py        next-problem scoring
frontend/           React + TypeScript (Vite)
  src/pyWorker.ts   Web Worker that runs Pyodide
  src/pyRunner.ts   starts workers, enforces the timeout
Dockerfile          production image (UI build + Python app)
render.yaml         Render Blueprint
tests/              pytest
```
