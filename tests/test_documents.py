"""The Resumes and Jobs pages: adding by upload or paste, the line-by-line page, details, delete, privacy."""
import io

from sqlalchemy import select

from swak import db, documents
from swak.models import Document, DocLine

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME, make_pdf


def add_resume(client, **data):
    return post(client, "/resumes/new", {"text": RESUME, **data})


def add_job(client, **data):
    return post(client, "/jobs/new", {"text": JOB, **data})


def only(app, role):
    with app.app_context():
        return db.session().scalars(select(Document).where(Document.role == role)).one()


def test_pasting_a_resume_saves_numbered_lines(app, user):
    client, user_id = user
    response = add_resume(client, title="Data analyst resume")
    assert response.status_code == 302
    doc = only(app, "resume")
    assert (doc.user_id, doc.title, doc.source_kind) == (user_id, "Data analyst resume", "paste")
    assert doc.hidden == {"email": 1, "phone number": 1, "profile link": 1, "name": 1}
    page = text(client.get(response.location))
    assert "Line by Line" in page and 'id="line-1"' in page
    assert "Hidden before saving: 1 name, 1 email, 1 phone number and 1 profile link" in words(client.get(response.location))
    assert "maria.santos@example.com" not in page
    with app.app_context():
        # Nothing secret reaches the database either.
        stored = " ".join(db.session().scalars(select(DocLine.text)).all())
        assert "maria.santos" not in stored and "917 123" not in stored


def test_uploading_a_pdf(app, user):
    client, _ = user
    pdf = make_pdf([["EXPERIENCE", "Data analyst at Kape Cloud since 2023, building Power BI dashboards",
                     "SKILLS", "SQL, Python, Excel, Power BI, Tableau, Git, pandas, statistics and reporting",
                     "Presenting findings to managers and teaching teammates"]])
    response = post(client, "/resumes/new", {"file": (io.BytesIO(pdf), "Maria CV.pdf")},
                    content_type="multipart/form-data")
    assert response.status_code == 302
    doc = only(app, "resume")
    assert doc.source_kind == "pdf" and doc.source_name == "Maria CV.pdf" and doc.line_count == 5
    assert "PDF file: Maria CV.pdf" in text(client.get(response.location))


def test_a_job_takes_its_title_from_the_first_line(app, user):
    client, _ = user
    add_job(client, company="GCash", location="Taguig", url="https://jobs.example.com/123")
    job = only(app, "job")
    assert (job.title, job.company, job.location, job.url) == ("Data Analyst", "GCash", "Taguig", "https://jobs.example.com/123")
    page = text(client.get(f"/jobs/{job.id}"))
    assert "Requirements" in page and "Nice to Have" in page and "Job post" in page


def test_form_problems_are_shown(user):
    client, _ = user
    empty = post(client, "/resumes/new", {"text": "  "})
    assert empty.status_code == 400 and "Upload a file or paste the resume." in text(empty)
    short = post(client, "/jobs/new", {"text": "Data analyst wanted"})
    assert "too short to be a job description" in text(short)
    bad_link = add_job(client, url="jobs.example.com")
    assert "That doesn't look like a web address" in text(bad_link)
    scan = post(client, "/resumes/new", {"file": (io.BytesIO(make_pdf([[]])), "scan.pdf")},
                content_type="multipart/form-data")
    assert "a picture of the page (a scan)" in text(scan)


def test_lists_show_only_your_own(app, user):
    client, _ = user
    add_resume(client, title="My resume")
    add_job(client)
    other = browser(app, make_user(app, "other", "Other Person"))
    assert "My resume" not in text(other.get("/resumes"))
    assert "No Jobs Yet" in text(other.get("/jobs"))
    assert "My resume" in text(client.get("/resumes")) and "Data Analyst" in text(client.get("/jobs"))


def test_another_persons_document_is_not_found(app, user):
    client, _ = user
    add_resume(client)
    doc = only(app, "resume")
    other = browser(app, make_user(app, "other", "Other Person"))
    assert other.get(f"/resumes/{doc.id}").status_code == 404
    assert post(other, f"/resumes/{doc.id}/delete").status_code == 404
    # And a resume is not a job.
    assert client.get(f"/jobs/{doc.id}").status_code == 404


def test_editing_the_details(app, user):
    client, _ = user
    add_job(client)
    job = only(app, "job")
    post(client, f"/jobs/{job.id}/details", {"title": "Senior Data Analyst", "company": "Maya", "location": "Remote", "url": ""})
    job = only(app, "job")
    assert (job.title, job.company, job.location, job.url) == ("Senior Data Analyst", "Maya", "Remote", None)


def test_deleting_takes_the_lines_too(app, user):
    client, _ = user
    add_resume(client)
    doc = only(app, "resume")
    response = post(client, f"/resumes/{doc.id}/delete")
    assert response.location.endswith("/resumes")
    with app.app_context():
        assert db.session().scalars(select(DocLine)).first() is None


def test_an_account_can_keep_only_so_many(app, user, monkeypatch):
    client, _ = user
    monkeypatch.setitem(documents.LIMITS, "resume", 1)
    add_resume(client)
    assert "You can keep at most 1 resumes" in text(add_resume(client))
