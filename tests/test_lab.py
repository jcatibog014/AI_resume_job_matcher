"""The Quality Lab (runs, problems, the test set) and the Admin page."""

from sqlalchemy import select

from swak import db, evals, runs
from swak.models import EvalRun, Run

from .conftest import browser, make_user, post, text, words
from .samples import RESUME


def test_only_the_admin_sees_the_lab_in_settings(app, user, admin, demo):
    for someone, _ in (user, demo):
        assert someone.get("/settings/lab").status_code == 404 and someone.get("/admin").status_code == 404
        assert someone.get("/settings/lab/tests").status_code == 404 and someone.get("/lab").status_code == 404
        assert "Quality Lab" not in text(someone.get("/home")) and "Quality Lab" not in text(someone.get("/settings/account"))
    admin_client, _ = admin
    assert admin_client.get("/settings/lab").status_code == 200 and admin_client.get("/admin").status_code == 200
    # Not in the main menu: under Settings, before the Danger Zone, and Settings lights up.
    page = text(admin_client.get("/settings/lab"))
    menu = page.split('aria-label="Main"')[1].split("</nav>")[0]
    assert "Quality Lab" not in menu and 'href="/settings" aria-current="page"' in menu
    assert '<a href="/settings/lab" aria-current="page">' in page
    assert page.index('href="/settings/lab"') < page.index('href="/settings/danger"')
    assert 'href="/settings/lab"' in text(admin_client.get("/settings/account"))
    # The old address still works.
    assert admin_client.get("/lab").location.endswith("/settings/lab")
    assert admin_client.get("/lab/tests").location.endswith("/settings/lab/tests")


def test_the_admin_sees_every_run_but_details_only_of_their_own(app, user, admin):
    client, _ = user
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    post(client, f"/documents/{resume_id}/read")
    with app.app_context():
        run_id = db.session().scalar(select(Run.id))
    admin_client, _ = admin
    page = text(admin_client.get("/settings/lab"))
    assert f"Reading #{run_id}" in page and f"/settings/lab/runs/{run_id}" not in page
    assert "runs-table" in page and 'data-label="When"' in page  # cards on a phone
    assert admin_client.get(f"/settings/lab/runs/{run_id}").status_code == 404


def test_a_run_page_shows_each_try(app, admin):
    from swak import llm
    client, _ = admin
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    bad = {"headline": "x", "skills": [{"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "made up words"}]}],
           "roles": [], "education": []}
    good = dict(bad, skills=[{"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "Wrote SQL queries"}]}])
    app.extensions["claude"] = llm.FakeClaude(script=[bad, good], practice=False)
    post(client, f"/documents/{resume_id}/read")
    with app.app_context():
        run_id = db.session().scalar(select(Run.id))
    page = words(client.get(f"/settings/lab/runs/{run_id}"))
    assert "Try 1" in page and "Fixed later" in page and "Try 2 Passed every check." in page
    problems = words(client.get("/settings/lab/problems"))
    assert "skills.#.evidence.#.quote" in problems and "Latest of yours" in problems


def test_the_test_set_in_practice_mode(app, admin):
    client, _ = admin
    response = post(client, "/settings/lab/tests", {"prompt_version": "v1", "model": "claude-opus-5-5"})
    with app.app_context():
        found = db.session().scalar(select(EvalRun))
    assert response.location.endswith(f"/settings/lab/tests/{found.id}")
    assert found.status == "done" and found.practice and len(found.results) == len(evals.CASES)
    assert found.summary["made_up"] == 0 and found.summary["grounding"] == 1.0
    page = words(client.get(f"/settings/lab/tests/{found.id}"))
    assert "Data analyst to data analyst" in page and "Average" in page
    assert "Practice" in text(client.get("/settings/lab/tests"))


def test_the_test_set_compares_prompt_versions(app, admin):
    client, _ = admin
    assert runs.prompt_versions() == ["v1", "v2"]
    post(client, "/settings/lab/tests", {"prompt_version": "v2", "model": "claude-sonnet-5-5"})
    with app.app_context():
        found = db.session().scalar(select(EvalRun))
    assert (found.prompt_version, found.model) == ("v2", "claude-sonnet-5-5")
    assert "Choose a prompt version" in text(client.get(post(client, "/settings/lab/tests", {"prompt_version": "v9", "model": "claude-opus-5-5"}).location))


def test_nobody_else_can_run_the_test_set(app, user, demo):
    for client, _ in (user, demo):
        assert post(client, "/settings/lab/tests", {"prompt_version": "v1", "model": "claude-opus-5-5"}).status_code == 404


def test_scoring_a_case():
    case = evals.Case("x", "X", "", "", resume_skills=["SQL", "Python"], job_must=["SQL"], job_nice=["dbt"],
                      fits={"SQL": "have", "dbt": ("missing", "related")}, band=(50, 90), not_had=["dbt"])
    good = {"resume_skills": ["SQL", "Python"], "job_skills": {"SQL": "must", "dbt": "nice"},
            "fits": {"SQL": "have", "dbt": "related"}, "score": 80, "attempts": 3, "quotes": [True, True],
            "first_try": True, "problems_left": 0}
    result = evals.score(case, good)
    assert (result["found"], result["fits"], result["in_band"], result["made_up"], result["passed"]) == (1.0, 1.0, True, 0, True)
    bad = dict(good, fits={"SQL": "have", "dbt": "have"}, score=95, quotes=[True, False])
    result = evals.score(case, bad)
    assert (result["fits"], result["in_band"], result["made_up"], result["grounding"], result["passed"]) == (0.5, False, 1, 0.5, False)
    assert evals.score(case, {"error": "boom", "attempts": 1})["passed"] is False


def test_the_admin_page_and_choosing_the_model(app, admin):
    client, _ = admin
    make_user(app, "bea", "Bea")
    page = words(client.get("/admin"))
    assert "Accounts" in page and "bea" in page and "Claude for Everyone" in page
    post(client, "/admin", {"model": "claude-sonnet-5-5", "prompt_version": "v2"})
    with app.app_context():
        s = db.session()
        assert (runs.current_model(s), runs.current_prompt(s)) == ("claude-sonnet-5-5", "v2")
    response = post(client, "/admin", {"model": "gpt-9", "prompt_version": "v1"})
    assert "Choose a model and a prompt" in text(client.get(response.location))
    other = browser(app, make_user(app, "carl", "Carl"))
    assert post(other, "/admin", {"model": "claude-haiku-5-5", "prompt_version": "v1"}).status_code == 404


def test_try_claude_refuses_without_a_key(app):
    result = app.test_cli_runner().invoke(args=["try-claude"])
    assert result.exit_code != 0 and "There is no ANTHROPIC_API_KEY" in result.output


def test_try_claude_with_a_scripted_claude(app):
    from swak import llm, practice
    app.extensions["claude"] = llm.FakeClaude(script=[lambda m, shape: practice.answer(shape, m)], practice=False)
    result = app.test_cli_runner().invoke(args=["try-claude", "--case", "choice"])
    assert result.exit_code == 0, result.output
    assert "Score 100 (expected 85 to 100)" in result.output and "covered  Power BI" in result.output
