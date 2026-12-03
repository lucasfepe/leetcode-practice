# LeetCode practice + coach

One file per problem in `problems/`, named like `0080_remove_duplicates_ii.py`
(zero-padded LeetCode number + snake_case name). Use `custom_` instead of a
number for problems that aren't from LeetCode.

The **coach** is a local web app that helps me turn a problem into a
plain-English plan first, then translate the plan into Python without errors.
It never gives me solution code unless I explicitly ask for it.

It runs only on this machine (`http://127.0.0.1:8765`). Nothing is deployed.

## Workflow

1. Find a problem in the app (or copy `_template.py` into `problems/` by hand).
2. Write the **plain-English plan** in the docstring first (plus Time/Space).
3. Then write the code.
4. Run the file: `python problems/<file>.py`. It should print `All tests passed`.
   In the app, **Check my file** does the same, then asks the coach for a review.

## Setting up a new computer

You need **Git**, **Python 3.10+**, **Node.js 16+** (only to build the UI) and
**VS Code** with the `code` command on your PATH.
On macOS: in VS Code, run *Shell Command: Install 'code' command in PATH*.

```bash
git clone <your private repo URL> leetcode-practice
cd leetcode-practice
```

Then start it:

- **Windows:** `powershell -ExecutionPolicy Bypass -File .\start.ps1`
- **macOS / Linux:** `./start.sh` (the first time, run `chmod +x start.sh` if needed)

The first run creates `.env` from `.env.example`. Put your Anthropic API key in
it (`ANTHROPIC_API_KEY=...`) and start again. Without a key the app still works,
but the coach chat is off.

Each start script:

1. runs `git pull --ff-only`;
2. creates `.venv` and installs Python packages, but only when `requirements.txt` changed;
3. installs frontend packages and builds the UI, but only when the frontend changed;
4. starts the app and opens it in your browser. If the app is already running, it just opens the browser.

npm's download cache goes in the repo's `.cache/npm` folder, which is ignored by Git.
If you set `NPM_CONFIG_CACHE`, npm uses that instead.

## Syncing between computers

All data lives inside the repo, so a `git pull` brings everything:

| What | Where |
| --- | --- |
| Practice files | `problems/*.py` |
| Progress, chat history, quizzes, slips, check results, cached problems | `data/coach.db` (SQLite) |

When you finish a session, **stop the app (Ctrl+C)**, then commit and push:

```bash
git add -A
git commit -m "Practice"
git push
```

`coach.db` is a binary file, so Git can't merge it. **Always push before
switching computers, and pull before practising.** The start scripts pull for
you. If you practised on two computers without syncing, `git pull` stops with a
conflict on `data/coach.db`. To keep one side:

- `git checkout --theirs data/coach.db` keeps the other computer's copy.
- `git checkout --ours data/coach.db` keeps this computer's copy.

Then run `git add data/coach.db` and `git commit`. Your `problems/*.py` files merge normally.

`.env` (your API key) is in `.gitignore` and is never committed.

## Features

- **Find problems**:
  - browse free problems by difficulty and topic;
  - fetch one by URL, slug or number;
  - get a suggested next problem, from topics you've practised less and the patterns you've listed as known.

  Problems come from LeetCode's public GraphQL endpoint and are cached in
  `coach.db`. Paid-only problems are skipped. If LeetCode can't be reached, the
  app uses the cached list, and you can paste a problem in by hand.
- **Practice file**:
  - created at `problems/<NNNN>_<name>.py` from `_template.py`;
  - the statement goes in the docstring, followed by an empty *Plain-English plan:* section and empty *Time:* / *Space:* lines;
  - the method stub contains only `pass`;
  - the examples become `assert`s, checking both the return value and the in-place array (`nums[:k]`). Linked-list and tree problems get TODO comments instead.

  The file opens in VS Code. An existing file is never overwritten.
- **Coaching chat** through the Anthropic API (`claude-sonnet-5-5` by default). It works in six stages:
  1. solve the first example by hand;
  2. name each thing you're tracking;
  3. write the plain-English plan;
  4. translate English to Python;
  5. write the code;
  6. review.

  The current stage is highlighted, and you can click a stage to move. Ask for
  *multiple choice* to get a clickable quiz.
- **Check my file**:
  - runs the file in a subprocess with a 10 s timeout. Only `.py` files inside `problems/` can be run;
  - shows each assert as passed or failed, with actual vs expected values;
  - points out common slips, such as Java syntax, `i + 1` past the end or a missing `return`;
  - sends the code and results to the coach for a review. The review traces your code but doesn't fix it.
- **Progress**: problems solved by topic, your most frequent slips, attempts, dates and the pattern used.

## Settings (`.env`)

| Variable | Default | |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | (none) | required for the coach |
| `COACH_MODEL` | `claude-sonnet-5-5` | any Claude model ID |
| `PORT` | `8765` | |
| `RUN_TIMEOUT` | `10` | seconds before "Check my file" stops your code |

With the default model, the app turns on Anthropic's server-side refusal fallback
(`fallbacks: "default"`, beta). If the model declines a message, the API retries
it on a fallback model inside the same request.

## Development

```bash
# backend tests (LeetCode fetcher, file generator, runner, coach plumbing; no network needed)
.venv/Scripts/python -m pytest      # Windows
.venv/bin/python -m pytest          # macOS/Linux

# UI with hot reload (needs the app running on 8765 for /api)
cd frontend && npm run dev
```

To try the app on throwaway data, set `COACH_DB`, `COACH_PROBLEMS_DIR` and
`COACH_NO_VSCODE=1` before starting uvicorn.

```
app/            FastAPI backend
  main.py       routes (/api/...) and serves frontend/dist
  leetcode.py   GraphQL client + HTML-to-text parsing
  generator.py  builds the practice file, opens VS Code
  runner.py     runs a problems/ file in a subprocess (+ _harness.py)
  coach.py      system prompt, stages, tools, Anthropic API calls
  slips.py      static checks for common slips
  suggest.py    next-problem scoring
  db.py         SQLite schema and helpers
frontend/       React + TypeScript (Vite 4, works on Node 16+)
data/coach.db   all app data (committed)
problems/       practice files (committed)
tests/          pytest
```
