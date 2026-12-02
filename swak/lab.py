"""The Quality Lab's numbers: how Claude's work went, what the checks caught, and what it cost.

Everything comes from `runs` and `run_issues` (runs.py writes them). The admin
sees the whole site's runs (to watch quality and cost), but only as numbers:
a run's details (its problems, which quote people's resumes, and Claude's raw
answer) open only for the person whose run it is. A demo sees its own runs.

A problem's path ("skills.2.evidence.0.quote") is grouped with the same path
in other items ("skills.#.evidence.#.quote"), so the Problems page shows WHICH
kind of mistake Claude makes, and how often a repair turn fixed it.
"""
import re

from sqlalchemy import case, func, select

from .models import Run, RunIssue

FINISHED = ("done", "needs_review", "failed")
LAYERS = (("schema", "Shape (the API's layer)", "The answer wasn't JSON of the right shape."),
          ("rules", "Rules (Pydantic)", "A length, range, date or must-have rule was broken."),
          ("grounding", "Grounding (the documents)", "A quote, a line or a listed skill didn't match the documents."))
KIND_WORDS = {"read": "Reading", "judge": "Judging", "advice": "Gap advice", "build": "Resume Builder"}


def scoped(query, user):
    """The admin sees every run; everyone else only their own."""
    return query if user.is_admin else query.where(Run.user_id == user.id)


def recent_runs(s, user, limit=50):
    return s.scalars(scoped(select(Run), user).order_by(Run.id.desc()).limit(limit)).all()


def problem_counts(s, user):
    """{run id: number of problems found} for the runs table."""
    query = scoped(select(RunIssue.run_id, func.count()).join(Run, Run.id == RunIssue.run_id), user)
    return dict(s.execute(query.group_by(RunIssue.run_id)).all())


def totals(s, user):
    finished = scoped(select(Run), user).where(Run.status.in_(FINISHED)).subquery()
    count, attempts, cost = s.execute(select(
        func.count(), func.coalesce(func.avg(finished.c.attempts), 0), func.coalesce(func.sum(finished.c.cost_micros), 0),
    ).select_from(finished)).one()
    with_issues = set(s.scalars(scoped(select(RunIssue.run_id).join(Run, Run.id == RunIssue.run_id), user)
                                .where(RunIssue.attempt == 1)).all())
    first_ids = s.scalars(scoped(select(Run.id), user).where(Run.status.in_(FINISHED), Run.attempts == 1)).all()
    right_first = sum(1 for run_id in first_ids if run_id not in with_issues)
    found, fixed = s.execute(scoped(select(func.count(), func.coalesce(func.sum(case((RunIssue.fixed.is_(True), 1), else_=0)), 0))
                                    .join(Run, Run.id == RunIssue.run_id), user)).one()
    return {"runs": count, "attempts": float(attempts or 0), "right_first": right_first, "cost": int(cost or 0),
            "problems": found, "fixed": int(fixed or 0)}


def pattern(path):
    """'skills.2.evidence.0.quote' -> 'skills.#.evidence.#.quote'."""
    return re.sub(r"\.\d+", ".#", path) or "(the whole answer)"


def problem_groups(s, user):
    """[(layer, [(pattern, count, fixed, an example or None), ...]), ...], most common first.
    The example message is only shown from the viewer's own runs (it can quote a resume)."""
    rows = s.execute(scoped(select(RunIssue.layer, RunIssue.path, RunIssue.message, RunIssue.fixed, Run.user_id)
                            .join(Run, Run.id == RunIssue.run_id), user).order_by(RunIssue.id.desc())).all()
    groups = {}
    for layer, path, message, fixed, owner in rows:
        entry = groups.setdefault(layer, {}).setdefault(pattern(path), [0, 0, None])
        entry[0] += 1
        entry[1] += 1 if fixed else 0
        if entry[2] is None and owner == user.id:
            entry[2] = message
    out = []
    for layer, _, _ in LAYERS:
        found = groups.get(layer, {})
        out.append((layer, sorted(((key, n, done, example) for key, (n, done, example) in found.items()),
                                  key=lambda row: (-row[1], row[0]))))
    return out
