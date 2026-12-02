"""Settings: your account, password, recovery code, the theme, and leaving.

The menus only navigate: the theme and Log out live here (the owner's rule).
Later stages add their own sections (the Send to Swak button, API keys)
by putting a template name in `sections`.
"""
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .. import auth, db
from ..dates import is_zone, zone_names
from ..models import User

bp = Blueprint("settings", __name__)
# Later stages add their sections: (template name, function(s, user) -> dict of values)
sections = []


def page(errors=None, form=None, status=200):
    s = db.session()
    values = {}
    for _, values_of in sections:
        values.update(values_of(s, g.user))
    return render_template("settings.html", errors=errors or {}, form=form or {}, zones=sorted(zone_names()),
                           settings_sections=[name for name, _ in sections], **values), status


@bp.route("/settings", methods=["GET", "POST"])
@auth.login_required
def index():
    if request.method == "GET":
        return page()
    s = db.session()
    action = request.form.get("action")
    user = g.user
    errors = {}

    if action == "account":
        auth.not_for_demo("The demo can't change its account.")
        name = " ".join(request.form.get("name", "").split())
        zone = request.form.get("time_zone", "")
        problem = auth.name_problem(name)
        if problem:
            errors["name"] = problem
        if not is_zone(zone):
            errors["time_zone"] = "Choose a time zone from the list."
        if errors:
            return page(errors, request.form, 400)
        user.name, user.time_zone = name or None, zone
        s.commit()
        flash("Your account is saved.")
        return redirect(url_for("settings.index", _anchor="account"))

    if action == "password":
        auth.not_for_demo("The demo can't change its password.")
        if not check_password_hash(user.password_hash, request.form.get("current_password", "")):
            errors["current_password"] = "That isn't your current password."
        problem = auth.password_problem(request.form.get("new_password", ""), request.form.get("confirm_password", ""))
        if problem:
            errors["new_password"] = problem
        if errors:
            return page(errors, {}, 400)
        auth.set_password(user, request.form["new_password"])
        s.commit()
        auth.log_in(user)  # this device stays logged in; every other one is logged out
        flash("Your password is changed. Other devices are logged out.")
        return redirect(url_for("settings.index", _anchor="account"))

    if action == "recovery":
        auth.not_for_demo("The demo has no recovery code.")
        code = auth.set_recovery_code(user)
        s.commit()
        return auth.show_recovery_code(code, "settings")

    if action == "delete":
        auth.not_for_demo("The demo is deleted by itself after 24 hours.")
        if request.form.get("confirm_username", "").strip().lower() != user.username:
            errors["confirm_username"] = "Type your username to delete your account."
            return page(errors, {}, 400)
        # ON DELETE CASCADE removes every resume, job and match with it.
        s.delete(s.get(User, user.id))
        s.commit()
        session.clear()
        flash("Your account and everything in it are deleted.")
        return redirect(url_for("auth.login"))

    handler = handlers.get(action)
    if handler:
        return handler(s, user)
    return redirect(url_for("settings.index"))


# Later stages add form actions: {"action name": function(s, user) -> response}
handlers = {}
