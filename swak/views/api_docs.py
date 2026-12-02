"""The Swak API's guide page, and the API keys section in Settings."""
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for

from .. import api
from ..auth import login_required
from . import settings as settings_views

bp = Blueprint("api_docs", __name__)


@bp.get("/api")
@login_required
def index():
    from .. import db
    return render_template("api.html", base=current_app.config["BASE_URL"], keys=api.keys_of(db.session(), g.user),
                           per_hour=api.REQUESTS_PER_HOUR)


def keys_values(s, user):
    # A new key is shown once, on the page right after it is made, then it is gone (only its hash is kept).
    return {"api_keys": api.keys_of(s, user), "new_api_key": session.pop("new_api_key", None),
            "max_keys": api.MAX_KEYS}


def make_key(s, user):
    if len(api.keys_of(s, user)) >= api.MAX_KEYS:
        flash(f"You can have at most {api.MAX_KEYS} keys. Delete one you no longer use.", "error")
        return redirect(url_for("settings.index", _anchor="api-keys"))
    _, key = api.make_key(s, user, request.form.get("key_name"))
    s.commit()
    session["new_api_key"] = key
    return redirect(url_for("settings.index", _anchor="api-keys"))


def delete_key(s, user):
    for row in api.keys_of(s, user):
        if row.id == request.form.get("key_id", type=int):
            s.delete(row)
            s.commit()
            flash(f"The key \"{row.name}\" is deleted. Apps using it stop working.")
    return redirect(url_for("settings.index", _anchor="api-keys"))


settings_views.sections.append(("_settings_api.html", keys_values))
settings_views.handlers.update({"api_key_new": make_key, "api_key_delete": delete_key})
