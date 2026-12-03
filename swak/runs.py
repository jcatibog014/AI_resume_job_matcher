"""Claude work, from "queued" to "done": the ask-check-repair loop, cost counting, and background threads.

Every piece of Claude work is a Run (models.py): reading a document
(extract.py) or judging a match (match.py). They all use the same loop:

    ask Claude  ->  check the answer  ->  all good?  ->  keep it
                         |  problems
                         v
               send the problems back ("fix these, return the whole JSON")
               and ask again, at most MAX_ATTEMPTS times in all

The checks are the three layers (schema.py explains them): the JSON's shape,
Pydantic's rules, and grounding in the documents (checks.py). Every problem
found is saved as a RunIssue, with the attempt that had it, and marked
`fixed` when a later attempt no longer has it: the Quality Lab shows them.

A repair turn sends Claude's previous answer back UNCHANGED (its content
blocks, thinking included) and adds the problems as a new user message. The
document block is marked for the prompt cache, so the second and third
attempts read it back at a fraction of the price.

When the attempts run out, the best answer that has the right shape is kept
anyway, with each doubtful item FLAGGED. An item is never dropped quietly:
the person decides (Proof & Review).

Work runs in a background thread (`launch`): a read takes 10-60 seconds, and
the page asks a status address every 2 seconds and reloads when it is done.
"""
import logging
import threading
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select

from . import budget, db, llm, pricing, schema
from .dates import utcnow
from .models import Run, RunIssue, Setting, User

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).parent / "prompts"
PROMPT_VERSION = "v1"
MAX_ATTEMPTS = 3            # the first answer and up to 2 repairs
STALE_AFTER = timedelta(minutes=10)


class CantStart(Exception):
    """Claude work can't start. The message says why."""


# ---------- Prompts and the admin's choices ----------

@lru_cache(maxsize=32)
def prompt(version, name):
    """The instructions in prompts/<version>/<name>.md."""
    if "/" in version or "\\" in version or "." in version:
        raise CantStart(f"There is no prompt called {version}.")
    path = PROMPTS / version / f"{name}.md"
    if not path.is_file():
        raise CantStart(f"There is no prompt called {version}/{name}.")
    return path.read_text(encoding="utf-8").strip()


def prompt_versions():
    return sorted(path.name for path in PROMPTS.iterdir() if path.is_dir() and path.name.startswith("v"))


def setting(s, key, default):
    row = s.get(Setting, key)
    return row.value if row is not None else default


def set_setting(s, key, value):
    row = s.get(Setting, key)
    if row is None:
        s.add(Setting(key=key, value=value))
    else:
        row.value = value


def current_model(s):
    """The Claude model the admin chose on the Admin page (Opus 5.5 at first)."""
    chosen = setting(s, "model", pricing.DEFAULT_MODEL)
    return chosen if chosen in pricing.MODELS else pricing.DEFAULT_MODEL


def current_prompt(s):
    chosen = setting(s, "prompt_version", PROMPT_VERSION)
    return chosen if chosen in prompt_versions() else PROMPT_VERSION


# ---------- The loop ----------

@dataclass
class Outcome:
    answer: object | None     # the best answer with the right shape, or None
    problems: list            # what is still wrong with it (each becomes an item's flag)
    found: dict               # (part, item, evidence) -> was the quote on its line?
    attempts: int
    error: object | None = None   # an llm.LLMError, when Claude failed before any good shape


def repair_message(problems):
    listed = "\n".join(f"- {problem}" for problem in problems[:40])
    more = f"\n- ...and {len(problems) - 40} more of the same kind" if len(problems) > 40 else ""
    return ("Your answer had these problems:\n" + listed + more + "\n\n"
            "Fix them and return the whole answer again, as JSON in the same shape. Keep everything that was right. "
            "If a quote can't be found, copy the exact words from the line, or point at the line that says it. "
            "If nothing in the document supports an item, leave the item out.")


def ask_and_check(client, model, effort, system, messages, shape, review, on_reply=None, on_checked=None):
    """Ask, check all three layers, send the problems back, at most MAX_ATTEMPTS times.

    review(answer, found) -> [Problem] is layer 3 (checks.py); it may also fix certain things quietly.
    on_reply(reply, attempt) sees every answer (to count its cost); on_checked(attempt, problems) every check.
    """
    best, best_problems, best_found, problems = None, [], {}, []
    attempt = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            reply = client.ask(model, system, messages, shape, effort)
        except llm.LLMError as error:
            if error.reply is not None and on_reply:  # a refused or cut-off answer was still paid for
                on_reply(error.reply, attempt)
            if best is not None:
                break  # an earlier answer had the right shape: keep it, flagged
            return Outcome(None, [], {}, attempt, error)
        if on_reply:
            on_reply(reply, attempt)
        answer, problems = schema.validate(reply.text, shape)
        if answer is not None:
            found = {}
            problems = problems + review(answer, found)
            best, best_problems, best_found = answer, problems, found
        if on_checked:
            on_checked(attempt, problems)
        if not problems:
            break
        messages = messages + [{"role": "assistant", "content": reply.content},
                               {"role": "user", "content": repair_message(problems)}]
    # With no answer of the right shape, `problems` are the last try's (failure_message tells the person).
    return Outcome(best, best_problems if best is not None else problems, best_found, attempt)


def failure_message(outcome):
    """Why no answer could be used, in plain words, for the page that asked."""
    if outcome.error is not None:
        return outcome.error.message
    if outcome.problems:
        what = schema.plain(outcome.problems[0])
        more = len(outcome.problems) - 1
        if more:
            what += f" (and {more} more problem{'s' if more > 1 else ''})"
    else:
        what = "it never had the right shape"
    return f"Claude's answer still had a problem after {outcome.attempts} tries: {what}. Try again."


def run_loop(s, app, run, system, messages, shape, review, client=None):
    """ask_and_check for a saved Run: every reply's cost is counted and every check's problems saved."""
    client = client or llm.client_for(app)
    user = s.get(User, run.user_id) if run.user_id else None

    def on_reply(reply, attempt):
        cost = 0 if run.practice or run.sample else reply.cost_micros()
        run.input_tokens += reply.input_tokens
        run.output_tokens += reply.output_tokens
        run.cache_read_tokens += reply.cache_read
        run.cache_write_tokens += reply.cache_write
        run.cost_micros += cost
        run.attempts, run.raw_output = attempt, reply.text
        run.stop_reason, run.served_model = reply.stop_reason, reply.model
        budget.record(s, run.user_id, bool(user and user.is_demo), run, cost, utcnow())

    def on_checked(attempt, problems):
        log_issues(run, attempt, problems)
        s.commit()

    return ask_and_check(client, run.model, run.effort, system, messages, shape, review, on_reply, on_checked)


def log_issues(run, attempt, problems):
    """Save this attempt's problems, and mark the earlier ones it no longer has as fixed."""
    now = {(p.layer, p.path, p.message) for p in problems}
    for issue in run.issues:
        if issue.attempt < attempt and not issue.fixed and (issue.layer, issue.path, issue.message) not in now:
            issue.fixed = True
    for problem in problems:
        run.issues.append(RunIssue(attempt=attempt, layer=problem.layer, path=problem.path[:120], message=problem.message))


def flags_by_item(problems, part):
    """'skills.2.evidence.0.quote: ...' problems of one part as {2: ['evidence.0.quote: ...']}."""
    found = {}
    for problem in problems:
        pieces = problem.path.split(".")
        if len(pieces) >= 2 and pieces[0] == part and pieces[1].isdigit():
            rest = ".".join(pieces[2:])
            found.setdefault(int(pieces[1]), []).append(f"{rest}: {problem.message}" if rest else problem.message)
    return found


# ---------- Runs in the database ----------

def new_run(s, app, user, kind, moment, document_id=None, estimate=0, model=None, version=None, sample=False):
    run = Run(user_id=user.id if user else None, kind=kind, document_id=document_id, status="queued",
              model=model or current_model(s), prompt_version=version or current_prompt(s), effort=llm.EFFORT,
              practice=llm.is_practice(app) and not sample, sample=sample, estimate_micros=estimate,
              created_at=moment)
    s.add(run)
    s.flush()
    return run


def begin(s, run):
    run.status = "running"
    run.started_at = utcnow()
    s.commit()


def finish(run, problems):
    run.status = "needs_review" if problems else "done"
    run.finished_at = utcnow()


def fail(run, code, message):
    run.status, run.error_code, run.error = "failed", code, message
    run.finished_at = utcnow()


def latest(s, **where):
    query = select(Run).order_by(Run.id.desc()).limit(1)
    for column, value in where.items():
        query = query.where(getattr(Run, column) == value)
    return s.scalar(query)


def is_stale(run, moment):
    return run is None or run.created_at <= moment - STALE_AFTER


def estimate(app, model, system, messages, shape, output_guess):
    """About what one answer will cost, in micro-dollars: count_tokens for the input + a guess for the output."""
    tokens = llm.client_for(app).count_tokens(model, system, messages, shape)
    return pricing.cost_micros(model, input_tokens=tokens, output_tokens=output_guess)


# ---------- Background threads ----------

def launch(app, work, *args):
    """Run work(app, *args) in a background thread. Tests, and practice mode (free, and done in a
    blink), run it straight away, so the page that comes next already shows the result."""
    if app.config.get("RUN_IN_THREAD") and not llm.is_practice(app):
        threading.Thread(target=_guarded, args=(app, work, *args), name=f"swak-{work.__name__}", daemon=True).start()
    else:
        _guarded(app, work, *args)


def _guarded(app, work, *args):
    with app.app_context():
        try:
            work(app, *args)
        except Exception:  # a bug: log it; the work's own code marks its rows failed
            log.exception("Background work %s%s crashed", work.__name__, args)


def session_for(app):
    return db.new_session(app)
