"""Close the Gaps: what to do about each missing or related skill in a match.

One Claude call per match, when the person asks (it counts as one turn).
For each gap Claude writes a tip (schema.GapTip):

- **show**: the resume may already hide the skill. Claude rewords ONE of the
  resume's own lines so the skill can be seen. The page says "only if it is
  true": Swak never puts words in someone's mouth.
- **learn**: the person needs to build it: up to 4 steps, a small project
  that would prove it, and about how long it takes.

Layer 3 (`review`) keeps the advice honest:

- every gap gets one tip, and only the listed gaps;
- a rewrite must point at a real resume line, and may not add NUMBERS that
  line doesn't have ("cut costs by 30%" from nothing) or SKILLS the resume
  doesn't show (besides the gap skill itself): those go back to Claude;
- a link is kept only if its site is on a short list of official docs and
  free course sites (ALLOWED_SITES). Any other link is removed quietly, so a
  made-up address never reaches the page.
"""
import re
from urllib.parse import urlsplit

from . import budget, documents, parsing, pricing, runs, schema, skills_catalog
from .dates import utcnow
from .models import Match, User
from .schema import Problem

OUTPUT_GUESS = 2_500
ALLOWED_SITES = (
    "developer.mozilla.org", "docs.python.org", "learn.microsoft.com", "support.microsoft.com", "support.google.com",
    "developers.google.com", "cloud.google.com", "skillshop.withgoogle.com", "grow.google", "kaggle.com",
    "freecodecamp.org", "khanacademy.org", "sqlbolt.com", "postgresql.org", "dev.mysql.com", "w3schools.com",
    "react.dev", "docs.github.com", "git-scm.com", "pandas.pydata.org", "scikit-learn.org", "tableau.com",
    "academy.hubspot.com", "aws.amazon.com", "figma.com", "help.figma.com", "docs.docker.com", "kubernetes.io",
    "e-tesda.gov.ph", "tesda.gov.ph", "docs.getdbt.com", "airflow.apache.org", "trailhead.salesforce.com",
    "learndigital.withgoogle.com", "analytics.google.com", "canva.com", "excel-easy.com", "exceljet.net",
)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?%?")


def site_allowed(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == site or host.endswith("." + site) for site in ALLOWED_SITES)


def gaps_of(match):
    """The match items advice is for: missing and related, the person's own claims left out."""
    return [item for item in match.items if item.fit in ("missing", "related") and not item.own_word]


# ---------- Asking ----------

def system_blocks(version):
    allowed = ", ".join(ALLOWED_SITES)
    return [{"type": "text", "text": runs.prompt(version, "advice") + f"\n\nThe allowed sites for resources: {allowed}."}]


def build_messages(match, gaps):
    resume_block = f"<resume>\n{parsing.numbered(documents.as_lines(match.resume))}\n</resume>"
    job = match.job
    listed = []
    for number, item in enumerate(gaps, start=1):
        detail = "related" if item.fit == "related" else "missing"
        why = f" ({item.reason})" if item.reason else ""
        listed.append(f"{number}. {item.skill} ({'must-have' if item.importance == 'must' else 'nice-to-have'}, {detail}){why}")
    ask = (f"The job: {job.title}" + (f" at {job.company}" if job.company else "") + ".\n"
           "<gaps>\n" + "\n".join(listed) + "\n</gaps>\nWrite one tip for each gap.")
    return [{"role": "user", "content": [
        {"type": "text", "text": resume_block, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ask},
    ]}]


def review(answer, asked, resume_lines, found):
    """Layer 3 for GapAdvice. Removes links that aren't on the allowed list (quietly)."""
    problems = []
    wanted = {skills_catalog.key(name): name for name in asked}
    resume_text = " ".join(line.text for line in resume_lines)
    resume_skills = {name for name, _ in skills_catalog.find_in(resume_text)}
    by_n = {line.n: line for line in resume_lines}
    seen = set()
    for i, tip in enumerate(answer.tips):
        key = skills_catalog.key(tip.skill)
        if key not in wanted:
            problems.append(Problem("grounding", f"tips.{i}.skill", f"\"{tip.skill}\" isn't one of the listed gaps"))
            continue
        if key in seen:
            problems.append(Problem("rules", f"tips.{i}.skill", f"{tip.skill} has two tips; write one"))
            continue
        seen.add(key)
        tip.resources = [r for r in tip.resources if site_allowed(r.url)]  # certain: drop it quietly
        if tip.kind == "learn":
            if not tip.steps:
                problems.append(Problem("rules", f"tips.{i}.steps", "a learn tip needs 1 to 4 steps"))
            continue
        line = by_n.get(tip.rewrite_line or 0)
        if line is None or not tip.rewrite:
            problems.append(Problem("grounding", f"tips.{i}.rewrite_line",
                                    f"a show tip needs a resume line (1 to {len(resume_lines)}) and its rewrite"))
            continue
        found[("tips", i)] = True
        new_numbers = set(NUMBER.findall(tip.rewrite)) - set(NUMBER.findall(line.text))
        if new_numbers:
            problems.append(Problem("grounding", f"tips.{i}.rewrite",
                                    f"the rewrite adds {', '.join(sorted(new_numbers))}, which line {line.n} doesn't say; "
                                    "use only facts already in the resume"))
        added = {name for name, _ in skills_catalog.find_in(tip.rewrite)} - resume_skills - {skills_catalog.canonical(tip.skill)}
        if added:
            problems.append(Problem("grounding", f"tips.{i}.rewrite",
                                    f"the rewrite adds {', '.join(sorted(added))}, which the resume doesn't show"))
    left_out = [name for key, name in wanted.items() if key not in seen]
    if left_out:
        problems.append(Problem("grounding", "tips", "these gaps have no tip: " + ", ".join(left_out)))
    return problems


# ---------- Running ----------

def rough_estimate(s, match):
    chars = sum(len(row.text) + 16 for row in match.resume.lines) + 2_500
    return pricing.cost_micros(runs.current_model(s), input_tokens=chars // 4, output_tokens=OUTPUT_GUESS)


def is_busy(match, moment):
    return match.advice_status in ("queued", "running") and (match.advice_at or moment) > moment - runs.STALE_AFTER


def expire_stale(match, moment):
    if match.advice_status in ("queued", "running") and not is_busy(match, moment):
        match.advice_status, match.advice_error = "failed", "The advice stopped before it finished. Try again."
        return True
    return False


def start(s, app, user, match, moment):
    if is_busy(match, moment):
        raise runs.CantStart("Swak is writing the advice already.")
    if not gaps_of(match):
        raise runs.CantStart("This match has no gaps to close.")
    try:
        budget.check(s, app, user, moment, rough_estimate(s, match))
    except budget.OverBudget as error:
        raise runs.CantStart(str(error)) from error
    match.advice_status, match.advice_error, match.advice_at = "queued", None, moment
    return match


def work(app, match_id, client=None):
    s = runs.session_for(app)
    try:
        match = s.get(Match, match_id)
        if match is None or match.advice_status != "queued":
            return
        _work(s, app, match, client)
    except Exception:
        s.rollback()
        match = s.get(Match, match_id)
        if match is not None and match.advice_status in ("queued", "running"):
            match.advice_status, match.advice_error = "failed", "Something went wrong on our side. Try again."
            s.commit()
        raise
    finally:
        s.close()


def _work(s, app, match, client=None):
    gaps = gaps_of(match)
    names = [item.skill for item in gaps]
    resume_lines = documents.as_lines(match.resume)
    run = runs.new_run(s, app, s.get(User, match.user_id), "advice", utcnow(), sample=match.sample)
    run.match_id = match.id
    match.advice_status = "running"
    runs.begin(s, run)
    outcome = runs.run_loop(s, app, run, system_blocks(run.prompt_version), build_messages(match, gaps),
                            schema.GapAdvice, lambda answer, found: review(answer, names, resume_lines, found), client)
    if outcome.answer is None:
        message = outcome.error.message if outcome.error else "Claude's answer never had the right shape."
        runs.fail(run, outcome.error.code if outcome.error else "shape", message)
        match.advice_status, match.advice_error = "failed", message
        s.commit()
        return
    flags = runs.flags_by_item(outcome.problems, "tips")
    by_n = {line.n: line.text for line in resume_lines}
    order = {skills_catalog.key(name): i for i, name in enumerate(names)}
    tips = []
    for i, tip in enumerate(outcome.answer.tips):
        key = skills_catalog.key(tip.skill)
        if key not in order or any(skills_catalog.key(t["skill"]) == key for t in tips):
            continue
        tips.append({"skill": names[order[key]], "kind": tip.kind, "rewrite_line": tip.rewrite_line,
                     "original": by_n.get(tip.rewrite_line or 0), "rewrite": tip.rewrite, "steps": list(tip.steps),
                     "project": tip.project, "time_needed": tip.time_needed,
                     "resources": [{"name": r.name, "url": r.url} for r in tip.resources],
                     "flag": "; ".join(flags.get(i, [])) or None})
    tips.sort(key=lambda t: order[skills_catalog.key(t["skill"])])
    match.advice = tips
    runs.finish(run, outcome.problems)
    match.advice_status = "needs_review" if outcome.problems else "ready"
    match.advice_at = utcnow()
    s.commit()
