"""Practice resume building (no API key): a plain draft made by code, without AI.

It keeps the person's own lines word for word (so it never breaks the
facts-only rule), puts the bullets that name the target job's skills first,
lists the skills the source shows (the job's first), and asks about every job
skill the source doesn't show. Not clever, but honest, and it passes the checks.
"""
import re

from . import checks, parsing, practice, schema, skills_catalog

SOURCE_LINE = re.compile(r"^\[(\d+)\] \(([^)]*)\) (.*)$")
JOB_HEADER = re.compile(r"^(.+?), (?:(.+?), )?((?:19|20)\d\d-\d\d) to ((?:19|20)\d\d-\d\d|present)$")


def read_messages(messages):
    first = messages[0]["content"]
    text = "\n".join(block.get("text", "") for block in first) if isinstance(first, list) else first
    lines = [(int(m[1]), m[2], m[3]) for row in text.splitlines() if (m := SOURCE_LINE.match(row))]
    target = {"position": "", "must": [], "nice": []}
    for row in text.splitlines():
        if row.startswith("Position: "):
            target["position"] = row[len("Position: "):].strip()
        elif row.startswith("Must-have skills: "):
            target["must"] = [s.strip() for s in row.split(": ", 1)[1].split(",") if s.strip()]
        elif row.startswith("Nice to have: "):
            target["nice"] = [s.strip() for s in row.split(": ", 1)[1].split(",") if s.strip()]
    return lines, target


BULLET_MAX = 240  # schema.DraftBullet's limit


def pieces(text, limit=BULLET_MAX):
    """A long line as several bullets of the SAME words: split after a sentence or a semicolon, and only
    if a piece is still too long, between words. A resume line from a PDF can be a whole paragraph."""
    text = " ".join(text.split()).rstrip(".")
    if len(text) <= limit:
        return [text]
    out = []
    for sentence in re.split(r"(?<=[.;])\s+", text):
        sentence = sentence.rstrip(".;").strip()
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit + 1)
            cut = cut if cut > 0 else limit
            out.append(sentence[:cut].rstrip(" ,"))
            sentence = sentence[cut:].strip()
        if sentence:
            out.append(sentence)
    return out


def short(text, limit):
    """A name or title cut to fit its limit, at a space when it can be."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit + 1)
    return text[:cut if cut > 0 else limit].rstrip(" ,")


def bullets_of(rows, limit):
    """[(line number, text)] -> at most `limit` bullets, each within BULLET_MAX, each naming its own line."""
    out = []
    for num, text in rows:
        out += [{"text": piece, "sources": [num]} for piece in pieces(text)]
    return out[:limit]


def wanted(text, target_keys):
    return any(skills_catalog.key(name) in target_keys for name, _ in skills_catalog.find_in(text))


def roles_from(lines):
    """[(title, organization, start, end, header line number)] for a resume's or the form's jobs."""
    found = []
    for n, section, text in lines:
        if section.startswith("Job "):
            m = JOB_HEADER.match(text)
            if m:
                found.append((m[1], m[2], m[3], None if m[4] == "present" else m[4], n))
    if found:
        return found
    for role in practice.resume_answer(lines)["roles"]:
        found.append((role["title"], role["organization"], role["start"], role["end"], role["evidence"][0]["line"]))
    return found


def answer(shape, messages):
    lines, target = read_messages(messages)
    target_keys = {skills_catalog.key(skills_catalog.canonical(s)) for s in target["must"] + target["nice"]}
    all_text = " ".join(text for _, _, text in lines)
    shown = []
    for name, _ in skills_catalog.find_in(all_text):
        if name not in shown:
            shown.append(name)
    for _, section, text in lines:
        if section == "Skills" and not parsing.looks_like_heading(text):
            for part in re.split(r",|\band\b", text):
                part = part.strip()
                if (part and len(part) <= schema.NAME_MAX and skills_catalog.canonical(part) not in shown
                        and not part[0].isdigit()):
                    shown.append(skills_catalog.canonical(part))
    # Certificates and languages have their own parts of the resume.
    skills = sorted((s for s in shown if skills_catalog.category(s) not in ("certification", "language")),
                    key=lambda s: skills_catalog.key(s) not in target_keys)[:20]

    roles = roles_from(lines)
    headers = {n for *_, n in roles}
    experience = []
    for index, (title, org, start, end, n) in enumerate(roles):
        stop = roles[index + 1][4] if index + 1 < len(roles) else None
        section = next(sec for num, sec, _ in lines if num == n)
        bullets = [(num, text) for num, sec, text in lines
                   if num > n and (stop is None or num < stop) and sec == section and num not in headers
                   and not parsing.looks_like_heading(text) and len(text.split()) >= 3]
        bullets.sort(key=lambda b: not wanted(b[1], target_keys))
        experience.append({"title": short(title, 100), "organization": short(org, 100) if org else org,
                           "start": start, "end": end, "sources": [n],
                           "bullets": bullets_of(bullets, 5) or [{"text": short(title, BULLET_MAX), "sources": [n]}]})
    experience.sort(key=lambda role: role["start"], reverse=True)

    about = [(n, text) for n, section, text in lines if section in ("Summary", "About You") and not parsing.looks_like_heading(text)]
    if about:
        summary, summary_sources = " ".join(text for _, text in about[:2]), [n for n, _ in about[:2]]
    else:
        skills_line = next((n for n, section, _ in lines if section == "Skills"), lines[0][0] if lines else 1)
        summary = "Experience with " + (", ".join(skills[:3]) if skills else "the work below") + "."
        summary_sources = [skills_line]

    education = []
    for n, section, text in lines:
        if (section == "Education" or section.startswith("School ")) and not parsing.looks_like_heading(text):
            parts = [p.strip() for p in text.split(",")]
            year = next((int(p) for p in parts if re.fullmatch(r"(19|20)\d\d", p)), None)
            words = [p for p in parts if not re.fullmatch(r"(19|20)\d\d", p)]
            education.append({"degree": short(words[0] if words else text, 120),
                              "school": short(words[1], 120) if len(words) > 1 else None,
                              "year": year, "sources": [n]})
    certifications = [short(text, 120) for _, section, text in lines
                      if section in ("Certifications", "Certificates") and not parsing.looks_like_heading(text)][:6]
    projects = []
    for n, section, text in lines:
        if section.startswith("Project ") and not any(p["section"] == section for p in projects):
            details = [(num, t) for num, sec, t in lines if sec == section and num != n]
            projects.append({"section": section, "name": text,
                             "bullets": bullets_of(details, 4) or [{"text": short(text, BULLET_MAX), "sources": [n]}]})
    languages = [s for s in shown if skills_catalog.category(s) == "language"][:6]

    shown_keys = {skills_catalog.key(s) for s in shown}
    questions = []
    for skill in target["must"] + target["nice"]:
        if skills_catalog.key(skills_catalog.canonical(skill)) not in shown_keys and checks.normal(skill) not in checks.normal(all_text):
            questions.append({"skill": skill, "question": f"Do you have experience with {skill}? If you do, tell where you used it and what you did."})
    return {"headline": short(target["position"], 120) or "Resume", "summary": short(summary, 600), "summary_sources": summary_sources[:6],
            "skills": skills, "experience": experience[:8], "education": education[:4], "certifications": certifications,
            "projects": [{"name": short(p["name"], 100), "bullets": p["bullets"]} for p in projects][:4],
            "languages": languages, "questions": questions[:6]}
