"""Close the Gaps: one tip per gap, rewrites that add nothing new, and only links from the allowed sites."""
from swak import advice, db, llm, practice
from swak.models import Match, Run
from sqlalchemy import select

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME


def setup_match(client):
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    job_id = int(post(client, "/jobs/new", {"text": JOB}).location.rsplit("/", 1)[1])
    return int(post(client, "/matches/new", {"resume": resume_id, "job": job_id}).location.rsplit("/", 1)[1])


def get_match(app, match_id):
    with app.app_context():
        return db.session().get(Match, match_id)


def tip(skill, kind="learn", **fields):
    base = {"skill": skill, "kind": kind, "rewrite_line": None, "rewrite": None, "steps": ["Do one thing."],
            "project": None, "time_needed": None, "resources": []}
    if kind == "show":
        base.update(steps=[])
    base.update(fields)
    return base


GAPS = ["Communication", "dbt", "Airflow", "A/B Testing"]  # what the practice match leaves missing or related


def test_practice_advice_for_every_gap(app, user):
    client, _ = user
    match_id = setup_match(client)
    page = words(client.get(f"/matches/{match_id}"))
    assert "Close the Gaps" in page and "Get advice" in page
    post(client, f"/matches/{match_id}/advice")
    found = get_match(app, match_id)
    assert found.advice_status == "ready"
    assert [t["skill"] for t in found.advice] == GAPS
    ab = next(t for t in found.advice if t["skill"] == "A/B Testing")
    assert ab["kind"] == "show" and ab["original"] == "BS Statistics, University of the Philippines Diliman, 2021"
    page = words(client.get(f"/matches/{match_id}"))
    assert "Only use this if it is true." in page and "Learn it" in page and "Show it" in page


def test_a_rewrite_that_adds_numbers_or_skills_is_sent_back(app, user):
    client, _ = user
    match_id = setup_match(client)
    bad = {"tips": [tip("Communication"), tip("dbt"), tip("Airflow"),
                    tip("A/B Testing", "show", rewrite_line=9,
                        rewrite="Automated a monthly report with Python and Spark, saving 40 hours a month")]}
    good = {"tips": [tip("Communication"), tip("dbt"), tip("Airflow"),
                     tip("A/B Testing", "show", rewrite_line=9,
                         rewrite="Automated a monthly report with Python and pandas, saving 6 hours a month, A/B testing it")]}
    fake = llm.FakeClaude(script=[bad, good], practice=False)
    app.extensions["claude"] = fake
    post(client, f"/matches/{match_id}/advice")
    repair = fake.calls[1]["messages"][-1]["content"]
    assert "the rewrite adds 40, which line 9 doesn't say" in repair
    assert "the rewrite adds Spark, which the resume doesn't show" in repair
    assert get_match(app, match_id).advice_status == "ready"


def test_links_off_the_allowed_list_are_removed_quietly(app, user):
    client, _ = user
    match_id = setup_match(client)
    answer = {"tips": [tip("Communication", resources=[{"name": "Made up", "url": "https://best-courses.example/comm"},
                                                         {"name": "Khan Academy", "url": "https://www.khanacademy.org/"}]),
                       tip("dbt", resources=[{"name": "Plain http", "url": "http://docs.getdbt.com/"}]),
                       tip("Airflow"), tip("A/B Testing")]}
    fake = llm.FakeClaude(script=[answer], practice=False)
    app.extensions["claude"] = fake
    post(client, f"/matches/{match_id}/advice")
    assert len(fake.calls) == 1  # no repair turn for a link: it is just dropped
    tips = {t["skill"]: t for t in get_match(app, match_id).advice}
    assert tips["Communication"]["resources"] == [{"name": "Khan Academy", "url": "https://www.khanacademy.org/"}]
    assert tips["dbt"]["resources"] == []
    assert "best-courses" not in text(client.get(f"/matches/{match_id}"))


def test_every_gap_needs_a_tip(app, user):
    client, _ = user
    match_id = setup_match(client)
    fake = llm.FakeClaude(script=[{"tips": [tip("Communication")]},
                                  lambda m, shape: practice.answer(shape, m)], practice=False)
    app.extensions["claude"] = fake
    post(client, f"/matches/{match_id}/advice")
    assert "these gaps have no tip: dbt, Airflow, A/B Testing" in fake.calls[1]["messages"][-1]["content"]


def test_the_allowed_sites():
    assert advice.site_allowed("https://learn.microsoft.com/en-us/training/")
    assert advice.site_allowed("https://www.kaggle.com/learn")
    assert not advice.site_allowed("http://kaggle.com/learn")
    assert not advice.site_allowed("https://kaggle.com.evil.example/learn")
    assert not advice.site_allowed("javascript:alert(1)")


def test_advice_counts_a_turn_and_matching_again_clears_it(app, user):
    client, _ = user
    match_id = setup_match(client)
    post(client, f"/matches/{match_id}/advice")
    assert get_match(app, match_id).advice
    post(client, f"/matches/{match_id}/again")
    found = get_match(app, match_id)
    assert found.advice == [] and found.advice_status == "none"
    with app.app_context():
        assert "advice" in [r.kind for r in db.session().scalars(select(Run))]


def test_a_failed_advice_says_why(app, user):
    client, _ = user
    match_id = setup_match(client)
    app.extensions["claude"] = llm.FakeClaude(script=[llm.LLMError("rate_limit", "Claude is getting too many requests.")],
                                              practice=False)
    post(client, f"/matches/{match_id}/advice")
    assert "Claude is getting too many requests." in text(client.get(f"/matches/{match_id}"))


def test_nobody_asks_for_advice_on_another_persons_match(app, user):
    client, _ = user
    match_id = setup_match(client)
    other = browser(app, make_user(app, "other", "Other Person"))
    assert post(other, f"/matches/{match_id}/advice").status_code == 404
    assert other.get(f"/matches/{match_id}/advice-status.json").status_code == 404
