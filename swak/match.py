"""Matching a resume to a job, and explaining the score: the explainability lesson.

Code does as much as it can, and Claude only judges what code can't:

1. **Read** the resume and the job if they haven't been read yet (extract.py).
2. **Code matches the sure things, for free** (`pair_by_catalog`): a job skill
   with the same canonical name as a resume skill is HAVE ("Postgres" is
   PostgreSQL); one of the same catalog family is RELATED (Tableau ~ Power BI).
3. **Claude judges the rest** in ONE call (schema.MatchJudgement): for each
   job skill code couldn't place, have / related / missing, the resume lines
   that show it, and one sentence why. The quotes are checked again (checks.py).
4. **"Tableau or Power BI"** (`alternatives`): when a job line offers a choice
   and the resume has one of them, the others are COVERED and don't count.
5. **The score is code, with a formula anyone can follow** (`score`):

       each skill's weight:   must-have 2, nice-to-have 1
       each skill's points:   have 100%, related 50%, missing 0   (covered: left out)
       skills part:           points earned / points possible, as a percent
       experience:            -4 for each year short of what the job asks, at most -10
       score = skills part - experience, between 0 and 100

   Claude never writes the number. The match page lists every row of the sum
   ("Why this score"), so it can be checked by hand, and Proof & Review can
   change any row and the score follows at once (`rescore`).
"""
import re
from dataclasses import dataclass, field

from sqlalchemy import delete, select

from . import budget, checks, documents, extract, llm, parsing, pricing, runs, schema, skills_catalog
from .dates import utcnow
from .models import Document, Match, MatchItem, Run, Skill

WEIGHTS = {"must": 2, "nice": 1}
POINTS = {"have": 1.0, "related": 0.5, "missing": 0.0}
YEAR_PENALTY = 4
MAX_PENALTY = 10
VERDICTS = ((85, "Swak", "Swak na swak: you fit this job very well."),
            (70, "Good fit", "You have most of what this job asks for."),
            (50, "Partial fit", "You have some of it. Close a few gaps first."),
            (0, "Stretch", "This job asks for a lot you don't show yet."))
JUDGE_OUTPUT_GUESS = 2_000
FIT_WORDS = {"have": "You have it", "related": "Related", "missing": "Missing", "covered": "Covered"}
DECIDED_WORDS = {"catalog": "Matched by name", "claude": "Judged by Claude", "person": "Changed by you",
                 "sample": "Sample"}


# ---------- 2. Code matches the sure things ----------

@dataclass
class Draft:
    """One job skill's fit before it is saved as a MatchItem."""
    job: Skill
    fit: str = "missing"
    decided_by: str = "catalog"
    resume_skill: str | None = None
    resume_evidence: list = field(default_factory=list)
    reason: str | None = None
    flag: str | None = None


def live(skills):
    """Skills the person hasn't rejected (Proof & Review)."""
    return [skill for skill in skills if skill.review != "rejected"]


def pair_by_catalog(job_skills, resume_skills):
    """(drafts code is sure of, job skills left for Claude)."""
    by_name = {skills_catalog.key(skill.canonical): skill for skill in resume_skills}
    sure, unsure = [], []
    for job_skill in job_skills:
        mine = by_name.get(skills_catalog.key(job_skill.canonical))
        if mine is not None:
            sure.append(Draft(job_skill, "have", "catalog", mine.canonical, mine.evidence,
                              f"Your resume names {mine.canonical}."))
            continue
        cousin = next((r for r in resume_skills if skills_catalog.related(r.canonical, job_skill.canonical)), None)
        if cousin is not None:
            sure.append(Draft(job_skill, "related", "catalog", cousin.canonical, cousin.evidence,
                              f"You have {cousin.canonical}, which is close to {job_skill.canonical}."))
            continue
        unsure.append(job_skill)
    return sure, unsure


# ---------- 4. "Tableau or Power BI" ----------

def alternatives(job_skills, job_lines):
    """Groups of job skills offered as a choice on one line ("Tableau or Power BI", "Python/R")."""
    by_n = {line.n: line.text for line in job_lines}
    groups = []
    for a_index, a in enumerate(job_skills):
        for b in job_skills[a_index + 1:]:
            for ea in a.evidence:
                for eb in b.evidence:
                    if ea["line"] != eb["line"] or ea["line"] not in by_n:
                        continue
                    text = checks.normal(by_n[ea["line"]])
                    qa, qb = checks.normal(ea["quote"]), checks.normal(eb["quote"])
                    pa, pb = text.find(qa), text.find(qb)
                    if pa < 0 or pb < 0 or pa == pb:
                        continue
                    between = text[min(pa, pb):max(pa, pb) + 1]
                    if re.search(r"\bor\b|/", between):
                        _join(groups, a.canonical, b.canonical)
    return groups


def _join(groups, a, b):
    for group in groups:
        if a in group or b in group:
            group.update((a, b))
            return
    groups.append({a, b})


def apply_alternatives(drafts, groups):
    """In a choice group, once one skill is HAVE, the others are covered."""
    for group in groups:
        winner = next((d for d in drafts if d.job.canonical in group and d.fit == "have"), None)
        if winner is None:
            continue
        for draft in drafts:
            if draft is not winner and draft.job.canonical in group and draft.fit != "have":
                draft.fit = "covered"
                draft.reason = f"The job takes {draft.job.canonical} or {winner.job.canonical}, and you have {winner.job.canonical}."


# ---------- 5. The score ----------

def verdict(score):
    if score is None:
        return None, None
    for floor, word, sentence in VERDICTS:
        if score >= floor:
            return word, sentence
    return VERDICTS[-1][1:]


def score(items, experience_months, min_years):
    """(score, breakdown) from the items' fits. Every number on the page comes from here."""
    rows, earned, possible = [], 0.0, 0
    for item in items:
        if item.fit == "covered":
            continue
        weight = WEIGHTS.get(item.importance, 1)
        points = weight * POINTS.get(item.fit, 0)
        rows.append({"skill": item.skill, "importance": item.importance, "weight": weight, "fit": item.fit,
                     "points": points})
        earned += points
        possible += weight
    if not possible:
        return None, {"rows": [], "earned": 0, "possible": 0, "skills_percent": None, "penalty": 0, "experience": None}
    skills_percent = round(100 * earned / possible)
    experience, penalty = None, 0
    if min_years and experience_months is not None:
        short_years = max(0.0, min_years - experience_months / 12)
        penalty = min(MAX_PENALTY, round(short_years * YEAR_PENALTY))
        experience = {"asked_years": min_years, "months": experience_months, "short_years": round(short_years, 1),
                      "penalty": penalty}
    final = max(0, min(100, skills_percent - penalty))
    return final, {"rows": rows, "earned": earned, "possible": possible, "skills_percent": skills_percent,
                   "penalty": penalty, "experience": experience}


def rescore(match):
    """Work the score out again from the match's items (after Proof & Review changed one)."""
    resume, job = match.resume, match.job
    match.score, match.breakdown = score(match.items, resume.experience_months, (job.profile or {}).get("min_years"))


# ---------- 3. Claude judges the rest ----------

def judge_messages(resume, job, unsure):
    """The resume and the job as numbered lines (cached), then the skills to judge."""
    resume_block = f"<resume>\n{parsing.numbered(documents.as_lines(resume))}\n</resume>"
    job_block = f"<job>\n{parsing.numbered(documents.as_lines(job))}\n</job>"
    listed = []
    for number, skill in enumerate(unsure, start=1):
        where = "; ".join(f'job line {e["line"]}: "{e["quote"]}"' for e in skill.evidence[:2])
        listed.append(f"{number}. {skill.canonical} ({'must-have' if skill.importance != 'nice' else 'nice-to-have'}) - {where}")
    ask = ("<skills_to_judge>\n" + "\n".join(listed) + "\n</skills_to_judge>\n"
           "Judge how the resume fits each of these job skills. Quote RESUME lines only.")
    return [{"role": "user", "content": [
        {"type": "text", "text": resume_block + "\n" + job_block, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ask},
    ]}]


def judge_system(version):
    return [{"type": "text", "text": runs.prompt(version, "judge")}]


def judge(s, app, run, resume, job, unsure, client=None):
    """One Claude call for every unsure job skill. Returns drafts (one per unsure skill), or None if it failed."""
    resume_lines = documents.as_lines(resume)
    names = [skill.canonical for skill in unsure]

    def review(answer, found):
        return checks.review_judgement(answer, names, resume_lines, found)

    runs.begin(s, run)
    outcome = runs.run_loop(s, app, run, judge_system(run.prompt_version), judge_messages(resume, job, unsure),
                            schema.MatchJudgement, review, client)
    if outcome.error is not None or outcome.answer is None:
        run.attempts = outcome.attempts
        if outcome.error is not None:
            runs.fail(run, outcome.error.code, outcome.error.message)
        else:
            runs.fail(run, "shape", "Claude's answer never had the right shape, even after "
                      f"{runs.MAX_ATTEMPTS - 1} tries to fix it.")
        s.commit()
        return None
    runs.finish(run, outcome.problems)
    return drafts_from(unsure, outcome)


def drafts_from(unsure, outcome):
    """Claude's checked judgement -> one Draft per unsure job skill (also used by the Quality Lab)."""
    flags = runs.flags_by_item(outcome.problems, "judgements")
    unasked = [p.message for p in outcome.problems if p.path == "judgements"]
    by_name = {}
    for i, entry in enumerate(outcome.answer.judgements):
        key = skills_catalog.key(entry.skill)
        if key in by_name:
            continue
        evidence = [{"line": e.line, "quote": e.quote, "found": outcome.found.get(("judgements", i, j))}
                    for j, e in enumerate(entry.resume_evidence)]
        by_name[key] = (entry, evidence, "; ".join(flags.get(i, [])) or None)
    drafts = []
    for skill in unsure:
        found = by_name.get(skills_catalog.key(skill.canonical))
        if found is None:
            # Claude left it out even after the repairs: missing, and flagged so the person checks it.
            drafts.append(Draft(skill, "missing", "claude", reason="Claude didn't judge this skill.",
                                flag="; ".join(unasked) or "not judged"))
            continue
        entry, evidence, flag = found
        fit = entry.fit if (entry.fit == "missing" or evidence) else "missing"
        drafts.append(Draft(skill, fit, "claude", None, evidence if fit != "missing" else [], entry.reason, flag))
    return drafts


# ---------- 1. The whole match ----------

def rough_estimate(s, resume, job):
    """What a match will cost, from the documents' length (no API call): the reads it still needs + the judging."""
    model = runs.current_model(s)
    chars = sum(len(row.text) + 16 for row in resume.lines) + sum(len(row.text) + 16 for row in job.lines)
    total = pricing.cost_micros(model, input_tokens=chars // 4 + 1_500, output_tokens=JUDGE_OUTPUT_GUESS)
    for document in (resume, job):
        if not is_read(document):
            total += pricing.cost_micros(model, input_tokens=sum(len(r.text) + 16 for r in document.lines) // 4 + 900,
                                         output_tokens=extract.OUTPUT_GUESS[document.role])
    return total


def is_read(document):
    return document.read_status in ("ready", "needs_review") or document.sample


def find(s, user, resume_id, job_id):
    return s.scalar(select(Match).where(Match.user_id == user.id, Match.resume_id == resume_id, Match.job_id == job_id))


def load(s, user, match_id):
    from flask import abort
    match = s.get(Match, match_id)
    if match is None or match.user_id != user.id:
        abort(404)
    return match


def is_busy(match, moment):
    return match.status in ("queued", "running") and match.created_at > moment - runs.STALE_AFTER


def expire_stale(s, match, moment):
    if match.status in ("queued", "running") and not is_busy(match, moment):
        match.status, match.step = "failed", None
        match.error = "The match stopped before it finished (the server restarted). Run it again."
        return True
    return False


def start(s, app, user, resume, job, moment, count=True):
    """Check the limits and make (or reset) the queued Match. The caller commits, then launches work.
    count=False: a second match started by the same click (the Resume Builder's "before" score) uses no turn."""
    match = find(s, user, resume.id, job.id)
    if match is not None and is_busy(match, moment):
        raise runs.CantStart("This match is running already.")
    try:
        budget.check(s, app, user, moment, rough_estimate(s, resume, job), count=count)
    except budget.OverBudget as error:
        raise runs.CantStart(str(error)) from error
    if match is None:
        match = Match(user_id=user.id, resume_id=resume.id, job_id=job.id)
        s.add(match)
    match.status, match.step, match.error, match.sample = "queued", "Waiting to start", None, False
    match.advice, match.advice_status, match.advice_error = [], "none", None  # new fits: new gaps
    match.created_at, match.finished_at = moment, None
    s.flush()
    return match


def work(app, match_id, client=None):
    """Background work: read what isn't read, match, judge, score."""
    s = runs.session_for(app)
    try:
        match = s.get(Match, match_id)
        if match is None or match.status != "queued":
            return
        _work(s, app, match, client)
    except Exception:
        s.rollback()
        match = s.get(Match, match_id)
        if match is not None and match.status in ("queued", "running"):
            match.status, match.step = "failed", None
            match.error = "Something went wrong on our side while matching. Try again."
            s.commit()
        raise
    finally:
        s.close()


def _fail(s, match, message):
    match.status, match.step, match.error, match.finished_at = "failed", None, message, utcnow()
    s.commit()


def _work(s, app, match, client=None):
    resume, job = s.get(Document, match.resume_id), s.get(Document, match.job_id)
    user = extract.user_of(s, resume)
    match.status = "running"
    s.commit()
    for document, words in ((resume, "Reading the resume"), (job, "Reading the job post")):
        if is_read(document):
            continue
        match.step = words
        s.commit()
        run = runs.new_run(s, app, user, "read", utcnow(), document_id=document.id, sample=match.sample)
        run.match_id = match.id
        document.read_status = "queued"
        s.commit()
        if not extract.read(s, app, run, client):
            return _fail(s, match, f"Swak couldn't read the {'resume' if document.is_resume else 'job post'}: {run.error}")
    job_skills = live(extract.skills_of(s, job))
    resume_skills = live(extract.skills_of(s, resume))
    if not job_skills:
        return _fail(s, match, "No skills were found in the job post, so there is nothing to match. "
                               "Check that it has its requirements, then read it again.")
    sure, unsure = pair_by_catalog(job_skills, resume_skills)
    judge_run = None
    if unsure:
        match.step = f"Claude is judging {len(unsure)} skill{'s' if len(unsure) != 1 else ''}"
        s.commit()
        judge_run = runs.new_run(s, app, user, "judge", utcnow(), sample=match.sample)
        judge_run.match_id = match.id
        s.commit()
        judged = judge(s, app, judge_run, resume, job, unsure, client)
        if judged is None:
            return _fail(s, match, judge_run.error)
        sure += judged
    order = {skill.id: i for i, skill in enumerate(job_skills)}
    drafts = sorted(sure, key=lambda d: (d.job.importance == "nice", order[d.job.id]))
    apply_alternatives(drafts, alternatives(job_skills, documents.as_lines(job)))
    save_items(s, match, drafts, judge_run)
    rescore(match)
    from .review import note
    note(match, "Matched again" if match.history else "Matched")
    flagged = any(item.flag for item in match.items)
    match.status, match.step, match.finished_at = ("needs_review" if flagged else "ready"), None, utcnow()
    s.commit()


def save_items(s, match, drafts, run=None):
    s.execute(delete(MatchItem).where(MatchItem.match_id == match.id))
    s.flush()
    s.expire(match, ["items"])
    for position, d in enumerate(drafts):
        s.add(MatchItem(match_id=match.id, run_id=run.id if run and d.decided_by == "claude" else None,
                        position=position, skill=d.job.canonical[:80], importance=d.job.importance or "must",
                        category=d.job.category, job_evidence=d.job.evidence, fit=d.fit, decided_by=d.decided_by,
                        resume_skill=d.resume_skill, resume_evidence=d.resume_evidence, reason=d.reason, flag=d.flag))
    s.flush()
    s.expire(match, ["items"])


# ---------- For pages ----------

def extras(s, match):
    """Resume skills the job didn't ask for: strengths to mention anyway."""
    used = {skills_catalog.key(item.resume_skill or "") for item in match.items} | {
        skills_catalog.key(item.skill) for item in match.items}
    return [skill for skill in live(extract.skills_of(s, match.resume)) if skills_catalog.key(skill.canonical) not in used]


def runs_of(s, match):
    return s.scalars(select(Run).where(Run.match_id == match.id).order_by(Run.id)).all()


def listing(s, user):
    return s.scalars(select(Match).where(Match.user_id == user.id)
                     .order_by(Match.created_at.desc(), Match.id.desc())).all()


def practice_mode(app):
    return llm.is_practice(app)
