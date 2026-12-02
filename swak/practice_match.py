"""Practice answers for judging a match (and, later, for gap advice): no AI, just the documents' words.

For each job skill to judge, practice mode looks for the skill's own name (or a
catalog alias of it) on a resume line: found = have, quoted from that line.
Otherwise a resume line naming a skill of the same catalog family = related.
Otherwise missing. Simple, but every quote is real, so the checks pass.
"""
import re

from . import skills_catalog
from .practice import LINE

ASKED = re.compile(r"^\d+\. (.+?) \((must-have|nice-to-have)\)")


def blocks(messages):
    """{"resume": [(n, section, text)], "job": [...], "asked": [names]} from the first message."""
    first = messages[0]["content"]
    text = "\n".join(block.get("text", "") for block in first) if isinstance(first, list) else first
    found = {"resume": [], "job": [], "asked": []}
    where = None
    for row in text.splitlines():
        tag = re.match(r"^</?(resume|job|skills_to_judge)>$", row.strip())
        if tag:
            where = None if row.strip().startswith("</") else tag[1]
            continue
        if where in ("resume", "job") and (match := LINE.match(row)):
            found[where].append((int(match[1]), match[2], match[3]))
        elif where == "skills_to_judge" and (match := ASKED.match(row)):
            found["asked"].append(match[1])
    return found


def names_for(skill):
    """The skill's name and every catalog alias of it, as lowercase words."""
    canonical = skills_catalog.canonical(skill)
    _, _, _, aliases = skills_catalog._tables()
    return {skills_catalog.key(canonical)} | {alias for alias, name in aliases.items() if name == canonical and len(alias) > 2}


def judge(asked, resume_lines):
    judgements = []
    for skill in asked:
        words = names_for(skill)
        have = None
        for n, _, text in resume_lines:
            for word in words:
                found = re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", text, re.I)
                if found:
                    have = (n, found.group(0))
                    break
            if have:
                break
        if have:
            judgements.append({"skill": skill, "fit": "have", "resume_evidence": [{"line": have[0], "quote": have[1]}],
                               "reason": f"Practice mode found \"{have[1]}\" on line {have[0]}."})
            continue
        cousin = None
        for n, _, text in resume_lines:
            for name, as_written in skills_catalog.find_in(text):
                if skills_catalog.related(name, skill):
                    cousin = (n, as_written, name)
                    break
            if cousin:
                break
        if cousin:
            judgements.append({"skill": skill, "fit": "related", "resume_evidence": [{"line": cousin[0], "quote": cousin[1]}],
                               "reason": f"Practice mode found {cousin[2]}, which is close to {skill}."})
        else:
            judgements.append({"skill": skill, "fit": "missing", "resume_evidence": [],
                               "reason": f"Practice mode didn't find {skill} in your resume."})
    return {"judgements": judgements}


def answer(shape, messages):
    found = blocks(messages)
    if shape.__name__ == "MatchJudgement":
        return judge(found["asked"], found["resume"])
    from . import practice_advice
    return practice_advice.answer(shape, messages)
