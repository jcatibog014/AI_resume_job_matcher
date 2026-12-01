# AGENTS.md

This file guides AI coding agents (Claude Code, Codex, Cursor, Copilot and others) working in this repository.

## Overview

**Swak** ("See how well your resume fits the job."; "swak na swak" is Filipino slang for "fits perfectly"), an AI resume and job matcher in Python (Flask). The repo is `AI_resume_job_matcher` and the Python package is `swak`. You add a resume and a job description; Swak reads both into numbered lines, Claude pulls out the skills with a quote for each, and the app matches them and explains the score. The plan is `docs/PLAN.md`.

It is a learning project for **document parsing, structured extraction and explainability**, so those parts stay easy to read: short comments that explain *why*, the official `anthropic` SDK, Pydantic for the answer's shape, checks written by hand, and no extra libraries unless the owner asks for them. Write the README in simple (A1-level) English.

Python 3.13 is at `%LOCALAPPDATA%\Programs\Python\Python313\python.exe`. Use the virtual environment:

- Install: `.venv\Scripts\python -m pip install -r requirements.txt` (create `.venv` with `python -m venv .venv` first if it's missing).
- First time: `.venv\Scripts\flask --app swak upgrade-db` (makes the tables), then `.venv\Scripts\flask --app swak create-owner <username>` (the admin's login). Anyone else signs up on the site, or clicks Try the demo.
- Claude: put `ANTHROPIC_API_KEY=...` in `.env` (git ignores it; copy `.env.example`). Without a key the app runs in **practice mode** (`llm.FakeClaude`), and every page says so.
- Run: `.venv\Scripts\flask --app swak run --debug --port 5017`, then open http://127.0.0.1:5017. (Ports: Swap Meter 5000, Ambon Alert 5001, Ang Gastos! 5002, Sangkap 5003, Gawi 5004, Akda 5005, Hire Wire 5006, Plan-It 5007, ShiroMoto 5008, DFJC 5009, Ticket Tock 5010, Tally Ho! 5011, J: Drive 5012, Right On Cue 5013, Pulse Check 5014, Paper Plane 5015, Sticky Minutes 5016.)
- Test: `.venv\Scripts\python -m pytest`. Every test gets a fresh SQLite file and **never calls Claude or the internet**. Set `TEST_DATABASE_URL` to an **empty** PostgreSQL database to run the same tests there. SQLAlchemy warnings fail the tests (`pytest.ini`).
- Other commands: `set-password <username>`, `purge-demos`.

## Architecture

- **The login cookie is `swak_session`, not Flask's `session`:** browsers keep cookies per host, not per port, so the owner's other Flask apps on 127.0.0.1 would overwrite it (`tests/test_auth.py::test_the_login_cookie_has_its_own_name`).
- **Accounts (`auth.py`), open sign-up:** username + password, and a one-time **recovery code** instead of email (sign-up shows it once; `/forgot` sets a new password with it and gives a new code; Settings can make a new one). A hidden `website` field catches robots. 5 wrong passwords lock the account for 15 minutes; one network may try 30 logins per 15 minutes and make 5 accounts an hour (`limits.py`). `load_user()` checks `session_version` (a password change logs out every other cookie) and a demo's expiry. The **admin** is made from the PC with `create-owner <username>` (`users.is_admin`); `auth.admin_required` answers 404 to everyone else.
- **Demo (`seed.py`, `views/demo.py`):** Try Demo makes a demo user, "Bea Santos", a junior data analyst. Nobody can log in to a demo with a password; demo users start with a random `session_version`; `users` uses `sqlite_autoincrement`, so a deleted demo's id is never handed out again. Demos are deleted after 24 hours (`seed.purge`, on every Try Demo click and by `purge-demos`). At most 20 at once, 10 per network an hour (not with `--debug`). **Every page the demo can open must show an example, so add sample data with every new feature** (`seed.fillers`).
- **Home (`views/home.py`)** and **Settings (`views/settings.py`)** take panels and sections from later modules (`home.panels`, `settings.sections`, `settings.handlers`), so a new part of the app plugs in without editing them.
- **Database:** SQLAlchemy 2.0 ORM (typed `Mapped[...]`), plain (not Flask-SQLAlchemy). `db.py` makes one engine per app and one session per request: `db.session()`; code outside a request (a background thread) uses `db.new_session()` and closes it. SQLite locally (`instance/swak.sqlite`, WAL), PostgreSQL (**Neon**, psycopg 3) when `DATABASE_URL` is set. **Money is in micro-dollars** (an int; `pricing.py`).
- **Migrations: Alembic**, in `swak/migrations/`. `flask --app swak upgrade-db` runs them (with SQLite's foreign keys off during the run, so a table rebuild can't cascade-delete rows); Render runs it before gunicorn.
  - **To change the schema:** edit `models.py`, then `.venv\Scripts\alembic revision --autogenerate -m "what changed" --rev-id 000N`, **read the new file and fix it** (booleans default to `sa.true()` / `sa.false()`, never `sa.text('1')`; a new NOT NULL column needs a `server_default`), and commit it. `tests/test_migrations.py` fails if the models and the migrations disagree.
  - Every foreign key to a parent that is deleted in bulk (`ON DELETE CASCADE` / `SET NULL`) needs an index that STARTS with that column (`test_bulk_deleted_parents_have_an_index_for_each_child`).
- **Every page works without JavaScript.** `app.js` only adds extras. The CSP has no inline scripts or styles, so **never use `style=""` or inline `<script>`** (`tests/test_look.py`).
- Commit messages and PR bodies go through files (`git commit -F`, `gh pr create --body-file`): PowerShell 5.1 breaks quotes in arguments.

## UI rules (the owner's priority is neatness)

- **Look: "Puzzle fit".** A soft cream board with a faint jigsaw outline (`--board`, `--board-line`); skills are puzzle pieces: green **have**, amber **related**, an empty dashed **missing** piece, blue **extra** (`--have`, `--related`, `--missing`, `--extra` and their `-edge` colours); Fredoka for headings and the logo, Nunito for text and for numbers, both self-hosted in `static/fonts/` (Fontsource 5); violet buttons (`--accent`); page titles sit on a short violet tab (`.title-tab`). The logo is a green jigsaw piece with a white tick (`static/icons/logo.svg`, no background). Dark mode (a deep navy board) is defined twice in `style.css` (device setting + the choice in Settings); change both blocks together. `tests/test_look.py` checks both themes for 4.5:1 text (on every piece colour too) and 3:1 control and piece edges.
- **Settings holds the controls, and the menus only navigate.** The theme and Log out are in Settings only; the menu's bottom row (your name) opens Settings.
- **Messages are toasts** (`_toasts.html`, bottom right): `flash(msg)` fades after 6 seconds; `flash(msg, "error")` stays until closed.
- **No decorative emoji.** Icons are the line SVGs in `_icons.html`.
- **Page titles are bare:** `page_head(title)` from `_macros.html`, with no line of text under the title.
- **Title Case** for the menu, page titles, section headings, tabs and empty-state titles. **Sentence case** for everything else: buttons ("Add a job", "Run the match"), labels, hints, messages. The main button of a page is last on the right.
- Controls are the same height (`--control-height`). Sizes in `rem`; the root font steps up at 1600 / 1920 / 2300px. Pages fill wide screens (the owner dislikes empty space beside lists). Tabs are pills that wrap, never a sideways scroll. Phone layouts fit the screen with no sideways scrolling, and filter rows stay on one line.
- The sidebar shows from 56rem up; below that, a top bar with a Menu button.
- **Every PR must keep the README's pictures up to date (the owner's standing rule).** Screenshots live in `docs/screenshots/` and every one is shown in the README. In a PR description, link pictures with a full `raw.githubusercontent.com` address. Write the README in simple (A1-level) English.
