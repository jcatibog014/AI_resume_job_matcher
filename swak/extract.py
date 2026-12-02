"""Reading a document's skills with Claude: the structured extraction lesson.

    start_read()  checks the limits and makes a queued Run. The caller commits,
                  then calls runs.launch(app, read_work, run.id).
    read()        the work itself, also used inside a match (match.py) when its
                  resume or job hasn't been read yet.

Claude gets the document as numbered lines (parsing.numbered) and answers
in the shape of schema.ResumeProfile or schema.JobProfile. The answer goes
through the three layers (runs.ask_and_check) and is then saved:

- each skill becomes a Skill row with its evidence (and whether each quote
  was found), its canonical name from the catalog, and a flag if a check
  still doubted it after the last repair;
- two skills that are the same skill ("Postgres" and "PostgreSQL") are
  merged into one, their evidence joined;
- the rest goes in Document.profile, and a resume's months of experience
  are worked out by CODE from its roles (checks.experience_months).

A document is read once; every match after that reuses its skills.
"""
from sqlalchemy import delete, select

from . import budget, checks, documents, llm, parsing, runs, schema, skills_catalog
from .dates import utcnow
from .models import Document, Run, Skill, User

SHAPES = {"resume": schema.ResumeProfile, "job": schema.JobProfile}
OUTPUT_GUESS = {"resume": 2_500, "job": 1_800}   # output tokens we expect, thinking included
PROMPT_NAMES = {"resume": "read_resume", "job": "read_job"}


def system_blocks(version, role):
    return [{"type": "text", "text": runs.prompt(version, PROMPT_NAMES[role])}]


def build_messages(document, lines, read_on):
    """The first user message: the document (cached) and then what to do with it."""
    kind = "resume" if document.role == "resume" else "job post"
    block = f"<document kind=\"{kind}\">\n{parsing.numbered(lines)}\n</document>"
    facts = [f"Today is {read_on.isoformat()}."]
    if document.role == "job":
        facts += [f"The person saved it as: {document.title}"
                  + (f", at {document.company}" if document.company else "")
                  + (f", in {document.location}" if document.location else "") + "."]
    facts.append(f"Read this {kind} and answer in the JSON shape you were given.")
    return [{"role": "user", "content": [
        {"type": "text", "text": block, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "\n".join(facts)},
    ]}]


def estimate(app, s, document, model=None, version=None):
    model, version = model or runs.current_model(s), version or runs.current_prompt(s)
    return runs.estimate(app, model, system_blocks(version, document.role),
                         build_messages(document, documents.as_lines(document), utcnow().date()),
                         SHAPES[document.role], OUTPUT_GUESS[document.role])


def is_busy(s, document, moment):
    latest = runs.latest(s, document_id=document.id, kind="read")
    return document.read_status in ("queued", "running") and not runs.is_stale(latest, moment)


def expire_stale(s, document, moment):
    """A read that stopped without finishing (the server restarted mid-way) is marked failed."""
    latest = runs.latest(s, document_id=document.id, kind="read")
    if document.read_status in ("queued", "running") and runs.is_stale(latest, moment):
        document.read_status = "failed"
        if latest is not None and latest.status in ("queued", "running"):
            runs.fail(latest, "stopped", "The reading stopped before it finished (the server restarted). Try again.")
        return True
    return False


def start_read(s, app, user, document, moment):
    """Check the limits and make a queued Run. The caller commits, then launches read_work."""
    if is_busy(s, document, moment):
        raise runs.CantStart("Swak is reading this already.")
    try:
        guess = estimate(app, s, document)
        budget.check(s, app, user, moment, guess)
    except llm.LLMError as error:
        raise runs.CantStart(error.message) from error
    except budget.OverBudget as error:
        raise runs.CantStart(str(error)) from error
    run = runs.new_run(s, app, user, "read", moment, document_id=document.id, estimate=guess)
    document.read_status = "queued"
    return run


def read_work(app, run_id):
    """Background work for a read started on its own (a document's "Read the skills" button)."""
    s = runs.session_for(app)
    try:
        run = s.get(Run, run_id)
        if run is not None and run.status == "queued":
            read(s, app, run)
    except Exception:
        s.rollback()
        run = s.get(Run, run_id)
        if run is not None and run.status in ("queued", "running"):
            runs.fail(run, "crash", "Something went wrong on our side while reading. Try again.")
            document = s.get(Document, run.document_id)
            if document is not None:
                document.read_status = "failed"
            s.commit()
        raise
    finally:
        s.close()


def read(s, app, run, client=None):
    """Read run.document_id with Claude and save what was found. Returns True if it worked."""
    document = s.get(Document, run.document_id)
    runs.begin(s, run)
    document.read_status = "running"
    s.commit()
    lines = documents.as_lines(document)
    read_on = utcnow().date()
    shape = SHAPES[document.role]

    def review(answer, found):
        if document.role == "resume":
            return checks.review_resume(answer, lines, read_on, found)
        return checks.review_job(answer, lines, found)

    outcome = runs.run_loop(s, app, run, system_blocks(run.prompt_version, document.role),
                            build_messages(document, lines, read_on), shape, review, client)
    if outcome.error is not None:
        run.attempts = outcome.attempts
        runs.fail(run, outcome.error.code, outcome.error.message)
        document.read_status = "failed"
        s.commit()
        return False
    if outcome.answer is None:
        runs.fail(run, "shape", "Claude's answer never had the right shape, even after "
                  f"{runs.MAX_ATTEMPTS - 1} tries to fix it. The Quality Lab lists the problems.")
        document.read_status = "failed"
        s.commit()
        return False
    save(s, document, run, outcome.answer, outcome.problems, outcome.found, read_on)
    runs.finish(run, outcome.problems)
    document.read_status = "needs_review" if outcome.problems else "ready"
    s.commit()
    return True


def save(s, document, run, answer, problems, found, read_on):
    """Replace the document's skills and profile with this answer's. Doubtful skills carry their flag."""
    s.execute(delete(Skill).where(Skill.document_id == document.id))
    flags = runs.flags_by_item(problems, "skills")
    kept = {}
    position = 0
    for i, entry in enumerate(answer.skills):
        evidence = [{"line": e.line, "quote": e.quote, "found": found.get(("skills", i, j))}
                    for j, e in enumerate(entry.evidence)]
        name = skills_catalog.canonical(entry.name)
        twin = kept.get(skills_catalog.key(name))
        if twin is not None:
            # The same skill twice ("Postgres" and "PostgreSQL"): one skill, both proofs.
            twin.evidence = (twin.evidence + [e for e in evidence if e not in twin.evidence])[:4]
            if getattr(entry, "importance", None) == "must":
                twin.importance = "must"
            continue
        skill = Skill(document_id=document.id, run_id=run.id, position=position, name=entry.name[:80],
                      canonical=name[:80], category=entry.category, importance=getattr(entry, "importance", None),
                      evidence=evidence, flag="; ".join(flags.get(i, [])) or None)
        s.add(skill)
        kept[skills_catalog.key(name)] = skill
        position += 1
    if document.role == "resume":
        roles = [{"title": r.title, "organization": r.organization, "start": r.start, "end": r.end,
                  "line": r.evidence[0].line} for r in answer.roles]
        document.profile = {
            "headline": answer.headline, "roles": roles,
            "education": [{"degree": e.degree, "school": e.school, "year": e.year, "line": e.evidence[0].line}
                          for e in answer.education],
        }
        document.experience_months = checks.experience_months(roles, read_on)
    else:
        document.profile = {"title": answer.title, "company": answer.company, "location": answer.location,
                            "seniority": answer.seniority, "min_years": answer.min_years}
        # Fill in what the person left empty when saving the job; never overwrite what they typed.
        document.company = document.company or (answer.company or "")[:120] or None
        document.location = document.location or (answer.location or "")[:120] or None
    document.read_at = utcnow()


# ---------- For pages ----------

def skills_of(s, document):
    return s.scalars(select(Skill).where(Skill.document_id == document.id).order_by(Skill.position)).all()


def user_of(s, document):
    return s.get(User, document.user_id)
