"""The Quality Lab (admin, and the demo's samples): runs, problems, and the test set."""
import json

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select

from .. import db, evals, lab, llm, pricing, runs
from ..auth import login_required
from ..dates import utcnow
from ..models import Document, EvalRun, Run

bp = Blueprint("lab", __name__)
TABS = (("lab.index", "Runs"), ("lab.problems", "Problems"), ("lab.tests", "Test Set"))


@bp.before_request
@login_required
def lab_users_only():
    """The Lab is for the admin (who runs the site) and for the demo (to show what it looks like)."""
    if not (g.user.is_admin or g.user.is_demo):
        abort(404)


def tab_data():
    return {"tabs": TABS, "here": request.endpoint}


@bp.get("/lab")
def index():
    s = db.session()
    return render_template("lab_runs.html", runs=lab.recent_runs(s, g.user), totals=lab.totals(s, g.user),
                           problems=lab.problem_counts(s, g.user), kinds=lab.KIND_WORDS, **tab_data())


@bp.get("/lab/runs/<int:run_id>")
def run(run_id):
    s = db.session()
    found = s.get(Run, run_id)
    if found is None or found.user_id != g.user.id:
        abort(404)  # a run's details quote someone's resume: only its owner sees them
    try:
        pretty = json.dumps(json.loads(found.raw_output), indent=2, ensure_ascii=False) if found.raw_output else None
    except ValueError:
        pretty = found.raw_output  # broken JSON: show it as it came
    by_attempt = {}
    for issue in found.issues:
        by_attempt.setdefault(issue.attempt, []).append(issue)
    document = s.get(Document, found.document_id) if found.document_id else None
    return render_template("lab_run.html", run=found, document=document, raw=pretty, by_attempt=by_attempt,
                           layers={key: name for key, name, _ in lab.LAYERS}, model=pricing.model(found.model),
                           kinds=lab.KIND_WORDS, **tab_data())


@bp.get("/lab/problems")
def problems():
    s = db.session()
    return render_template("lab_problems.html", groups=lab.problem_groups(s, g.user), layers=lab.LAYERS, **tab_data())


def eval_runs(s):
    query = select(EvalRun).order_by(EvalRun.id.desc())
    if not g.user.is_admin:
        query = query.where(EvalRun.user_id == g.user.id)
    return s.scalars(query).all()


@bp.get("/lab/tests")
def tests():
    s = db.session()
    evals.expire_stale(s, utcnow())
    s.commit()
    found = eval_runs(s)
    app = current_app._get_current_object()
    return render_template("lab_tests.html", cases=evals.CASES, runs=found, versions=runs.prompt_versions(),
                           models=pricing.MODELS.values(), practice=llm.is_practice(app),
                           current_model=runs.current_model(s), current_prompt=runs.current_prompt(s),
                           estimate=evals.estimate(runs.current_model(s)),
                           running=any(r.status in ("queued", "running") for r in found), **tab_data())


@bp.post("/lab/tests")
def start_tests():
    app = current_app._get_current_object()
    if not g.user.is_admin and not llm.is_practice(app):
        abort(403, "Only the admin can run the test set: it costs real Claude calls.")
    s = db.session()
    try:
        found = evals.start(s, app, g.user, request.form.get("prompt_version", ""), request.form.get("model", ""), utcnow())
    except runs.CantStart as problem:
        flash(str(problem), "error")
        return redirect(url_for("lab.tests"))
    s.commit()
    runs.launch(app, evals.work, found.id)
    return redirect(url_for("lab.test_run", run_id=found.id))


def load_eval(s, run_id):
    found = s.get(EvalRun, run_id)
    if found is None or (found.user_id != g.user.id and not g.user.is_admin):
        abort(404)
    return found


@bp.get("/lab/tests/<int:run_id>")
def test_run(run_id):
    s = db.session()
    found = load_eval(s, run_id)
    by_case = {result["case"]: result for result in found.results or []}
    return render_template("lab_test_run.html", run=found, cases=evals.CASES, by_case=by_case,
                           model=pricing.model(found.model), **tab_data())


@bp.get("/lab/tests/<int:run_id>/status.json")
def test_status(run_id):
    s = db.session()
    found = load_eval(s, run_id)
    return jsonify(status=found.status, attempts=0, words=f"{len(found.results or [])} of {len(evals.CASES)} cases done...",
                   finished=found.status not in ("queued", "running"))
