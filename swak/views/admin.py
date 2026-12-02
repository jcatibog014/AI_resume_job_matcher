"""The Admin page: the site's numbers, today's spending, and the Claude model and prompt everyone uses.

Only the admin (create-owner) sees it; everyone else gets a 404. It shows
numbers and usernames, never anyone's resumes or jobs.
"""
from datetime import timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy import func, select

from .. import budget, db, llm, pricing, runs
from ..auth import admin_required
from ..dates import utcnow
from ..models import Document, Match, UsageEntry, User

bp = Blueprint("admin", __name__)


def numbers(s, moment):
    week_ago = moment - timedelta(days=7)
    real = User.is_demo.is_(False)
    by_day = dict(s.execute(select(UsageEntry.day, func.sum(UsageEntry.cost_micros))
                            .where(UsageEntry.day > (moment - timedelta(days=7)).date()).group_by(UsageEntry.day)).all())
    days = [((moment - timedelta(days=n)).date(), int(by_day.get((moment - timedelta(days=n)).date(), 0) or 0)) for n in range(6, -1, -1)]
    return {
        "accounts": s.scalar(select(func.count()).select_from(User).where(real)),
        "new_accounts": s.scalar(select(func.count()).select_from(User).where(real, User.created_at > week_ago)),
        "demos": s.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))),
        "documents": s.scalar(select(func.count()).select_from(Document)),
        "matches_week": s.scalar(select(func.count()).select_from(Match).where(Match.created_at > week_ago)),
        "spent_today": budget.spent_today(s, moment), "cap": budget.cap_micros(current_app),
        "days": days, "week_total": sum(cost for _, cost in days),
        "demo_share": int(s.scalar(select(func.coalesce(func.sum(UsageEntry.cost_micros), 0))
                                   .where(UsageEntry.day > week_ago.date(), UsageEntry.is_demo.is_(True))) or 0),
    }


def recent_accounts(s):
    matches = select(Match.user_id, func.count().label("n")).group_by(Match.user_id).subquery()
    return s.execute(select(User.username, User.created_at, User.is_admin, func.coalesce(matches.c.n, 0))
                     .outerjoin(matches, matches.c.user_id == User.id).where(User.is_demo.is_(False))
                     .order_by(User.created_at.desc()).limit(20)).all()


@bp.route("/admin", methods=["GET", "POST"])
@admin_required
def index():
    s = db.session()
    if request.method == "POST":
        model, version = request.form.get("model"), request.form.get("prompt_version")
        if model not in pricing.MODELS or version not in runs.prompt_versions():
            flash("Choose a model and a prompt from the lists.", "error")
        else:
            runs.set_setting(s, "model", model)
            runs.set_setting(s, "prompt_version", version)
            s.commit()
            flash(f"Everyone now uses {pricing.model(model).label} with prompt {version}.")
        return redirect(url_for("admin.index"))
    app = current_app._get_current_object()
    return render_template("admin.html", n=numbers(s, utcnow()), accounts=recent_accounts(s), models=pricing.MODELS.values(),
                           versions=runs.prompt_versions(), current_model=runs.current_model(s),
                           current_prompt=runs.current_prompt(s), practice=llm.is_practice(app),
                           per_day=app.config["USER_MATCHES_PER_DAY"], demo_per_day=app.config["DEMO_MATCHES_PER_DAY"])
