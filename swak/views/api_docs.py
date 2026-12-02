"""Settings > Developer: your Swak API keys and the API guide (in fold-out sections).
The old /api address still works: it opens this page."""
from flask import Blueprint, current_app, flash, redirect, request, session, url_for

from .. import api
from ..auth import login_required
from . import settings as settings_views

bp = Blueprint("api_docs", __name__)


@bp.get("/api")
@login_required
def index():
    return redirect(url_for("settings.page", name="developer"))


def developer_values(s, user):
    # A new key is shown once, on the page right after it is made, then it is gone (only its hash is kept).
    return {"api_keys": api.keys_of(s, user), "new_api_key": session.pop("new_api_key", None),
            "max_keys": api.MAX_KEYS, "base": current_app.config["BASE_URL"], "per_hour": api.REQUESTS_PER_HOUR}


def back():
    return redirect(url_for("settings.page", name="developer", _anchor="api-keys"))


def make_key(s, user):
    if len(api.keys_of(s, user)) >= api.MAX_KEYS:
        flash(f"You can have at most {api.MAX_KEYS} keys. Delete one you no longer use.", "error")
        return back()
    _, key = api.make_key(s, user, request.form.get("key_name"))
    s.commit()
    session["new_api_key"] = key
    return back()


def delete_key(s, user):
    for row in api.keys_of(s, user):
        if row.id == request.form.get("key_id", type=int):
            s.delete(row)
            s.commit()
            flash(f"The key \"{row.name}\" is deleted. Apps using it stop working.")
    return back()


settings_views.sections.append(("developer", "_settings_api.html", developer_values))
settings_views.sections.append(("developer", "_settings_api_guide.html", lambda s, user: {}))
settings_views.handlers.update({"api_key_new": ("developer", make_key), "api_key_delete": ("developer", delete_key)})
