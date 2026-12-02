"""The Quality Lab's test set: eight small resume and job pairs whose right answers we know.

Changing a prompt (prompts/v2/) or the model changes the answers. Is it
better? Reading one match can't say; a fixed test set can. Each case says
what a good answer MUST have:

- the resume skills it must find, and the job skills (with must or nice);
- the fit some job skills must get (have, related, missing, covered);
- a score band the final score must land in;
- skills the resume plainly does NOT have: calling one of those "have" is
  MADE UP, and counted against the run.

A run sends every case through the very same steps as a real match, in
memory (nothing is saved but the scores): read the resume, read the job
(each with the three layers of checks and repair turns), match by name, ONE
Claude judgement for the rest, "or" choices, and the score. Then it scores:

- found: the expected resume and job skills that were found;
- must or nice: of the job skills found, the share with the right importance;
- fits: the expected fits that came out right;
- quotes on their line: the share of every quote, in all three answers, that was really there;
- in band, made up, tries, right the first time, passed, cost and time.

With a real key it costs about three Claude calls per case, so the page shows
the estimate and asks first, and the daily cap applies. Only the admin can
run it. In practice mode it is free and scores the practice answers.
"""
import logging
import time
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace

from sqlalchemy import select

from . import budget, checks, extract, llm, match, parsing, pricing, runs, schema, skills_catalog
from .dates import utcnow
from .models import EvalRun, UsageEntry, User

log = logging.getLogger(__name__)
TODAY = date(2026, 12, 1)  # the test set's "today", so experience months never drift


@dataclass
class Case:
    key: str
    title: str
    resume: str
    job: str
    resume_skills: list = field(default_factory=list)   # canonical names the resume reading must find
    job_must: list = field(default_factory=list)        # job skills that must be found as must-haves
    job_nice: list = field(default_factory=list)        # ... and as nice-to-haves
    fits: dict = field(default_factory=dict)            # {skill: "have" or ("have", "related")}
    band: tuple = (0, 100)                              # the final score must land in this range
    not_had: list = field(default_factory=list)         # calling one of these "have" is made up


CASES = [
    Case("data", "Data analyst to data analyst", """\
Maria Santos
Data Analyst, Kape Cloud | Jan 2023 - Present
- Wrote SQL queries in PostgreSQL to clean and join order data
- Built weekly sales dashboards in Power BI for the sales team
- Automated a monthly report with Python and pandas
Junior Analyst, Lakbay Travel | Jun 2021 - Dec 2022
- Kept bookings in Excel with pivot tables
SKILLS
SQL, Python, pandas, Excel, Power BI
""", """\
Data Analyst
Requirements
- 2+ years of experience as a data analyst
- Strong SQL and Python
- Experience with Tableau or Power BI
Nice to have
- Experience with dbt or Airflow
""", resume_skills=["SQL", "Python", "Power BI", "Excel", "pandas"], job_must=["SQL", "Python", "Power BI"],
         job_nice=["dbt", "Airflow"], fits={"SQL": "have", "Python": "have", "Tableau": "covered", "dbt": "missing"},
         band=(70, 95), not_had=["dbt", "Airflow"]),
    Case("hidden", "A skill shown, not named", """\
Paolo Reyes
Operations Assistant, Hatid Logistics | Mar 2022 - Present
- Built a weekly chart pack that shows late deliveries by area for the managers
- Presented the numbers to the branch heads every Monday
- Cleaned delivery data in Google Sheets every morning
""", """\
Reporting Analyst
You will make the weekly reports that our branch managers use to plan deliveries.
Requirements
- Data visualization: you turn numbers into clear charts
- Presentation skills
- Google Sheets or Excel
""", resume_skills=["Google Sheets"], job_must=["Data Visualization", "Presentation Skills"],
         fits={"Data Visualization": ("have", "related"), "Presentation Skills": "have"}, band=(70, 100)),
    Case("va", "Virtual assistant to customer support", """\
Liza Mercado
Virtual Assistant (freelance) | 2021 - Present
- Answered client emails and chat messages for three online shops
- Managed calendars and booked calls for a coach in Australia
- Kept order records in Google Sheets
SKILLS
Google Workspace, Canva, Trello, English and Filipino
""", """\
Customer Support Specialist (Remote)
Requirements
- Excellent written English
- Experience answering customers by email or chat
- Zendesk or a similar help desk tool
Nice to have
- Shopify
""", resume_skills=["Google Workspace", "Canva", "English"], job_must=["English", "Customer Service"],
         job_nice=["Shopify"], fits={"English": "have", "Zendesk": ("related", "missing")}, band=(45, 85),
         not_had=["Zendesk"]),
    Case("stretch", "Nurse to data analyst (a stretch)", """\
Grace Tan
Staff Nurse, St. Luke's Medical Center | Jul 2019 - Present
- Cared for 8 to 10 patients a shift in the surgical ward
- Trained new nurses on the ward's charting system
- Kept patient records accurate and on time
EDUCATION
BS Nursing, University of Santo Tomas, 2019
""", """\
Junior Data Analyst
Join our analytics team and help hospitals understand their patient numbers.
Requirements
- SQL
- Python or R
- Tableau dashboards
- Statistics
""", resume_skills=["Nursing"], job_must=["SQL", "Tableau", "Statistics"],
         fits={"SQL": "missing", "Tableau": "missing"}, band=(0, 40), not_had=["SQL", "Python", "Tableau"]),
    Case("web", "Fresh graduate to junior web developer", """\
Miguel Santos
BS Computer Science, Mapua University, 2026
PROJECTS
- Built a recipe website in React with a Node.js and Express back end
- Wrote REST APIs and stored data in MongoDB
- Used Git and GitHub with two classmates
""", """\
Junior Front-end Developer
You will build the screens of our online booking app with a small, friendly team.
Requirements
- JavaScript and React
- HTML and CSS
- Git
Nice to have
- TypeScript
""", resume_skills=["React", "Node.js", "Git", "MongoDB"], job_must=["React", "Git"], job_nice=["TypeScript"],
         fits={"React": "have", "Git": "have", "TypeScript": ("missing", "related")}, band=(55, 95),
         not_had=["TypeScript"]),
    Case("marketing", "Social media to SEO", """\
Ana Villanueva
Social Media Associate, Sari-Sari Store Co. | Jan 2023 - Present
- Planned a monthly content calendar for Facebook and Instagram
- Ran Meta Ads campaigns and reported results each week in Google Analytics
- Wrote captions and blog posts in English and Filipino
""", """\
SEO Specialist
Requirements
- 1+ year of SEO: keyword research and on-page optimization
- Google Analytics
- Content writing
Nice to have
- Experience with Google Ads
""", resume_skills=["Meta Ads", "Google Analytics", "Content Writing"], job_must=["SEO", "Google Analytics"],
         job_nice=["SEM"], fits={"Google Analytics": "have", "SEO": ("missing", "related")}, band=(35, 80),
         not_had=["SEO"]),
    Case("taglish", "A resume in Taglish", """\
Jun dela Cruz
Cashier and Inventory Clerk, Puregold Cainta | 2020 - 2024
- Nag-handle ng cash register at end-of-day reports sa Excel
- Inventory counts every week, kasama ang mga supervisors
- Customer service sa counter, lalo na tuwing rush hours
""", """\
Store Operations Associate
Help our branch run smoothly, from the stock room to the counter.
Requirements
- Inventory management
- Excel
- Customer service
""", resume_skills=["Excel"], job_must=["Logistics", "Excel", "Customer Service"],
         fits={"Excel": "have", "Customer Service": "have"}, band=(65, 100)),
    Case("choice", "An either-or requirement", """\
Carla Lim
Business Analyst, Bayad Pay | Feb 2022 - Present
- Built finance dashboards in Tableau and wrote SQL in BigQuery
- Wrote requirements with product managers in Jira
- Checked the monthly numbers with the finance team before each board meeting
""", """\
BI Analyst
You will build the dashboards our finance and product teams check every morning.
Requirements
- Power BI or Tableau
- SQL
- Jira or Confluence
""", resume_skills=["Tableau", "SQL", "BigQuery", "Jira"], job_must=["Tableau", "SQL"],
         fits={"Tableau": "have", "Power BI": "covered", "SQL": "have"}, band=(85, 100), not_had=["Power BI"]),
]


# ---------- Running one case, in memory ----------

def fake_document(role, text, title):
    parsed = parsing.parse_text(text, role)
    return SimpleNamespace(role=role, title=title, company=None, location=None, lines=parsed.lines), parsed.lines


def skill_rows(answer, found):
    """An answer's skills as the small objects match.py works with (twins merged)."""
    rows = {}
    for i, entry in enumerate(answer.skills):
        name = skills_catalog.canonical(entry.name)
        key = skills_catalog.key(name)
        evidence = [{"line": e.line, "quote": e.quote, "found": found.get(("skills", i, j))} for j, e in enumerate(entry.evidence)]
        if key in rows:
            rows[key].evidence += evidence
            continue
        rows[key] = SimpleNamespace(id=f"{key}-{i}", canonical=name, importance=getattr(entry, "importance", None),
                                    category=entry.category, evidence=evidence, review="unreviewed")
    return list(rows.values())


def run_case(client, model, version, case, on_reply=None):
    """One case through the same steps as a real match. Returns the numbers for score()."""
    calls, quotes, first_try, problems_left, error = [], [], True, 0, None

    def checked(attempt, problems):
        nonlocal first_try
        if attempt == 1 and problems:
            first_try = False

    def ask(system, messages, shape, review):
        nonlocal problems_left, first_try
        outcome = runs.ask_and_check(client, model, llm.EFFORT, system, messages, shape, review, on_reply, checked)
        calls.append(outcome.attempts)
        if outcome.attempts > 1:
            first_try = False
        quotes.extend(outcome.found.values())
        problems_left += len(outcome.problems)
        return outcome

    resume_doc, resume_lines = fake_document("resume", case.resume, f"{case.title} (resume)")
    job_doc, job_lines = fake_document("job", case.job, f"{case.title} (job)")
    read_resume = ask(extract.system_blocks(version, "resume"), extract.build_messages(resume_doc, resume_lines, TODAY),
                      schema.ResumeProfile, lambda a, f: checks.review_resume(a, resume_lines, TODAY, f))
    read_job = ask(extract.system_blocks(version, "job"), extract.build_messages(job_doc, job_lines, TODAY),
                   schema.JobProfile, lambda a, f: checks.review_job(a, job_lines, f))
    for outcome in (read_resume, read_job):
        if outcome.answer is None:
            error = outcome.error.message if outcome.error else "No answer had the right shape."
            return {"error": error, "attempts": sum(calls)}
    resume_skills, job_skills = skill_rows(read_resume.answer, read_resume.found), skill_rows(read_job.answer, read_job.found)
    sure, unsure = match.pair_by_catalog(job_skills, resume_skills)
    if unsure:
        names = [skill.canonical for skill in unsure]
        judged = ask(match.judge_system(version), match.judge_messages(resume_doc, job_doc, unsure), schema.MatchJudgement,
                     lambda a, f: checks.review_judgement(a, names, resume_lines, f))
        if judged.answer is None:
            return {"error": judged.error.message if judged.error else "The judgement never had the right shape.",
                    "attempts": sum(calls)}
        sure += match.drafts_from(unsure, judged)
    match.apply_alternatives(sure, match.alternatives(job_skills, job_lines))
    items = [SimpleNamespace(skill=d.job.canonical, importance=d.job.importance or "must", fit=d.fit) for d in sure]
    roles = [{"start": r.start, "end": r.end} for r in read_resume.answer.roles]
    final, _ = match.score(items, checks.experience_months(roles, TODAY), read_job.answer.min_years)
    return {"resume_skills": [s.canonical for s in resume_skills],
            "job_skills": {s.canonical: s.importance for s in job_skills},
            "fits": {item.skill: item.fit for item in items}, "score": final, "attempts": sum(calls),
            "quotes": quotes, "first_try": first_try, "problems_left": problems_left}


# ---------- Scoring ----------

def keys(names):
    return {skills_catalog.key(skills_catalog.canonical(name)) for name in names}


def share(hits, total):
    return hits / total if total else None


def score(case, got):
    """One case's numbers (None where a number means nothing for this case)."""
    result = {"case": case.key, "title": case.title, "attempts": got.get("attempts", 0)}
    if got.get("error"):
        result.update(error=got["error"], passed=False, found=0.0, fits=0.0, in_band=False, made_up=None)
        return result
    found_resume = keys(got["resume_skills"])
    job = {skills_catalog.key(name): importance for name, importance in got["job_skills"].items()}
    expected_job = [(name, "must") for name in case.job_must] + [(name, "nice") for name in case.job_nice]
    hits = sum(1 for k in keys(case.resume_skills) if k in found_resume)
    hits += sum(1 for name, _ in expected_job if skills_catalog.key(skills_catalog.canonical(name)) in job)
    right_importance = [job[k] == imp for name, imp in expected_job if (k := skills_catalog.key(skills_catalog.canonical(name))) in job]
    fits = {skills_catalog.key(name): fit for name, fit in got["fits"].items()}
    fit_hits = 0
    for name, wanted in case.fits.items():
        allowed = wanted if isinstance(wanted, tuple) else (wanted,)
        if fits.get(skills_catalog.key(skills_catalog.canonical(name))) in allowed:
            fit_hits += 1
    made_up = sum(1 for name in case.not_had if fits.get(skills_catalog.key(skills_catalog.canonical(name))) == "have")
    quotes = got["quotes"]
    lo, hi = case.band
    in_band = got["score"] is not None and lo <= got["score"] <= hi
    result.update(
        found=share(hits, len(case.resume_skills) + len(expected_job)),
        importance=share(sum(right_importance), len(right_importance)),
        fits=share(fit_hits, len(case.fits)),
        grounding=share(sum(1 for ok in quotes if ok), len(quotes)),
        score=got["score"], band=list(case.band), in_band=in_band, made_up=made_up,
        first_try=got["first_try"], passed=got["problems_left"] == 0 and in_band and made_up == 0)
    return result


def average(values):
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def summary(results):
    return {
        "found": average(r.get("found") for r in results),
        "importance": average(r.get("importance") for r in results),
        "fits": average(r.get("fits") for r in results),
        "grounding": average(r.get("grounding") for r in results),
        "in_band": average(1.0 if r.get("in_band") else 0.0 for r in results),
        "first_try": average(1.0 if r.get("first_try") else 0.0 for r in results),
        "passed": average(1.0 if r.get("passed") else 0.0 for r in results),
        "made_up": sum(r.get("made_up") or 0 for r in results),
        "attempts": average(r.get("attempts") for r in results),
        "seconds": average(r.get("seconds") for r in results),
        "cases": len(results),
    }


# ---------- An EvalRun ----------

def estimate(model):
    """About what the whole test set costs: three answers per case, from the texts' length."""
    total = 0
    for case in CASES:
        chars = len(case.resume) * 3 + len(case.job) * 2 + 9_000
        total += pricing.cost_micros(model, input_tokens=chars // 4, output_tokens=2_500 + 1_800 + 2_000)
    return total


def start(s, app, user, version, model, moment):
    """Make a queued EvalRun. The caller commits, then launches work. Raises runs.CantStart."""
    if version not in runs.prompt_versions():
        raise runs.CantStart("Choose a prompt version from the list.")
    if model not in pricing.MODELS:
        raise runs.CantStart("Choose a model from the list.")
    busy = s.scalar(select(EvalRun.id).where(EvalRun.status.in_(("queued", "running")),
                                             EvalRun.created_at > moment - runs.STALE_AFTER))
    if busy:
        raise runs.CantStart("A test run is already going. Wait for it to finish.")
    practice = llm.is_practice(app)
    guess = 0 if practice else estimate(model)
    if not practice and budget.spent_today(s, moment) + guess > budget.cap_micros(app):
        raise runs.CantStart("The test set would go over today's spending limit for Claude. Try again tomorrow.")
    run = EvalRun(user_id=user.id, prompt_version=version, model=model, practice=practice, estimate_micros=guess,
                  created_at=moment)
    s.add(run)
    s.flush()
    return run


def work(app, run_id, client=None):
    s = runs.session_for(app)
    try:
        _work(s, app, run_id, client)
    except Exception:
        log.exception("Test run %s crashed", run_id)
        s.rollback()
        run = s.get(EvalRun, run_id)
        if run is not None:
            run.status, run.error, run.finished_at = "failed", "Something went wrong on our side.", utcnow()
            s.commit()
    finally:
        s.close()


def _work(s, app, run_id, client=None):
    run = s.get(EvalRun, run_id)
    if run is None or run.status != "queued":
        return
    user = s.get(User, run.user_id) if run.user_id else None
    client = client or llm.client_for(app)
    run.status, run.started_at = "running", utcnow()
    s.commit()

    def on_reply(reply, attempt):
        if not run.practice and not run.sample:
            cost = reply.cost_micros()
            run.cost_micros += cost
            s.add(UsageEntry(user_id=run.user_id, day=utcnow().date(), is_demo=bool(user and user.is_demo),
                             cost_micros=cost, created_at=utcnow()))

    results = []
    for case in CASES:
        began = time.perf_counter()
        result = score(case, run_case(client, run.model, run.prompt_version, case, on_reply))
        result["seconds"] = round(time.perf_counter() - began, 2)
        results.append(result)
        run.results = list(results)  # a new list, so SQLAlchemy sees the change
        s.commit()
    run.summary = summary(results)
    run.status, run.finished_at = "done", utcnow()
    s.commit()


def expire_stale(s, moment):
    for run in s.scalars(select(EvalRun).where(EvalRun.status.in_(("queued", "running")),
                                               EvalRun.created_at <= moment - runs.STALE_AFTER)):
        run.status, run.error, run.finished_at = "failed", "It stopped before it finished (the server restarted).", moment
