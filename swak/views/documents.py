"""The Resumes and Jobs pages. They work the same way, so one function makes both blueprints.

- /resumes, /jobs: the list
- /resumes/new, /jobs/new: upload a file or paste the text
- /resumes/<id>, /jobs/<id>: the document as numbered lines, by section
- /<id>/details: rename (and, for a job, the company, place and link)
- /<id>/delete

Later stages add to a document's page through `extras[role]`:
(where, template name, function(s, user, document) -> dict of template values),
where "where" is "main" (above the lines), "side" (the right column) or "head" (beside the title).
"""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import auth, db, documents, parsing

extras = {"resume": [], "job": []}
# Later stages add to a list page: function(s, user, items) -> dict of template values.
list_values = {"resume": [], "job": []}
# Later stages add other ways to bring a job in, shown on the New Job page: template names.
new_job_ways = []


def page_values(s, document):
    values = {"main_templates": [], "side_templates": [], "head_templates": []}
    for where, template, values_of in extras[document.role]:
        values[f"{where}_templates"].append(template)
        values.update(values_of(s, g.user, document))
    return values


def make_blueprint(role):
    name = "resumes" if role == "resume" else "jobs"
    bp = Blueprint(name, __name__, url_prefix=f"/{name}")
    noun = "resume" if role == "resume" else "job"

    @bp.get("")
    @auth.login_required
    def index():
        s = db.session()
        items = documents.listing(s, g.user, role)
        values = {}
        for values_of in list_values[role]:
            values.update(values_of(s, g.user, items))
        from .. import match
        return render_template(f"{name}.html", items=items, role=role, verdict=match.verdict, **values)

    @bp.route("/new", methods=["GET", "POST"])
    @auth.login_required
    def new():
        s = db.session()
        form, errors = request.form, {}
        if request.method == "POST":
            problem = documents.room_problem(s, g.user, role)
            if problem:
                errors["form"] = problem
            upload = request.files.get("file")
            pasted = request.form.get("text", "")
            url = documents.valid_url(request.form.get("url")) if role == "job" else None
            if url is False:
                errors["url"] = "That doesn't look like a web address. It starts with https://"
            parsed = None
            if not errors:
                try:
                    if upload and upload.filename:
                        parsed = parsing.parse_upload(upload.filename, upload.read(), role)
                    elif pasted.strip():
                        parsed = parsing.parse_text(pasted, role)
                    else:
                        errors["text"] = f"Upload a file or paste the {noun if role == 'resume' else 'job description'}."
                except parsing.ParseProblem as problem:
                    errors["text"] = str(problem)
            if not errors:
                # A job sent with the Send to Swak button (receive.html) says so, and where it came from.
                from_bookmark = role == "job" and request.form.get("source") == "bookmark" and not (upload and upload.filename)
                if from_bookmark:
                    from ..job_links import site_of
                    source_name = site_of(url) if url else "Send to Swak"
                else:
                    source_name = upload.filename if upload and upload.filename else None
                document = documents.save(
                    s, g.user, role, parsed, title=request.form.get("title"), company=request.form.get("company"),
                    location=request.form.get("location"), url=url or None,
                    source_kind="bookmark" if from_bookmark else None, source_name=source_name)
                s.commit()
                flash(f"Saved. Swak read the {noun} into {document.line_count} numbered lines.")
                return redirect(url_for(f"{name}.show", document_id=document.id))
        status = 400 if errors else 200
        return render_template("document_new.html", role=role, form=form, errors=errors,
                               ways=new_job_ways if role == "job" else []), status

    @bp.get("/<int:document_id>")
    @auth.login_required
    def show(document_id):
        s = db.session()
        document = documents.load(s, g.user, document_id, role)
        return render_template("document.html", document=document, groups=documents.sections(document),
                               hidden_words=documents.hidden_words(document.hidden), **page_values(s, document))

    @bp.post("/<int:document_id>/details")
    @auth.login_required
    def details(document_id):
        s = db.session()
        document = documents.load(s, g.user, document_id, role)
        title = documents.clean(request.form.get("title"), documents.TITLE_MAX)
        if not title:
            flash("Give it a name.", "error")
            return redirect(url_for(f"{name}.show", document_id=document.id, _anchor="details"))
        document.title = title
        if role == "job":
            url = documents.valid_url(request.form.get("url"))
            if url is False:
                flash("That link doesn't look like a web address. It starts with https://", "error")
                return redirect(url_for(f"{name}.show", document_id=document.id, _anchor="details"))
            document.company = documents.clean(request.form.get("company"), documents.FIELD_MAX)
            document.location = documents.clean(request.form.get("location"), documents.FIELD_MAX)
            document.url = url or None
        s.commit()
        flash("Saved.")
        return redirect(url_for(f"{name}.show", document_id=document.id))

    @bp.post("/<int:document_id>/delete")
    @auth.login_required
    def delete(document_id):
        s = db.session()
        document = documents.load(s, g.user, document_id, role)
        s.delete(document)
        s.commit()
        flash(f"The {noun} is deleted.")
        return redirect(url_for(f"{name}.index"))

    return bp


resumes_bp = make_blueprint("resume")
jobs_bp = make_blueprint("job")
