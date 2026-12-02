"""The Matches pages: start a match, watch it run, and the match page that explains the score."""
from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import or_, select

from .. import budget, db, documents, extract, llm, match, pricing, runs
from ..auth import login_required
from ..dates import utcnow
from ..models import Match
from . import documents as document_views
from . import home

bp = Blueprint("matches", __name__, url_prefix="/matches")
COLUMNS = (("have", "You Have", "have"), ("related", "Related", "related"), ("missing", "Missing", "missing"))
# Later stages add to the match page: (where, template, function(s, user, match) -> dict), where = "main"
# (above the skill pieces), "after" (below them) or "side".
extras = []


def counts(items):
    tally = {"have": 0, "related": 0, "missing": 0, "covered": 0}
    for item in items:
        tally[item.fit] = tally.get(item.fit, 0) + 1
    return tally


@bp.get("")
@login_required
def index():
    s = db.session()
    return render_template("matches.html", items=match.listing(s, g.user), verdict=match.verdict)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    s = db.session()
    resumes = documents.listing(s, g.user, "resume")
    jobs = documents.listing(s, g.user, "job")
    chosen = {"resume": request.values.get("resume", type=int), "job": request.values.get("job", type=int)}
    errors = {}
    if request.method == "POST":
        resume = next((d for d in resumes if d.id == chosen["resume"]), None)
        job = next((d for d in jobs if d.id == chosen["job"]), None)
        if resume is None:
            errors["resume"] = "Choose a resume."
        if job is None:
            errors["job"] = "Choose a job."
        if not errors:
            app = current_app._get_current_object()
            moment = utcnow()
            try:
                found = match.start(s, app, g.user, resume, job, moment)
            except runs.CantStart as problem:
                s.commit()
                errors["form"] = str(problem)
            else:
                s.commit()
                runs.launch(app, match.work, found.id)
                return redirect(url_for("matches.show", match_id=found.id))
    app = current_app._get_current_object()
    resume_choices = [("", "Choose a resume")] + [(d.id, d.title) for d in resumes]
    job_choices = [("", "Choose a job")] + [(d.id, d.title + (f" at {d.company}" if d.company else "")) for d in jobs]
    return render_template("match_new.html", resumes=resumes, jobs=jobs, chosen=chosen, errors=errors,
                           resume_choices=resume_choices, job_choices=job_choices,
                           practice=llm.is_practice(app), starts_left=budget.left_today(s, app, g.user, utcnow()),
                           model_label=pricing.model(runs.current_model(s)).label), 400 if errors else 200


@bp.get("/<int:match_id>")
@login_required
def show(match_id):
    s = db.session()
    found = match.load(s, g.user, match_id)
    if match.expire_stale(s, found, utcnow()):
        s.commit()
    by_fit = {fit: [item for item in found.items if item.fit == fit] for fit in ("have", "related", "missing", "covered")}
    word, sentence = match.verdict(found.score)
    values = {"main_templates": [], "after_templates": [], "side_templates": []}
    for where, template, values_of in extras:
        values[f"{where}_templates"].append(template)
        values.update(values_of(s, g.user, found))
    match_runs = match.runs_of(s, found)
    return render_template("match.html", match=found, by_fit=by_fit, columns=COLUMNS, tally=counts(found.items),
                           verdict_word=word, verdict_sentence=sentence, extra_skills=match.extras(s, found),
                           resume_groups=documents.sections(found.resume), job_groups=documents.sections(found.job),
                           match_runs=match_runs, fit_words=match.FIT_WORDS,
                           judged_in_practice=any(r.kind == "judge" and r.practice for r in match_runs),
                           decided_words=match.DECIDED_WORDS, year_penalty=match.YEAR_PENALTY,
                           max_penalty=match.MAX_PENALTY, **values)


@bp.get("/<int:match_id>/status.json")
@login_required
def status(match_id):
    s = db.session()
    found = match.load(s, g.user, match_id)
    if match.expire_stale(s, found, utcnow()):
        s.commit()
    return jsonify(status=found.status, words=(found.step + "...") if found.step else None, attempts=0,
                   finished=found.status not in ("queued", "running"))


@bp.post("/<int:match_id>/again")
@login_required
def again(match_id):
    """Match again: the same resume and job, with their skills as they are now (no new reading)."""
    s = db.session()
    found = match.load(s, g.user, match_id)
    app = current_app._get_current_object()
    try:
        match.start(s, app, g.user, found.resume, found.job, utcnow())
    except runs.CantStart as problem:
        s.commit()
        flash(str(problem), "error")
        return redirect(url_for("matches.show", match_id=found.id))
    s.commit()
    runs.launch(app, match.work, found.id)
    return redirect(url_for("matches.show", match_id=found.id))


@bp.post("/<int:match_id>/delete")
@login_required
def delete(match_id):
    s = db.session()
    s.delete(match.load(s, g.user, match_id))
    s.commit()
    flash("The match is deleted.")
    return redirect(url_for("matches.index"))


# ---------- On a resume's or job's page, and on Home ----------

def document_matches(s, user, document):
    column = Match.resume_id if document.is_resume else Match.job_id
    found = s.scalars(select(Match).where(column == document.id).order_by(Match.score.desc().nulls_last())).all()
    return {"doc_matches": found, "verdict": match.verdict}


for role in ("resume", "job"):
    document_views.extras[role].append(("side", "_document_matches.html", document_matches))


def recent(s, user):
    found = s.scalars(select(Match).where(Match.user_id == user.id).order_by(Match.created_at.desc()).limit(6)).all()
    return {"recent_matches": found, "verdict": match.verdict}


home.panels.append(("_home_matches.html", recent))


def involving(s, document):
    return s.scalars(select(Match).where(or_(Match.resume_id == document.id, Match.job_id == document.id))).all()
