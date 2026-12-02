# Plan: AI Resume and Job Matcher ("Swak")

## Context

The user wants an AI Resume and Job Matcher. It compares a resume with a job description and explains which skills overlap and which are missing. The skills to practise are **document parsing, structured extraction and explainability**. Repo: `github.com/jcatibog014/AI_resume_job_matcher` (it only has a README). It is cloned to `C:\Users\USER\Documents\Workspace\AI_resume_job_matcher`.

They asked whether it can use LinkedIn or JobStreet through an API. Neither offers a public job-search API (LinkedIn's is for partners only and its terms forbid scraping; SEEK/JobStreet's API is for employers). So, as the user chose, jobs come in four other ways: a "Send to Swak" bookmark button, import from a job link, free job APIs (Jooble, Remotive), and Swak's own JSON API.

**The user's choices:** all four job sources; **open sign-up with limits** (plus a per-visitor Try Demo); all four extras (Close the Gaps, One Resume Many Jobs, Proof & Review, Quality Lab); the **Puzzle fit** look.

**Proposed name: "Swak"** (Filipino slang, "swak na swak" = fits perfectly). Tagline: "See how well your resume fits the job." Package `swak`, local port **5017**, cookie `swak_session`. The user can rename it when they approve.

## Stack (same as Sticky Minutes, so most of the plumbing is ported)

Flask, SQLAlchemy 2.0 + Alembic, SQLite locally / Neon live, Render, pytest. Claude **Opus 5.5** through the `anthropic` SDK, with Pydantic for the answer's shape and `FakeClaude` for tests, the demo and practice mode (no key). New libraries: `pypdf` (reads PDF resumes), plus `requests` + `beautifulsoup4` (as in Hire Wire, for job links). `python-docx` is already used in Sticky Minutes.

Ported (copied and renamed, not imported):
- `AI_meeting_summarizer/stickyminutes/`: `llm.py` (Claude/FakeClaude, `check_stop`, error mapping, fallbacks="default", `count_tokens`), `schema.py` pattern (`transform_schema` + own Pydantic validation, `Problem(layer, path, message)`), `summarize.py` loop (ask → validate → grounding checks → repair turn, max 3 tries, background thread, status polling), `budget.py`, `pricing.py`, `limits.py`, `db.py`, `tokens.py`, `evals.py`/`lab.py` (Quality Lab), `docs/take_screenshots.py`, `docs/make_icons.py`, and tests `test_look.py`, `test_migrations.py`, `test_readme.py`, `test_demo.py`.
- `job_application_tracker/hirewire/`: `auth.py` sign-up with a **recovery code** (no email), 5-wrong-password lockout; `quick_add.py` SSRF-safe fetch (`check_address`, `fetch`, `find_posting`, `read_posting`).

## How a match works (the three lessons)

1. **Document parsing (`parsing.py`), hand-written and easy to read.** PDF (pypdf), DOCX, TXT and pasted text become numbered `Line(n, section, text)` rows that never change once saved. It joins words broken by hyphens, removes repeated page headers and footers, and turns bullets into separate lines. Headings ("Experience", "Work History", "Skills", "Education", "Certifications", "Projects", plus job headings like "Requirements", "Qualifications", "Nice to have", "Responsibilities") are found with a word list, so each line knows its section. A scanned PDF with no text gets a plain message ("This PDF is a picture; upload a DOCX or paste the text"). Limits are 2 MB and 3,000 lines. **Privacy step:** emails, phone numbers and street addresses are replaced with `[email]`, `[phone]` and `[address]` before Claude sees the text, and the page shows what was hidden.
2. **Structured extraction (`schema.py`, `extract.py`).** Each document is read ONCE, and its profile is saved and reused for every match. One resume against 20 jobs means 1 resume read + 20 job reads.
   - `ResumeProfile`: skills `[{name, category (hard/tool/soft/language/certification/domain), evidence: 1-3 (line, quote)}]`, roles `[{title, org, start, end, line}]`, education, certifications.
   - `JobProfile`: title, company, location, seniority, minimum years, skills `[{name, category, importance must/nice, evidence}]`, responsibilities.
   - The checks have three layers, as in Sticky Minutes: shape (Pydantic), rules (lengths, dates in order) and **grounding** (every quote must be on its line). If something fails, a repair turn asks again; anything still wrong after 3 tries is flagged.
   - **Years of experience are worked out by code** from the role dates (overlapping jobs are not counted twice), never by Claude.
   - A **skills catalog** (`skills_catalog.py`, about 300 skills with aliases and families: "JS" = JavaScript, "Postgres" = PostgreSQL, PostgreSQL ~ MySQL in the "SQL databases" family) turns names into canonical skills.
3. **Matching and explainability (`match.py`).** Code does as much as it can, and Claude only judges what code can't:
   - Exact and alias matches: by code, free.
   - Every job skill still unmatched goes to ONE Claude call (`MatchJudgement`): `have` / `related` / `missing`, the resume line that shows it, and a one-sentence reason. Quotes are checked against their lines again.
   - **The score is computed by code with a formula anyone can follow:** must-have skills weigh 2 and nice-to-have skills weigh 1; have = 100%, related = 50%, missing = 0. Then years and education checks are applied (shown as separate lines, capped at -10 points). The match page has a **"Why this score"** breakdown listing every skill's points, so the numbers add up on screen. Claude never writes the number.
   - Verdict words: Swak (85+), Good fit (70+), Partial fit (50+), Stretch (<50).

## Pages and features

- **Resumes:** upload or paste, then view the parsed document (sections, numbered lines, hidden contact details) and its extracted skills.
- **Jobs:** paste, **import from link** (Hire Wire's `quick_add` with JSON-LD JobPosting; LinkedIn usually blocks this, and the page says so), **"Send to Swak" bookmark** (a `javascript:` bookmark that takes the open page's title, address and text, or the selected text, and opens `/jobs/receive#...`. Nothing is saved until you check it and press Save. The Settings page shows how to install it), and **Find Jobs** (search Jooble with `JOOBLE_API_KEY` (Philippines included) and Remotive (no key, results cached 12 hours as Remotive asks). Every result gets a **free Quick fit** from catalog keywords against your resume; "Save and match" runs the real Claude match).
- **Match page:** a puzzle score gauge, the verdict, Why This Score, then columns: **Matched** (solid pieces), **Related** (half pieces with the reason), **Missing** (empty dashed pieces), and **Extra strengths** (resume skills the job didn't ask for). Every item has line chips: a click shows the resume or job line lit up beside it.
- **Proof & Review:** Accept, Reject or Edit every extracted skill and every match decision. "I have this" on a gap marks it as *your word* (counted, labelled "not on your resume yet", with a tip to add it). **The score recalculates at once**, because it is code, and a small history shows how it changed.
- **Close the Gaps:** one Claude call per match (on request). For each gap: *if you have it*, how to show it (a rewrite of one of your own bullets); *if you don't*, a short learning plan (steps, time, a small project idea). Checks on the answer: a rewrite may not add numbers, employers or skills that aren't in your resume (flagged if it does); links are removed unless the site is on a short allowed list (official docs and free course sites), so no made-up URLs.
- **One Resume, Many Jobs:** the Jobs list is ranked by score for the chosen resume (Quick fit for jobs not yet matched), and **Compare** shows two jobs side by side, skill by skill.
- **Swak API** (`/api/v1`): API keys in Settings (stored hashed and shown once). `POST /api/v1/matches` takes `{resume_id | resume_text, job_text | job_url}`, answers `202` with an id, and `GET /api/v1/matches/<id>` returns the status, score, breakdown, matched, related, missing and evidence. Keys have the same daily limits as the account. An API page has `curl` and Python examples.
- **Quality Lab:** a test set of about 8 resume/job pairs in code with known answers. It scores skill recall and precision, quotes on their line, have/related/missing accuracy, score inside the expected band, tries, and cost; it compares prompt versions (`prompts/v1.md`, `v2.md`) and models side by side. It costs real money, so it asks first and is admin-only. Runs and Problems tabs as in Sticky Minutes.
- **Accounts and limits (open sign-up):** username + password + recovery code (Hire Wire). An **admin** is made with `create-owner` and sees an Admin page (users, today's spend, the cap, the model). Limits: per user `USER_MATCHES_PER_DAY` (5 full matches; reading a document counts within a match), sign-ups 5 per network an hour, and the site-wide `DAILY_CAP_CENTS` from Sticky Minutes' `budget.py`. Practice mode (no key) is free and unlimited. Delete account removes every resume and job.
- **Try Demo:** a per-visitor sandbox, deleted after 24 h: sample person "Bea Santos" (junior data analyst), 2 resumes, 8 jobs (Manila, Cebu, remote), 4 finished matches, gap advice, reviews, a sample Find Jobs result, an API key row, and Lab runs. Everything is labelled **Sample**, as in Sticky Minutes, and every page shows an example (`test_demo.py`). The demo gets 2 real matches a day.
- **Settings:** account, recovery code, theme (light/dark), the Send-to-Swak bookmark, API keys, Log out (the menus only navigate). Admin: model (Opus 5.5 default, Sonnet 5.5, Haiku 5.5) and prompt version.

## Look: "Puzzle fit"

Bright and friendly but neat (minimal emoji, Title Case headings, sentence-case buttons, equal-height controls). A soft cream board with a faint jigsaw outline pattern; dark mode is deep navy. **Fredoka** headings + **Nunito** text (self-hosted Fontsource; numbers in Nunito). Skill chips are puzzle pieces drawn with an SVG mask: green = matched, amber half piece = related, dashed empty outline = missing, blue = extra strength. The score gauge is a 10-piece jigsaw that fills up. The sidebar menu shows from 56rem up; below that, a top bar with a Menu button. Pages fill wide screens (the user dislikes empty space). Contrast is checked in `test_look.py`. The logo is a simple drawn jigsaw piece with a check until the user sends their own.

## Stages (all in ONE PR, a commit per stage, as in the user's last 6 projects)

1. **Setup:** app factory, DB + Alembic, sign-up / login / recovery code / limits, admin `create-owner`, theme + layout, Settings, CSP (no inline scripts or styles), own cookie name, AGENTS.md + CLAUDE.md, tests.
2. **Document parsing:** `parsing.py` (PDF/DOCX/TXT/paste, sections, numbered lines, contact hiding), Resumes and Jobs pages, parsed view with line anchors.
3. **Structured extraction:** `llm.py`, `schema.py`, `extract.py` loop + grounding, skills catalog, FakeClaude practice extraction, budget + per-user limits, status polling.
4. **Matching + explainability:** `match.py` (code matching, one Claude judgement, score formula), match page, Why This Score.
5. **Proof & Review:** accept/reject/edit, "I have this", live rescoring + score history.
6. **Close the Gaps:** advice call, rewrite and link checks, cards.
7. **Job sources:** import from link, Send-to-Swak bookmark + receive page, Find Jobs (Jooble, Remotive, cache), Quick fit.
8. **One Resume, Many Jobs + Compare + Swak API:** ranked Jobs, Compare, API keys, `/api/v1`, API page.
9. **Quality Lab:** test set, scoring, Runs / Problems / Test Set tabs, admin page.
10. **Demo + finish:** demo samples on every page, README in simple English with screenshots (`docs/screenshots/`), `render.yaml` (service `swak`), `docs/DEPLOY.md`, `docs/PLAN.md` (this plan + "Where the Build Differs"), icons.

## Verification

- `.venv\Scripts\python -m pytest` after every stage. Tests never call Claude or the internet: `FakeClaude` answers, and job fetches and search APIs get fake `get` functions. Every test gets a fresh SQLite file.
- Parsing is tested on real-shaped sample files made in the tests: a two-column PDF, a DOCX with tables, a pasted LinkedIn job, and a scanned (image-only) PDF.
- The score formula has its own tests (the breakdown must add up to the shown score).
- Run the app on 5017 with `--debug`, click through every page as Try Demo with Playwright (borrowed from `..\expense_tracker\.venv`), check alignment at 320 / 768 / 1440 / 1920 px in both themes, then take the README screenshots.
- The bookmark is tested on a local sample job page. On LinkedIn and JobStreet, the user tries it themselves.
- No real Claude call is made during the build. The user's first step is `ANTHROPIC_API_KEY` in `.env`, then `flask --app swak try-claude --sample` (a few cents). Jooble needs the user's free key.
- PostgreSQL: the suite supports `TEST_DATABASE_URL`, but it isn't run on Neon during the build (as in earlier projects).

## Where the Build Differs

The plan above is the one approved on 2026-12-01. While building, these things came out differently:

- **The score:** only the years of experience change it (minus 4 points a year short, at most 10). Education is read and shown, but it doesn't change the score: job posts say too many different things about schooling to check them fairly by code.
- **Proof & Review on a match:** instead of Accept / Reject / Edit, each fit has **Right** and **Change** (have, related, missing). A missing skill also has **I have this** (it counts, labelled "your word"). Every change goes into a **Score History**.
- **Close the Gaps:** a rewrite is checked for new NUMBERS and new catalog SKILLS. New employer names are not checked (too many false alarms).
- **"Tableau or Power BI":** choices on one job line are handled by code (`match.alternatives`): once you have one, the others are **covered** and leave the score.
- **Limits:** a match counts as one turn however many documents it reads, and reading a document on its own counts as one. The admin is only held by the site's daily cap.
- **Quality Lab:** the admin sees the whole site's runs as numbers only; a run's details open only for its own user, because they quote their resume. Eight test cases, not "about 8".
- **Practice mode** runs Claude's work straight away (no background thread), because it is free and instant.
- **Send to Swak:** the Save page needs JavaScript (the job travels in the part of the address after "#", which only the browser can read). It keeps the job in the tab while you log in.
- **Find Jobs:** the demo opens on an example search of the Practice Board. Jooble gives only a snippet, so a saved Jooble job suggests importing the full post from its link.
- **The demo:** five finished matches (not four), all made by the real code with a scripted Claude (`demo_samples.sample_answer`), marked Sample everywhere and free. Two of the readings need repair turns, so the Lab has an example in every layer.
- **`try-claude`** runs one Quality Lab test case (not a sample resume) through the real Claude.
- **Not done yet:** no real Claude call was made while building (the first one is `try-claude`, Part 1 of `docs/DEPLOY.md`), and the tests ran on SQLite only, not on PostgreSQL.
