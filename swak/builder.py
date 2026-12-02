"""The Resume Builder: improve a resume for a position, or create one from the person's answers.

Two ways in, one way through:

- **improve**: one of the person's resumes (already numbered lines, contact details hidden);
- **create**: a guided form (about you, jobs, schooling, skills, ...) turned into numbered lines.

Either way the lines are the SOURCE, copied onto the Draft so every bullet can
always show the line it came from. Claude writes a ResumeDraft (schema.py)
aimed at the target: a saved job (its must-have and nice-to-have skills) or
just a job title. The rule is FACTS ONLY, and code checks it (`review`, layer 3):

- every bullet cites 1-3 source lines, and may not add a NUMBER those lines don't
  have ("cut costs by 30%" from nothing) or a catalog SKILL the source doesn't show;
- job titles, employers, schools and certificates must be written as the source
  writes them, and every start and end year must be in the source;
- the skills list holds only skills the source shows;
- a question is only asked about a skill the source does NOT show.

Problems go back to Claude (the same repair loop as everything else). What is
still wrong after the last try is handled the safe way: an unshown skill,
certificate or language is dropped; a doubtful bullet or job is kept but
flagged for the person to check.

A job skill the source doesn't show becomes a QUESTION ("Do you have Tableau?
Tell how you used it."). The person's answer is added to the source as a new
line, and "Write again" uses it. Nothing is made up; the person fills the gaps.

Then the person edits any section, saves the draft as a new resume (which also
matches the old and the new resume against the job: the score before and
after), or downloads it as a Word file or prints it to PDF. Their name and
contact details are typed on the draft page and only used for the downloads:
they are never sent to Claude.
"""
import copy
import io
import re

from flask import abort
from sqlalchemy import select

from . import budget, checks, documents, extract, match, parsing, pricing, runs, schema, skills_catalog
from .dates import utcnow
from .models import Document, Draft, Match, User
from .schema import Problem

MODES = ("improve", "create")
WORK_SLOTS, SCHOOL_SLOTS, PROJECT_SLOTS = 3, 2, 2
OUTPUT_GUESS = 3_000
LIMITS = {"user": 20, "demo": 6}
TEXT_MAX = 1_500
NUMBER = re.compile(r"\d+(?:[.,]\d+)?%?")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
CONTACT_FIELDS = (("name", "Your name", 80), ("email", "Email", 120), ("phone", "Phone", 40),
                  ("place", "City", 80), ("link", "LinkedIn or portfolio link", 200))


# ---------- The create form's answers ----------

def clean(text, limit=200):
    return " ".join((text or "").split())[:limit]


def clean_lines(text, limit=TEXT_MAX):
    """A textarea's lines, without bullets and blank lines."""
    out = []
    for line in (text or "")[:limit].splitlines():
        line = re.sub(r"^\s*[•*\-–]\s*", "", line).strip()
        if line:
            out.append(clean(line, 240))
    return out


def month(text):
    """'2024-03' from a month box (or None)."""
    text = (text or "").strip()
    return text if re.fullmatch(r"(19|20)\d\d-(0[1-9]|1[0-2])", text) else None


def answers_from(form):
    """The create form -> (answers, errors). Empty blocks are left out."""
    errors = {}
    answers = {"about": clean_lines(form.get("about"), 600), "work": [], "education": [], "projects": [],
               "skills": clean(form.get("skills"), 600), "certifications": clean_lines(form.get("certifications"), 600),
               "languages": clean(form.get("languages"), 200)}
    for k in range(1, WORK_SLOTS + 1):
        title, org = clean(form.get(f"work-{k}-title"), 100), clean(form.get(f"work-{k}-organization"), 100)
        duties = clean_lines(form.get(f"work-{k}-duties"))
        start, end = month(form.get(f"work-{k}-start")), month(form.get(f"work-{k}-end"))
        current = bool(form.get(f"work-{k}-current"))
        if not (title or org or duties):
            continue
        if not title or not start:
            errors[f"work-{k}"] = "Give this job its title and the month it started."
        elif end and end < start and not current:
            errors[f"work-{k}"] = "It ends before it starts."
        answers["work"].append({"title": title, "organization": org, "start": start, "end": None if current else end,
                                "duties": duties})
    for k in range(1, SCHOOL_SLOTS + 1):
        degree, school, year = clean(form.get(f"school-{k}-degree"), 120), clean(form.get(f"school-{k}-school"), 120), clean(form.get(f"school-{k}-year"), 4)
        if degree or school:
            answers["education"].append({"degree": degree or "Studies", "school": school,
                                         "year": year if year.isdigit() else ""})
    for k in range(1, PROJECT_SLOTS + 1):
        name, details = clean(form.get(f"project-{k}-name"), 100), clean_lines(form.get(f"project-{k}-details"))
        if name or details:
            answers["projects"].append({"name": name or "Project", "details": details})
    if not (answers["work"] or answers["education"] or answers["projects"] or answers["about"]):
        errors["form"] = "Tell Swak about at least one job, school or project, or a few lines about you."
    return answers, errors


def answer_lines(answers):
    """The answers as numbered source lines: what Claude reads and every bullet cites."""
    rows = []

    def add(section, text):
        if text:
            rows.append(parsing.Line(len(rows) + 1, section, text))

    for text in answers.get("about", []):
        add("About You", text)
    for k, work in enumerate(answers.get("work", []), start=1):
        when = f"{work['start']} to {work['end'] or 'present'}"
        add(f"Job {k}", ", ".join(part for part in (work["title"], work["organization"], when) if part))
        for duty in work["duties"]:
            add(f"Job {k}", duty)
    for k, school in enumerate(answers.get("education", []), start=1):
        add(f"School {k}", ", ".join(part for part in (school["degree"], school["school"], school["year"]) if part))
    if answers.get("skills"):
        add("Skills", answers["skills"])
    for text in answers.get("certifications", []):
        add("Certificates", text)
    for k, project in enumerate(answers.get("projects", []), start=1):
        add(f"Project {k}", project["name"])
        for detail in project["details"]:
            add(f"Project {k}", detail)
    if answers.get("languages"):
        add("Languages", answers["languages"])
    return rows


# ---------- The source and the target ----------

def build_source(s, draft):
    """[[n, section, text]]: the resume's lines (improve) or the answers' lines (create), then every answered question."""
    if draft.mode == "improve":
        resume = s.get(Document, draft.resume_id) if draft.resume_id else None
        if resume is None:
            raise runs.CantStart("The resume this draft improves was deleted. Start a new draft.")
        rows = [parsing.Line(row.n, parsing.label(row.section), row.text) for row in resume.lines]
    else:
        rows = answer_lines(draft.answers or {})
    for question in draft.questions or []:
        if question.get("status") == "answered" and question.get("answer"):
            rows.append(parsing.Line(len(rows) + 1, f"Your Answer: {question['skill']}", question["answer"]))
    return [[row.n, row.section, row.text] for row in rows]


def lines_of(draft):
    return [parsing.Line(n, section, text) for n, section, text in draft.source or []]


def target_skills(s, draft):
    """(must-haves, nice-to-haves) of the target job, or ([], []) for a job title only."""
    job = s.get(Document, draft.job_id) if draft.job_id else None
    if job is None:
        return [], []
    skills = match.live(extract.skills_of(s, job))
    return ([sk.canonical for sk in skills if sk.importance != "nice"], [sk.canonical for sk in skills if sk.importance == "nice"])


def system_blocks(version):
    return [{"type": "text", "text": runs.prompt(version, "build")}]


def build_messages(draft, lines, must, nice):
    kind = "resume" if draft.mode == "improve" else "answers"
    block = "<source kind=\"" + kind + "\">\n" + "\n".join(f"[{l.n}] ({l.section}) {l.text}" for l in lines) + "\n</source>"
    target = [f"Position: {draft.target_title}"]
    if must:
        target.append("Must-have skills: " + ", ".join(must))
    if nice:
        target.append("Nice to have: " + ", ".join(nice))
    if not (must or nice):
        target.append("(No job post: aim at what this position usually needs, using only the source's facts.)")
    ask = "<target>\n" + "\n".join(target) + "\n</target>\nWrite the resume for this position."
    return [{"role": "user", "content": [
        {"type": "text", "text": block, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ask},
    ]}]


# ---------- Layer 3: facts only ----------

def review(answer, lines, found):
    """Every fact in the draft must come from the source lines. Returns the problems."""
    by_n = {line.n: line for line in lines}
    all_text = " ".join(line.text for line in lines)
    every = checks.normal(all_text)
    shown = {skills_catalog.key(name) for name, _ in skills_catalog.find_in(all_text)}
    problems = []

    def cited(path, numbers):
        missing = [n for n in numbers if n not in by_n]
        if missing:
            problems.append(Problem("grounding", path, f"there is no source line {missing[0]}; the source has lines 1 to {len(lines)}"))
        return " ".join(by_n[n].text for n in numbers if n in by_n)

    def adds_nothing(path, text, base):
        new_numbers = sorted(set(NUMBER.findall(text)) - set(NUMBER.findall(base)))
        if new_numbers:
            problems.append(Problem("grounding", path, f"adds {', '.join(new_numbers)}, which its source lines don't say"))
        added = sorted({name for name, _ in skills_catalog.find_in(text) if skills_catalog.key(name) not in shown})
        if added:
            problems.append(Problem("grounding", path, f"adds {', '.join(added)}, which the source doesn't show"))

    def in_source(words):
        return not words or checks.normal(words) in every

    def is_shown(skill):
        return skills_catalog.key(skills_catalog.canonical(skill)) in shown or in_source(skill)

    cited("summary_sources", answer.summary_sources)
    adds_nothing("summary", answer.summary, all_text)
    for i, skill in enumerate(answer.skills):
        if not is_shown(skill):
            problems.append(Problem("grounding", f"skills.{i}", f"{skill} isn't in the source; list only skills it shows"))
    for i, role in enumerate(answer.experience):
        cited(f"experience.{i}.sources", role.sources)
        if not in_source(role.title):
            problems.append(Problem("grounding", f"experience.{i}.title", f"\"{role.title}\" isn't in the source; write the title as the source does"))
        if not in_source(role.organization):
            problems.append(Problem("grounding", f"experience.{i}.organization", f"\"{role.organization}\" isn't in the source"))
        for when, value in (("start", role.start), ("end", role.end)):
            if value and value[:4] not in all_text:
                problems.append(Problem("grounding", f"experience.{i}.{when}", f"the year {value[:4]} isn't in the source"))
        for j, bullet in enumerate(role.bullets):
            base = cited(f"experience.{i}.bullets.{j}.sources", bullet.sources)
            adds_nothing(f"experience.{i}.bullets.{j}.text", bullet.text, base)
            found[("experience", i, j)] = all(n in by_n for n in bullet.sources)
    for i, school in enumerate(answer.education):
        cited(f"education.{i}.sources", school.sources)
        words = [w for w in re.findall(r"[A-Za-z]{3,}", school.degree)]
        if words and sum(1 for w in words if w.lower() in every) < len(words) / 2:
            problems.append(Problem("grounding", f"education.{i}.degree", f"\"{school.degree}\" isn't in the source"))
        if not in_source(school.school):
            problems.append(Problem("grounding", f"education.{i}.school", f"\"{school.school}\" isn't in the source"))
        if school.year and str(school.year) not in all_text:
            problems.append(Problem("grounding", f"education.{i}.year", f"the year {school.year} isn't in the source"))
    for part in ("certifications", "languages"):
        for i, value in enumerate(getattr(answer, part)):
            if not is_shown(value):
                problems.append(Problem("grounding", f"{part}.{i}", f"\"{value}\" isn't in the source"))
    for i, project in enumerate(answer.projects):
        if not in_source(project.name):
            problems.append(Problem("grounding", f"projects.{i}.name", f"\"{project.name}\" isn't in the source"))
        for j, bullet in enumerate(project.bullets):
            base = cited(f"projects.{i}.bullets.{j}.sources", bullet.sources)
            adds_nothing(f"projects.{i}.bullets.{j}.text", bullet.text, base)
    for i, question in enumerate(answer.questions):
        if is_shown(question.skill):
            problems.append(Problem("rules", f"questions.{i}", f"the source already shows {question.skill}; ask only about what it doesn't"))
    return problems


# ---------- From the answer to the draft ----------

def flags_under(problems, prefix):
    return "; ".join(p.message for p in problems if p.path == prefix or p.path.startswith(prefix + ".")) or None


def bullet_of(bullet, by_n, problems, path):
    base = " ".join(by_n[n].text for n in bullet.sources if n in by_n)
    single = by_n[bullet.sources[0]].text if len(bullet.sources) == 1 and bullet.sources[0] in by_n else None
    return {"text": bullet.text, "sources": list(bullet.sources), "edited": False,
            "changed": single is None or checks.normal(single) != checks.normal(bullet.text),
            "flag": flags_under(problems, path), "base": base[:400]}


def content_from(answer, lines, problems):
    """The checked answer as the Draft's content. What still breaks the facts-only rule after the last try
    is dropped (skills, certificates, languages, questions) or flagged (jobs and bullets)."""
    by_n = {line.n: line for line in lines}
    dropped = {p.path for p in problems if re.fullmatch(r"(skills|certifications|languages|questions)\.\d+", p.path)}
    keep = lambda part, items: [item for i, item in enumerate(items) if f"{part}.{i}" not in dropped]  # noqa: E731
    return {
        "headline": answer.headline, "summary": answer.summary, "summary_flag": flags_under(problems, "summary"),
        "skills": keep("skills", answer.skills),
        "experience": [{"title": role.title, "organization": role.organization, "start": role.start, "end": role.end,
                        "flag": "; ".join(p.message for p in problems if p.path.startswith(f"experience.{i}.")
                                          and ".bullets." not in p.path) or None,
                        "bullets": [bullet_of(b, by_n, problems, f"experience.{i}.bullets.{j}") for j, b in enumerate(role.bullets)]}
                       for i, role in enumerate(answer.experience)],
        "education": [{"degree": e.degree, "school": e.school, "year": e.year, "flag": flags_under(problems, f"education.{i}")}
                      for i, e in enumerate(answer.education)],
        "certifications": keep("certifications", answer.certifications),
        "projects": [{"name": p.name, "bullets": [bullet_of(b, by_n, problems, f"projects.{i}.bullets.{j}") for j, b in enumerate(p.bullets)]}
                     for i, p in enumerate(answer.projects)],
        "languages": keep("languages", answer.languages),
        "questions": [{"skill": q.skill, "question": q.question} for q in keep("questions", answer.questions)],
    }


def merge_questions(old, new):
    """Keep the person's answers; add the new questions about skills not asked before.
    (New dicts every time: SQLAlchemy only saves a JSON column when its value is a new, different object.)"""
    out = [dict(q) for q in old or []]
    asked = {skills_catalog.key(q["skill"]) for q in out}
    for q in new:
        if skills_catalog.key(q["skill"]) not in asked:
            out.append({"skill": q["skill"], "question": q["question"], "answer": None, "status": "open"})
            asked.add(skills_catalog.key(q["skill"]))
    return out[:8]


def flag_count(content):
    bullets = [b for role in content.get("experience", []) for b in role["bullets"]] + \
              [b for p in content.get("projects", []) for b in p["bullets"]]
    return (sum(1 for b in bullets if b.get("flag")) + sum(1 for r in content.get("experience", []) if r.get("flag"))
            + sum(1 for e in content.get("education", []) if e.get("flag")) + (1 if content.get("summary_flag") else 0))


# ---------- Running ----------

def load(s, user, draft_id):
    draft = s.get(Draft, draft_id)
    if draft is None or draft.user_id != user.id:
        abort(404)
    return draft


def listing(s, user):
    return s.scalars(select(Draft).where(Draft.user_id == user.id).order_by(Draft.created_at.desc(), Draft.id.desc())).all()


def room_problem(s, user):
    limit = LIMITS["demo" if user.is_demo else "user"]
    if len(listing(s, user)) >= limit:
        return f"You can keep at most {limit} drafts. Delete one you no longer need first."
    return None


def rough_estimate(s, draft, lines):
    chars = sum(len(text) + 20 for _, _, text in lines) + 3_000
    return pricing.cost_micros(runs.current_model(s), input_tokens=chars // 4, output_tokens=OUTPUT_GUESS)


def is_busy(draft, moment):
    return draft.status in ("queued", "running") and draft.updated_at > moment - runs.STALE_AFTER


def expire_stale(draft, moment):
    if draft.status in ("queued", "running") and not is_busy(draft, moment):
        draft.status, draft.error = "failed", "The writing stopped before it finished (the server restarted). Try again."
        return True
    return False


def start(s, app, user, draft, moment):
    """Check the limits, copy the source onto the draft and queue it. The caller commits, then launches work."""
    if is_busy(draft, moment):
        raise runs.CantStart("Swak is writing this draft already.")
    draft.source = build_source(s, draft)
    try:
        budget.check(s, app, user, moment, rough_estimate(s, draft, draft.source))
    except budget.OverBudget as error:
        raise runs.CantStart(str(error)) from error
    draft.status, draft.error, draft.updated_at = "queued", None, moment
    return draft


def work(app, draft_id, client=None):
    s = runs.session_for(app)
    try:
        draft = s.get(Draft, draft_id)
        if draft is not None and draft.status == "queued":
            _work(s, app, draft, client)
    except Exception:
        s.rollback()
        draft = s.get(Draft, draft_id)
        if draft is not None and draft.status in ("queued", "running"):
            draft.status, draft.error = "failed", "Something went wrong on our side while writing. Try again."
            s.commit()
        raise
    finally:
        s.close()


def _work(s, app, draft, client=None):
    user = s.get(User, draft.user_id)
    draft.status = "running"
    s.commit()
    job = s.get(Document, draft.job_id) if draft.job_id else None
    if job is not None and not match.is_read(job):
        run = runs.new_run(s, app, user, "read", utcnow(), document_id=job.id, sample=draft.sample)
        job.read_status = "queued"
        s.commit()
        if not extract.read(s, app, run, client):
            draft.status, draft.error = "failed", f"Swak couldn't read the job post: {run.error}"
            s.commit()
            return
    must, nice = target_skills(s, draft)
    lines = lines_of(draft)
    run = runs.new_run(s, app, user, "build", utcnow(), sample=draft.sample)
    run.draft_id = draft.id
    runs.begin(s, run)
    outcome = runs.run_loop(s, app, run, system_blocks(run.prompt_version), build_messages(draft, lines, must, nice),
                            schema.ResumeDraft, lambda answer, found: review(answer, lines, found), client)
    if outcome.answer is None:
        message = outcome.error.message if outcome.error else "Claude's answer never had the right shape."
        runs.fail(run, outcome.error.code if outcome.error else "shape", message)
        draft.status, draft.error = "failed", message
        s.commit()
        return
    content = content_from(outcome.answer, lines, outcome.problems)
    draft.questions = merge_questions(draft.questions, content.pop("questions"))
    draft.content = content
    runs.finish(run, outcome.problems)
    draft.status = "needs_review" if flag_count(content) else "ready"
    s.commit()


# ---------- Editing ----------

def edit(draft, form):
    """The person's own changes. Their words are theirs: no checks, but each changed bullet says so.
    It works on a deep copy, because SQLAlchemy can't see changes made inside the saved JSON."""
    content = copy.deepcopy(draft.content or {})
    content["headline"] = clean(form.get("headline"), 120) or content.get("headline", "")
    summary = " ".join((form.get("summary") or "").split())[:600]
    if summary and summary != content.get("summary"):
        content["summary"], content["summary_flag"] = summary, None
    content["skills"] = [clean(s, 60) for s in re.split(r"[,\n]", form.get("skills") or "") if clean(s, 60)][:20]
    for part in ("certifications", "languages"):
        content[part] = clean_lines(form.get(part), 800)[:6]
    for i, role in enumerate(content.get("experience", [])):
        role["title"] = clean(form.get(f"role-{i}-title"), 100) or role["title"]
        role["organization"] = clean(form.get(f"role-{i}-organization"), 100) or None
        role["bullets"] = edited_bullets(role["bullets"], form, f"role-{i}")
    for i, project in enumerate(content.get("projects", [])):
        project["bullets"] = edited_bullets(project["bullets"], form, f"project-{i}")
    draft.content = content


def edited_bullets(bullets, form, prefix):
    out = []
    for j, bullet in enumerate(bullets):
        text = clean(form.get(f"{prefix}-bullet-{j}"), 240)
        if not text:
            continue  # an emptied bullet is deleted
        if text != bullet["text"]:
            bullet = dict(bullet, text=text, edited=True, changed=True, flag=None)
        out.append(bullet)
    extra = clean(form.get(f"{prefix}-bullet-new"), 240)
    if extra:
        out.append({"text": extra, "sources": [], "edited": True, "changed": True, "flag": None, "base": ""})
    return out[:8]


def answer_questions(draft, form):
    questions = []
    for k, question in enumerate(draft.questions or []):
        question = dict(question)
        if form.get(f"q-{k}-none"):
            question.update(status="no", answer=None)
        else:
            answer = " ".join((form.get(f"q-{k}-answer") or "").split())[:400]
            question.update(answer=answer or None, status="answered" if answer else "open")
        questions.append(question)
    draft.questions = questions


# ---------- The finished resume ----------

def month_words(value):
    if not value:
        return "Present"
    year, number = value.split("-")
    return f"{MONTHS[int(number) - 1]} {year}"


def render_text(content):
    """The draft as resume text (saved as a new resume, so Swak can read and match it)."""
    out = ["SUMMARY", content.get("summary", "")]
    if content.get("experience"):
        out.append("EXPERIENCE")
        for role in content["experience"]:
            head = role["title"] + (f", {role['organization']}" if role.get("organization") else "")
            out.append(f"{head} | {month_words(role['start'])} - {month_words(role.get('end'))}")
            out += [f"• {b['text']}" for b in role["bullets"]]
    if content.get("education"):
        out.append("EDUCATION")
        out += [", ".join(str(p) for p in (e["degree"], e.get("school"), e.get("year")) if p) for e in content["education"]]
    if content.get("certifications"):
        out += ["CERTIFICATIONS"] + content["certifications"]
    if content.get("projects"):
        out.append("PROJECTS")
        for project in content["projects"]:
            out.append(project["name"])
            out += [f"• {b['text']}" for b in project["bullets"]]
    if content.get("skills"):
        out += ["SKILLS", ", ".join(content["skills"])]
    if content.get("languages"):
        out += ["LANGUAGES", ", ".join(content["languages"])]
    return "\n".join(line for line in out if line)


def save_document(s, user, draft, moment):
    """The draft as a new resume (a Document Swak can read and match). The caller commits."""
    if not draft.content:
        raise runs.CantStart("There is nothing to save yet.")
    problem = documents.room_problem(s, user, "resume")
    if problem:
        raise runs.CantStart(problem)
    title = f"{draft.target_title} resume (built {moment:%d %b})".replace(" 0", " ")
    document = documents.save(s, user, "resume", parsing.parse_text(render_text(draft.content), "resume"),
                              title=title, source_kind="builder", source_name="Resume Builder", sample=draft.sample)
    draft.saved_resume_id = document.id
    return document


def save_as_resume(s, app, user, draft, moment):
    """Make the draft a new resume. With a saved job: start the match for the new resume (one turn) and,
    for an improved resume, the match for the old one too (no extra turn), for the score before and after.
    Returns (document, [matches started]). The caller commits, then launches the matches."""
    document = save_document(s, user, draft, moment)
    started = []
    job = s.get(Document, draft.job_id) if draft.job_id else None
    if job is not None:
        after = match.start(s, app, user, document, job, moment)
        draft.after_match_id = after.id
        started.append(after)
        old = s.get(Document, draft.resume_id) if draft.resume_id else None
        if old is not None:
            before = match.find(s, user, old.id, job.id)
            if before is None or before.score is None:
                before = match.start(s, app, user, old, job, moment, count=False)
                started.append(before)
            draft.before_match_id = before.id
    return document, started


def docx_bytes(draft):
    """The draft as a simple, clean Word file."""
    from docx import Document as WordDocument
    from docx.shared import Pt
    content, contact = draft.content or {}, draft.contact or {}
    doc = WordDocument()
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Calibri", Pt(11)
    doc.add_heading(contact.get("name") or "Your Name", level=0)
    line = " | ".join(contact[key] for key in ("email", "phone", "place", "link") if contact.get(key))
    if line:
        doc.add_paragraph(line)
    if content.get("headline"):
        doc.add_paragraph().add_run(content["headline"]).bold = True
    doc.add_heading("Summary", level=1)
    doc.add_paragraph(content.get("summary", ""))
    if content.get("experience"):
        doc.add_heading("Experience", level=1)
        for role in content["experience"]:
            heading = doc.add_paragraph()
            heading.add_run(role["title"]).bold = True
            if role.get("organization"):
                heading.add_run(f", {role['organization']}")
            heading.add_run(f"\n{month_words(role['start'])} - {month_words(role.get('end'))}").italic = True
            for bullet in role["bullets"]:
                doc.add_paragraph(bullet["text"], style="List Bullet")
    if content.get("education"):
        doc.add_heading("Education", level=1)
        for school in content["education"]:
            doc.add_paragraph(", ".join(str(p) for p in (school["degree"], school.get("school"), school.get("year")) if p))
    if content.get("certifications"):
        doc.add_heading("Certifications", level=1)
        for item in content["certifications"]:
            doc.add_paragraph(item, style="List Bullet")
    if content.get("projects"):
        doc.add_heading("Projects", level=1)
        for project in content["projects"]:
            doc.add_paragraph().add_run(project["name"]).bold = True
            for bullet in project["bullets"]:
                doc.add_paragraph(bullet["text"], style="List Bullet")
    if content.get("skills"):
        doc.add_heading("Skills", level=1)
        doc.add_paragraph(", ".join(content["skills"]))
    if content.get("languages"):
        doc.add_heading("Languages", level=1)
        doc.add_paragraph(", ".join(content["languages"]))
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def download_name(draft, ending):
    who = (draft.contact or {}).get("name") or "Resume"
    safe = re.sub(r"[^\w\s.-]", "", f"{who} - {draft.target_title}").strip()[:100]
    return f"{safe}.{ending}"


def scores(s, draft):
    """(before match, after match) for the score card."""
    get = lambda match_id: s.get(Match, match_id) if match_id else None  # noqa: E731
    return get(draft.before_match_id), get(draft.after_match_id)

