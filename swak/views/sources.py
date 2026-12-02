"""Other ways to bring a job in: import from a link, the "Send to Swak" bookmark button, and Find Jobs.

LinkedIn and JobStreet have no public job API. So:
- **Import from a link** reads the job page's JobPosting data (job_links.py).
- **Send to Swak** is a bookmark (a "bookmarklet"): clicked while reading a job
  on any site, it copies that page's title, address and text (or just the
  selected text) into Swak's /jobs/receive page, in the address after the "#",
  which never reaches any server. Nothing is saved until the person checks it
  and presses Save. It is the same as copy and paste: it reads only the page
  the person is looking at, never logs in anywhere or visits other pages.
- **Find Jobs** searches free job APIs (job_search.py).
"""
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for
from sqlalchemy import select

from .. import db, documents, extract, job_links, job_search, limits, match, parsing, runs
from ..auth import login_required
from ..dates import utcnow
from ..models import Document
from . import documents as document_views
from . import settings as settings_views

bp = Blueprint("sources", __name__)
find_bp = Blueprint("find", __name__, url_prefix="/jobs/discover")


def bookmarklet(base_url):
    """The Send to Swak button's code. It runs on the job site's page, so it is plain and short."""
    js = ("(()=>{const s=String(getSelection()).trim();"
          "const x=(s||document.body.innerText||'').slice(0,20000);"
          "const d={t:document.title.slice(0,200),u:location.href.slice(0,500),x:x};"
          f"window.open('{base_url}/jobs/receive#'+encodeURIComponent(JSON.stringify(d)),'_blank');}})()")
    return "javascript:" + js


def bookmark_values(s, user, *args):
    return {"bookmarklet": bookmarklet(current_app.config["BASE_URL"])}


document_views.new_job_ways.extend(["_way_link.html", "_way_bookmark.html"])
settings_views.sections.append(("browser-button", "_settings_bookmark.html", bookmark_values))


def existing_job(s, user, url):
    if not url:
        return None
    return s.scalar(select(Document).where(Document.user_id == user.id, Document.role == "job", Document.url == url))


# ---------- Import from a link ----------

def import_job(s, user, url, source_kind="link"):
    """Fetch a job page and save it as a job. Returns (document, what was found); raises FetchProblem.
    The caller commits. (Tests put a fake fetcher on app.extensions["http_get"] and ["resolver"].)"""
    html, final_url = job_links.fetch(url, get=current_app.extensions.get("http_get") or job_links.requests.get,
                                      resolver=current_app.extensions.get("resolver") or job_links.resolve)
    found = job_links.read_posting(html, final_url)
    try:
        parsed = parsing.parse_text(found.get("text", ""), "job")
    except parsing.ParseProblem:
        raise job_links.FetchProblem("Swak couldn't find the job description on that page. "
                                     "Copy it from the page and paste it instead.") from None
    document = documents.save(s, user, "job", parsed, title=found.get("title"), company=found.get("company"),
                              location=found.get("location"), url=url, source_kind=source_kind,
                              source_name=found.get("site"))
    return document, found


@bp.post("/jobs/import")
@login_required
def import_link():
    s = db.session()
    url = (request.form.get("link") or "").strip()
    back = redirect(url_for("jobs.new", link=url, _anchor="import"))
    if not documents.valid_url(url):
        flash("That doesn't look like a web address. It starts with https://", "error")
        return back
    problem = documents.room_problem(s, g.user, "job")
    if problem:
        flash(problem, "error")
        return back
    moment = utcnow()
    if not limits.hit(s, f"import:{g.user.id}", job_links.HOURLY_LIMIT, 3600, moment):
        s.commit()
        flash(f"You can import {job_links.HOURLY_LIMIT} links an hour. Paste the job description instead.", "error")
        return back
    s.commit()
    same = existing_job(s, g.user, url)
    if same:
        flash("You saved this job already.")
        return redirect(url_for("jobs.show", document_id=same.id))
    try:
        document, found = import_job(s, g.user, url)
    except job_links.FetchProblem as problem:
        flash(str(problem), "error")
        return back
    s.commit()
    how = "its job details" if found.get("structured") else "the page's text"
    flash(f"Imported from {found.get('site')}, using {how}. Check it below, then read its skills.")
    return redirect(url_for("jobs.show", document_id=document.id))


# ---------- Send to Swak ----------

@bp.get("/jobs/receive")
def receive():
    """The page the Send to Swak button opens. Its JavaScript fills the form from the address after "#"."""
    return render_template("receive.html")


# ---------- Find Jobs (the Discover Jobs tab of Jobs) ----------

@bp.get("/find")
def old_find():
    """Find Jobs used to be its own page; it is now the Discover Jobs tab of Jobs."""
    return redirect(url_for("find.index", **request.args))


def read_resumes(s, user):
    return [d for d in documents.listing(s, user, "resume") if match.is_read(d)]


@find_bp.get("")
@login_required
def index():
    s = db.session()
    app = current_app._get_current_object()
    query = " ".join(request.args.get("q", "").split())[:80]
    location = " ".join(request.args.get("location", "").split())[:60]
    resumes = read_resumes(s, g.user)
    resume = next((r for r in resumes if r.id == request.args.get("resume", type=int)), resumes[0] if resumes else None)
    my_skills = [skill.canonical for skill in match.live(extract.skills_of(s, resume))] if resume else []
    groups, problems = [], []
    providers = job_search.available(app, g.user)
    if not query and g.user.is_demo:
        # The demo opens on an example search of the practice board (no internet needed).
        query, providers = "analyst", ["practice"]
    if query:
        moment = utcnow()
        if not limits.hit(s, f"search:{g.user.id}", job_search.HOURLY_LIMIT, 3600, moment):
            problems.append(f"You can search {job_search.HOURLY_LIMIT} times an hour. Try again a little later.")
        else:
            for provider in providers:
                label = job_search.PROVIDERS[provider][0]
                try:
                    results, from_cache = job_search.search(s, app, provider, query, location, moment)
                except job_search.SearchProblem as problem:
                    problems.append(str(problem))
                    continue
                for result in results:
                    result["fit"] = job_search.quick_fit(result["text"], my_skills) if resume else None
                groups.append({"provider": provider, "label": label, "results": results, "cached": from_cache})
        s.commit()
    return render_template("find.html", query=query, location=location, groups=groups, problems=problems,
                           resumes=resumes, resume=resume, has_jooble=bool(app.config.get("JOOBLE_API_KEY")))


@find_bp.post("/save")
@login_required
def save():
    s = db.session()
    provider = request.form.get("provider", "")
    query, location = request.form.get("q", ""), request.form.get("location", "")
    back = redirect(url_for("find.index", q=query, location=location, resume=request.form.get("resume")))
    if provider not in job_search.PROVIDERS:
        return back
    result = next((r for r in job_search.cached(s, provider, query, location) if r["id"] == request.form.get("id")), None)
    if result is None:
        flash("That search result is gone. Search again.", "error")
        return back
    problem = documents.room_problem(s, g.user, "job")
    if problem:
        flash(problem, "error")
        return back
    document = existing_job(s, g.user, result.get("url"))
    if document is None:
        try:
            parsed = parsing.parse_text(result["title"] + "\n" + result["text"], "job")
        except parsing.ParseProblem:
            flash("This result is too short to match. Open the job post and import it from its link.", "error")
            return back
        document = documents.save(s, g.user, "job", parsed, title=result["title"], company=result.get("company"),
                                  location=result.get("location"), url=result.get("url") or None,
                                  source_kind="search", source_name=job_search.PROVIDERS[provider][0])
        s.commit()
    if request.form.get("then") == "match":
        resume = next((r for r in read_resumes(s, g.user) if r.id == request.form.get("resume", type=int)), None)
        if resume is not None:
            app = current_app._get_current_object()
            try:
                found = match.start(s, app, g.user, resume, document, utcnow())
            except runs.CantStart as problem:
                s.commit()
                flash(f"The job is saved, but the match couldn't start: {problem}", "error")
                return redirect(url_for("jobs.show", document_id=document.id))
            s.commit()
            runs.launch(app, match.work, found.id)
            return redirect(url_for("matches.show", match_id=found.id))
    flash("Saved to your jobs." + (" It is only a short snippet: import the full post from its link for a better match."
                                   if result.get("snippet_only") else ""))
    return redirect(url_for("jobs.show", document_id=document.id))


def host_of(url):
    return (urlsplit(url or "").hostname or "").removeprefix("www.")
