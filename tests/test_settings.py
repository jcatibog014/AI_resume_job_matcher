"""Settings: your name and time zone, a new recovery code, and deleting your account."""
from swak import db
from swak.models import User

from .conftest import is_logged_in, post, text


def test_saving_the_account(app, user):
    client, user_id = user
    response = post(client, "/settings", {"action": "account", "name": "  Maria   S. ", "time_zone": "Asia/Tokyo"})
    assert response.status_code == 302
    with app.app_context():
        me = db.session().get(User, user_id)
        assert (me.name, me.time_zone) == ("Maria S.", "Asia/Tokyo")
    bad = post(client, "/settings", {"action": "account", "name": "", "time_zone": "Mars/Base"})
    assert bad.status_code == 400 and "Choose a time zone from the list." in text(bad)


def test_a_new_recovery_code(user):
    client, _ = user
    response = post(client, "/settings", {"action": "recovery"})
    assert response.location.endswith("/recovery-code")
    assert "Your old recovery code no longer works." in text(client.get("/recovery-code"))


def test_deleting_the_account_needs_the_username(app, user):
    client, user_id = user
    wrong = post(client, "/settings", {"action": "delete", "confirm_username": "someone"})
    assert wrong.status_code == 400
    post(client, "/settings", {"action": "delete", "confirm_username": "Maria"})
    with app.app_context():
        assert db.session().get(User, user_id) is None
    assert not is_logged_in(client)


def test_the_demo_cannot_change_its_account(demo):
    client, _ = demo
    assert post(client, "/settings", {"action": "account", "name": "X", "time_zone": "Asia/Manila"}).status_code == 403
    assert post(client, "/settings", {"action": "delete", "confirm_username": "x"}).status_code == 403
    page = text(client.get("/settings"))
    assert "Leave the demo" in page and "Delete Your Account" not in page
