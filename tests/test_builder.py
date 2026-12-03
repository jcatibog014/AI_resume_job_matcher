"""The Resume Builder: improve or create, facts only (checked), questions, edits, save with before/after, downloads."""
import io

from sqlalchemy import select

from swak import builder, db, llm, practice
from swak.models import Document, Draft, Match

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME


def add(client, role, body):
    return int(post(client, f"/{role}s/new", {"text": body}).location.rsplit("/", 1)[1])


def the_draft(app):
    with app.app_context():
        return db.session().scalar(select(Draft).order_by(Draft.id.desc()))


def improve(client, resume_id, job_id=None, title=""):
    return post(client, "/builder/improve", {"resume": resume_id, "job": job_id or "", "target_title": title})


CREATE_FORM = {
    "target_title": "Store Supervisor", "about": "Cashier who keeps a busy store running smoothly.",
    "work-1-title": "Cashier", "work-1-organization": "Puregold Cainta", "work-1-start": "2020-01", "work-1-current": "1",
    "work-1-duties": "Served about 80 customers a day\nCounted the cash drawer at closing\nTrained 3 new cashiers",
    "school-1-degree": "BS Business Administration", "school-1-school": "Rizal Technological University", "school-1-year": "2019",
    "skills": "Excel, customer service, cash handling", "languages": "English, Filipino",
}


# ---------- Improve for a job ----------

def test_improving_a_resume_for_a_job(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    response = improve(client, resume_id, job_id)
    draft = the_draft(app)
    assert response.location.endswith(f"/builder/{draft.id}") and draft.status == "ready"
    assert draft.target_title == "Data Analyst" and draft.mode == "improve"
    first_role = draft.content["experience"][0]
    assert first_role["title"] == "Data Analyst" and first_role["organization"] == "Kape Cloud Inc."
    assert all(b["sources"] for b in first_role["bullets"])
    # The job asks for dbt and Airflow; the resume doesn't show them: questions, not inventions.
    asked = {q["skill"] for q in draft.questions}
    assert {"dbt", "Airflow"} <= asked and "SQL" not in asked
    assert "dbt" not in draft.content["skills"]
    page = words(client.get(f"/builder/{draft.id}"))
    assert "Questions About the Job's Skills" in page and "Your own words, from line" in page
    assert "Save as a new resume and match" in page


def test_a_job_title_is_enough(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    improve(client, resume_id, title="Business Analyst")
    draft = the_draft(app)
    assert draft.job_id is None and draft.content["headline"] == "Business Analyst" and draft.questions == []
    assert "aims at a job title, not a saved job" in words(client.get(f"/builder/{draft.id}"))


def test_the_improve_form_needs_a_resume_and_a_target(user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    response = improve(client, resume_id)
    assert response.status_code == 400 and "Choose a saved job, or type the position you want." in text(response)
    assert "Choose the resume to improve." in text(post(client, "/builder/improve", {"target_title": "Analyst"}))


# ---------- Create from scratch ----------

def test_creating_a_resume_from_answers(app, user):
    client, _ = user
    response = post(client, "/builder/create", CREATE_FORM)
    draft = the_draft(app)
    assert response.status_code == 302 and draft.mode == "create" and draft.status == "ready"
    sections = {section for _, section, _ in draft.source}
    assert {"About You", "Job 1", "School 1", "Skills", "Languages"} <= sections
    role = draft.content["experience"][0]
    assert (role["title"], role["organization"], role["start"], role["end"]) == ("Cashier", "Puregold Cainta", "2020-01", None)
    assert [b["text"] for b in role["bullets"]][0] == "Served about 80 customers a day"
    assert draft.content["education"][0]["year"] == 2019


def test_the_create_form_explains_its_problems(user):
    client, _ = user
    empty = post(client, "/builder/create", {"target_title": "Clerk"})
    assert empty.status_code == 400 and "Tell Swak about at least one job" in text(empty)
    no_start = post(client, "/builder/create", {"target_title": "Clerk", "work-1-title": "Clerk", "work-1-duties": "Filed papers"})
    assert "Give this job its title and the month it started." in text(no_start)


# ---------- Facts only ----------

def scripted(app, *answers):
    fake = llm.FakeClaude(script=list(answers), practice=False)
    app.extensions["claude"] = fake
    return fake


def made_up(messages, shape):
    """A draft that stretches the truth: a new number, a skill the resume lacks, a new job title, a new skill."""
    answer = practice.answer(shape, messages)
    role = answer["experience"][0]
    role["title"] = "Senior Data Scientist"
    role["bullets"][0]["text"] += ", cutting costs by 40%"
    role["bullets"].append({"text": "Built ML models in TensorFlow", "sources": [7]})
    answer["skills"].append("Kubernetes")
    return answer


def test_invented_facts_are_sent_back(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    post(client, f"/documents/{job_id}/read")
    fake = scripted(app, made_up, lambda m, shape: practice.answer(shape, m))
    improve(client, resume_id, job_id)
    repair = fake.calls[1]["messages"][-1]["content"]
    assert "\"Senior Data Scientist\" isn't in the source" in repair
    assert "adds 40%, which its source lines don't say" in repair
    assert "adds TensorFlow, which the source doesn't show" in repair
    assert "Kubernetes isn't in the source" in repair
    assert the_draft(app).status == "ready"


def test_what_is_still_invented_after_the_last_try_is_dropped_or_flagged(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    post(client, f"/documents/{job_id}/read")
    scripted(app, made_up)
    improve(client, resume_id, job_id)
    draft = the_draft(app)
    assert draft.status == "needs_review"
    assert "Kubernetes" not in draft.content["skills"]  # an unshown skill is dropped
    role = draft.content["experience"][0]
    assert "isn't in the source" in role["flag"]  # the job title is flagged for the person
    assert any(b["flag"] and "TensorFlow" in b["flag"] for b in role["bullets"])
    assert "to check" in words(client.get(f"/builder/{draft.id}"))


def test_contact_details_are_never_sent_to_claude(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    improve(client, resume_id, title="Data Analyst")
    draft = the_draft(app)
    post(client, f"/builder/{draft.id}/contact", {"name": "Maria Santos", "email": "maria@example.com", "phone": "0917 123 4567"})
    fake = scripted(app, lambda m, shape: practice.answer(shape, m))
    post(client, f"/builder/{draft.id}/again")
    sent = str(fake.calls[0]["messages"]) + str(fake.calls[0]["system"])
    assert "maria@example.com" not in sent and "Maria Santos" not in sent and "0917" not in sent


# ---------- Questions and edits ----------

def test_an_answered_question_becomes_a_fact(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    improve(client, resume_id, job_id)
    draft = the_draft(app)
    k = next(i for i, q in enumerate(draft.questions) if q["skill"] == "dbt")
    data = {f"q-{k}-answer": "I built dbt models for the churn report at Kape Cloud in 2025."}
    other = next(i for i, q in enumerate(draft.questions) if q["skill"] == "Airflow")
    data[f"q-{other}-none"] = "1"
    post(client, f"/builder/{draft.id}/questions", {**data, "then": "write"})
    draft = the_draft(app)
    assert ["Your Answer: dbt"] == [section for _, section, _ in draft.source if section.startswith("Your Answer")]
    by_skill = {q["skill"]: q for q in draft.questions}
    assert by_skill["dbt"]["status"] == "answered" and by_skill["Airflow"]["status"] == "no"
    assert "dbt" in draft.content["skills"]  # now the source shows it, in the person's own words


def test_editing_the_draft(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    improve(client, resume_id, title="Data Analyst")
    draft = the_draft(app)
    bullets = draft.content["experience"][0]["bullets"]
    form = {"headline": "Data Analyst", "summary": "Analyst who loves clean data.", "skills": "SQL, Python\nExcel",
            "certifications": "", "languages": "English",
            "role-0-title": "Data Analyst", "role-0-organization": "Kape Cloud",
            "role-0-bullet-0": "Wrote clean SQL every day", "role-0-bullet-1": "", "role-0-bullet-new": "Mentored an intern"}
    for j in range(2, len(bullets)):
        form[f"role-0-bullet-{j}"] = bullets[j]["text"]
    post(client, f"/builder/{draft.id}/edit", form)
    content = the_draft(app).content
    role = content["experience"][0]
    assert content["skills"] == ["SQL", "Python", "Excel"] and content["summary"] == "Analyst who loves clean data."
    assert role["organization"] == "Kape Cloud" and role["bullets"][0]["edited"] and role["bullets"][-1]["text"] == "Mentored an intern"
    assert len(role["bullets"]) == len(bullets)  # one removed, one added
    assert "Your words" in words(client.get(f"/builder/{draft.id}"))


# ---------- Save, score before and after, downloads ----------

def test_saving_matches_the_old_and_the_new_resume(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    improve(client, resume_id, job_id)
    draft = the_draft(app)
    post(client, f"/builder/{draft.id}/save")
    draft = the_draft(app)
    with app.app_context():
        s = db.session()
        saved = s.get(Document, draft.saved_resume_id)
        before, after = s.get(Match, draft.before_match_id), s.get(Match, draft.after_match_id)
        assert saved.source_kind == "builder" and saved.title.startswith("Data Analyst resume (built")
        assert (before.resume_id, after.resume_id) == (resume_id, saved.id)
        assert before.score is not None and after.score is not None
        b, a = before.score, after.score
    page = words(client.get(f"/builder/{draft.id}"))
    assert f"Before {b}" in page and f"After {a}" in page
    assert "Resume Builder" in text(client.get("/resumes"))


def test_saving_uses_one_turn_for_both_matches(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    improve(client, resume_id, job_id)  # practice mode: free
    draft = the_draft(app)
    scripted(app, lambda m, shape: practice.answer(shape, m))
    app.config["USER_MATCHES_PER_DAY"] = 1
    post(client, f"/builder/{draft.id}/save")
    draft = the_draft(app)
    assert draft.before_match_id and draft.after_match_id  # two matches, one turn


def test_the_word_download_and_the_print_page(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    improve(client, resume_id, title="Data Analyst")
    draft = the_draft(app)
    post(client, f"/builder/{draft.id}/contact", {"name": "Maria Santos", "email": "maria@example.com"})
    response = client.get(f"/builder/{draft.id}/word")
    assert response.mimetype.endswith("wordprocessingml.document")
    assert "Maria%20Santos%20-%20Data%20Analyst.docx" in response.headers["Content-Disposition"]
    from docx import Document as WordDocument
    paragraphs = [p.text for p in WordDocument(io.BytesIO(response.data)).paragraphs]
    assert "Maria Santos" in paragraphs and any("Wrote SQL queries" in p for p in paragraphs)
    page = text(client.get(f"/builder/{draft.id}/print"))
    assert "Maria Santos" in page and "maria@example.com" in page and "data-print" in page


def test_the_builder_is_linked_from_the_match_page_and_lists_drafts(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    post(client, "/matches/new", {"resume": resume_id, "job": job_id})
    with app.app_context():
        match_id = db.session().scalar(select(Match.id))
    assert f"/builder/improve?resume={resume_id}&amp;job={job_id}" in client.get(f"/matches/{match_id}").get_data(as_text=True)
    improve(client, resume_id, job_id)
    assert "Your Drafts" in text(client.get("/builder")) and "Improved for a job" in text(client.get("/builder"))


def test_nobody_opens_another_persons_draft(app, user):
    client, _ = user
    improve(client, add(client, "resume", RESUME), title="Analyst")
    draft = the_draft(app)
    other = browser(app, make_user(app, "other", "Other Person"))
    for url in (f"/builder/{draft.id}", f"/builder/{draft.id}/word", f"/builder/{draft.id}/print"):
        assert other.get(url).status_code == 404
    assert post(other, f"/builder/{draft.id}/save").status_code == 404
    assert post(other, f"/builder/{draft.id}/delete").status_code == 404


def test_answer_lines_number_the_form():
    lines = builder.answer_lines({"about": ["Cashier"], "work": [{"title": "Cashier", "organization": "", "start": "2020-01",
                                                                  "end": None, "duties": ["Served customers"]}]})
    assert [(l.n, l.section, l.text) for l in lines] == [(1, "About You", "Cashier"), (2, "Job 1", "Cashier, 2020-01 to present"),
                                                          (3, "Job 1", "Served customers")]


LONG_LINE = ("Led the redesign of the company website using React and TypeScript, working with designers and the "
             "marketing team to plan every page; moved the old site to the new one without downtime. "
             "Wrote tests with Jest for every component and set up GitHub Actions so each change was checked "
             "before it went live, which cut the bugs reported by customers in half over six months.")


def test_a_long_resume_line_becomes_several_bullets(app, user):
    """A PDF line can be a whole paragraph. Practice mode used to copy it as one bullet, longer than a
    bullet may be (240 characters), and the draft failed after 3 tries."""
    client, _ = user
    resume = RESUME.replace("• Presented results to managers every week", "• " + LONG_LINE)
    assert len(LONG_LINE) > 240
    resume_id = add(client, "resume", resume)
    improve(client, resume_id, title="Web Developer")
    draft = the_draft(app)
    assert draft.status in ("ready", "needs_review"), draft.error
    bullets = [b for role in draft.content["experience"] for b in role["bullets"]]
    assert all(len(b["text"]) <= 240 for b in bullets)
    split = [b for b in bullets if "Jest" in b["text"] or "React and TypeScript" in b["text"]]
    assert len(split) >= 2 and len({tuple(b["sources"]) for b in split}) == 1  # same words, same line
    assert "Jest" in " ".join(b["text"] for b in bullets)  # nothing was cut off


def test_a_failed_draft_says_what_was_wrong(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)

    def too_long(messages, shape):
        answer = practice.answer(shape, messages)
        answer["experience"][0]["bullets"][1]["text"] = "Built " + "dashboards " * 30
        return answer

    scripted(app, too_long, too_long, too_long)
    improve(client, resume_id, title="Data Analyst")
    draft = the_draft(app)
    assert draft.status == "failed"
    assert draft.error == ("Claude's answer still had a problem after 3 tries: job 1, bullet 2 is longer than "
                           "240 characters. Try again.")
    assert "job 1, bullet 2 is longer than 240 characters" in words(client.get(f"/builder/{draft.id}"))
