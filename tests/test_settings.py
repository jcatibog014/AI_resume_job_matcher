"""Settings: your name and time zone, a new recovery code, and deleting your account."""
from swak import db
from swak.models import User

from .conftest import is_logged_in, post, text


def test_saving_the_account(app, user):
    client, user_id = user
    response = post(client, "/settings/account", {"action": "account", "name": "  Maria   S. "})
    assert response.location.endswith("/settings/account")
    response = post(client, "/settings/preferences", {"action": "preferences", "time_zone": "Asia/Tokyo"})
    assert response.location.endswith("/settings/preferences")
    with app.app_context():
        me = db.session().get(User, user_id)
        assert (me.name, me.time_zone) == ("Maria S.", "Asia/Tokyo")
    bad = post(client, "/settings/preferences", {"action": "preferences", "time_zone": "Mars/Base"})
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
    assert client.get("/settings").location.endswith("/settings/account")
    account = text(client.get("/settings/account"))
    assert "Leave the demo" in account and "Your sample account stays for 24 hours." in account
    assert "Delete Your Account" not in account  # the demo deletes itself


def test_settings_has_a_page_for_each_part(user):
    client, _ = user
    for name, heading in [("account", "Account"), ("preferences", "Preferences"), ("browser-button", "Send to Swak"),
                          ("developer", "Developer"), ("usage", "Plan and Usage")]:
        page = text(client.get(f"/settings/{name}"))
        assert f'href="/settings/{name}" aria-current="page"' in page and heading in page, name
    assert client.get("/settings/nothing").status_code == 404
    # No Danger Zone page: deleting the account is the last card of Account, and the old address opens it.
    account = text(client.get("/settings/account"))
    assert "Danger Zone" not in account and "/settings/danger" not in account
    after = account[account.index('id="delete-account"'):account.index("</main>")]
    assert account.index("Log Out") < account.index("Delete Your Account") and "<section" not in after  # the last card
    assert client.get("/settings/danger").location.endswith("/settings/account#delete-account")


def test_a_wrong_username_keeps_you_on_account(app, user):
    client, user_id = user
    wrong = post(client, "/settings/account", {"action": "delete", "confirm_username": "someone"})
    assert wrong.status_code == 400 and "Type your username to delete your account." in text(wrong)
    assert 'href="/settings/account" aria-current="page"' in text(wrong)
