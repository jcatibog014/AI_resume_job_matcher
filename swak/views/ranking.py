"""One resume, many jobs: the ranked Jobs list, and Compare (two jobs side by side)."""
from flask import g, render_template, request

from .. import db, documents, match, ranking
from ..auth import login_required
from . import documents as document_views


def chosen_resume(s, user):
    """The resume picked in "Fit for" (?resume=), else the newest one whose skills were read."""
    resumes = documents.listing(s, user, "resume")
    read = [r for r in resumes if match.is_read(r)]
    wanted = request.args.get("resume", type=int)
    return next((r for r in resumes if r.id == wanted), read[0] if read else None), resumes


def jobs_ranked(s, user, items):
    resume, resumes = chosen_resume(s, user)
    if resume is None or not items:
        return {"fit_resume": resume, "fit_resumes": resumes, "ranked": None}
    return {"fit_resume": resume, "fit_resumes": resumes, "ranked": ranking.rank(s, resume, items)}


document_views.list_values["job"].append(jobs_ranked)


@document_views.jobs_bp.get("/compare")
@login_required
def compare():
    s = db.session()
    jobs = documents.listing(s, g.user, "job")
    resume, resumes = chosen_resume(s, g.user)
    pick = lambda name, default: next((j for j in jobs if j.id == request.args.get(name, type=int)), default)  # noqa: E731
    job_a = pick("a", jobs[0] if jobs else None)
    job_b = pick("b", next((j for j in jobs if j is not job_a), None))
    table = None
    unread = [j for j in (job_a, job_b) if j is not None and not match.is_read(j)]
    if job_a and job_b and job_a is not job_b and not unread:
        table = ranking.compare(s, resume, job_a, job_b)
    scores = {}
    if resume:
        for job in (job_a, job_b):
            found = match.find(s, g.user, resume.id, job.id) if job else None
            scores[job.id if job else 0] = found
    return render_template("compare.html", jobs=jobs, job_a=job_a, job_b=job_b, resume=resume, resumes=resumes,
                           table=table, unread=unread, scores=scores, verdict=match.verdict)
