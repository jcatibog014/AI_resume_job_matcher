"""The spending guard: every real Claude call costs the site's owner money, so limits stand in front of it.

1. **The site's daily cap** (`DAILY_CAP_CENTS`, $1 at first): the sum of every
   Claude call today (UTC), from the `usage_ledger`, everyone's together.
   New work must fit under it, with its estimate (from count_tokens).
2. **Each account's daily starts** (`USER_MATCHES_PER_DAY`, 5; a demo has
   `DEMO_MATCHES_PER_DAY`, 2): a match counts once, however many documents it
   has to read on the way, and reading one document on its own counts once.
   Counted in limits.py under a key for this user and this day. It counts
   STARTS, so deleting something doesn't give a turn back.

Practice mode (no API key) costs nothing, so no limit applies to it. Work
already running may go a little over the cap with its repair turns: it is
never cut off halfway.
"""
from datetime import timedelta

from sqlalchemy import func, select

from . import limits, llm
from .models import RateLimit, UsageEntry


class OverBudget(Exception):
    """Claude work can't start today. The message says why, in plain words."""


def cap_micros(app):
    return app.config["DAILY_CAP_CENTS"] * 10_000


def spent_today(s, moment):
    return s.scalar(select(func.coalesce(func.sum(UsageEntry.cost_micros), 0))
                    .where(UsageEntry.day == moment.date())) or 0


def allowed_per_day(app, user):
    return app.config["DEMO_MATCHES_PER_DAY" if user.is_demo else "USER_MATCHES_PER_DAY"]


def _key(user, moment):
    return f"claude-starts:{user.id}:{moment.date().isoformat()}"


def used_today(s, user, moment):
    row = s.get(RateLimit, _key(user, moment))
    return row.count if row is not None and row.window_start + timedelta(days=1) > moment else 0


def left_today(s, app, user, moment):
    """How many more matches (or reads) this account may start today. None = no limit (practice mode)."""
    if llm.is_practice(app):
        return None
    return max(0, allowed_per_day(app, user) - used_today(s, user, moment))


def check(s, app, user, moment, estimate_micros=0, count=True):
    """Raise OverBudget if this account may not start real Claude work now; else count one start.
    The caller commits."""
    if llm.is_practice(app):
        return
    if spent_today(s, moment) + estimate_micros > cap_micros(app):
        raise OverBudget("Swak has reached today's spending limit for Claude. "
                         "Matching starts again tomorrow (the day changes at 8 AM in Manila).")
    if user is not None and user.is_admin:
        return  # the site's owner is only held by the cap
    if count and user is not None:
        allowed = allowed_per_day(app, user)
        if not limits.hit(s, _key(user, moment), allowed, 86400, moment):
            if user.is_demo:
                raise OverBudget(f"The demo can run {allowed} real matches a day, and you've used them. "
                                 "The sample matches are already done.")
            raise OverBudget(f"You can run {allowed} matches a day, and you've used them today. "
                             "Come back tomorrow (the day changes at 8 AM in Manila).")


def record(s, user_id, is_demo, run, cost_micros, moment):
    """Write one call's cost to the ledger (practice and sample runs cost nothing and write nothing)."""
    if run.practice or run.sample:
        return
    s.add(UsageEntry(user_id=user_id, run_id=run.id, day=moment.date(), is_demo=is_demo,
                     cost_micros=cost_micros, created_at=moment))
