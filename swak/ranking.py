"""One resume, many jobs: rank every saved job for one resume, and compare two jobs skill by skill.

A job that has been MATCHED with the resume shows its real score. A job that
hasn't gets a free Quick fit, clearly marked as a guess: the job's skills (or,
if it hasn't been read, the catalog skills its text names) compared by name
with the resume's skills. Jobs are sorted by that number, best first.
"""
from dataclasses import dataclass

from sqlalchemy import select

from . import extract, job_search, match, skills_catalog
from .models import Match


@dataclass
class Ranked:
    job: object
    score: int | None       # the real match score, or None
    guess: int | None       # the Quick fit percent, when there is no real score
    match: object | None

    @property
    def value(self):
        return self.score if self.score is not None else self.guess


def resume_names(s, resume):
    return [skill.canonical for skill in match.live(extract.skills_of(s, resume))]


def job_names(s, job):
    skills = match.live(extract.skills_of(s, job))
    if skills:
        return [skill.canonical for skill in skills]
    return [name for name, _ in skills_catalog.find_in(" ".join(line.text for line in job.lines))]


def rank(s, resume, jobs):
    """Every job, best fit first: real scores and Quick fit guesses side by side."""
    mine = resume_names(s, resume)
    matches = {m.job_id: m for m in s.scalars(select(Match).where(Match.resume_id == resume.id))}
    ranked = []
    for job in jobs:
        found = matches.get(job.id)
        if found is not None and found.score is not None:
            ranked.append(Ranked(job, found.score, None, found))
            continue
        asked = job_names(s, job)
        fit = job_search.quick_fit(" , ".join(asked), mine) if asked else {"percent": None}
        ranked.append(Ranked(job, None, fit["percent"], found))
    # Best first; a real score before a guess of the same size; jobs with neither last.
    return sorted(ranked, key=lambda r: (r.value is None, -(r.value or 0), r.score is None))


# ---------- Compare two jobs ----------

FIT_ORDER = {"must": 0, "nice": 1, None: 2}


def compare(s, resume, job_a, job_b):
    """Rows of (skill, what job A asks, what job B asks, what you have), musts first."""
    a = {skills_catalog.key(sk.canonical): sk for sk in match.live(extract.skills_of(s, job_a))}
    b = {skills_catalog.key(sk.canonical): sk for sk in match.live(extract.skills_of(s, job_b))}
    mine = resume_names(s, resume) if resume else []
    mine_keys = {skills_catalog.key(name) for name in mine}
    rows = []
    for key in dict.fromkeys(list(a) + list(b)):
        skill = (a.get(key) or b.get(key)).canonical
        if key in mine_keys:
            you = "have"
        elif any(skills_catalog.related(name, skill) for name in mine):
            you = "related"
        else:
            you = "missing"
        rows.append({"skill": skill, "a": a[key].importance if key in a else None,
                     "b": b[key].importance if key in b else None, "you": you})
    rows.sort(key=lambda r: (min(FIT_ORDER[r["a"]], FIT_ORDER[r["b"]]), r["a"] is None or r["b"] is None, r["skill"].lower()))
    both = sum(1 for r in rows if r["a"] and r["b"])
    return {"rows": rows, "shared": both, "only_a": sum(1 for r in rows if r["a"] and not r["b"]),
            "only_b": sum(1 for r in rows if r["b"] and not r["a"])}
