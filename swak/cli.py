"""`flask --app swak try-claude`: one real match of a test case, from the command line.

It is the quick way to check that the API key, the model and the requests
are right before trusting the website with them: it sends one Quality Lab
case through the very same steps as a real match (evals.run_case: read the
resume, read the job, match by name, Claude judges the rest, the score) and
prints what happened. It costs real money (a few cents with Opus 5.5), and
nothing is saved in the database.
"""
import time

import click
from flask import current_app
from flask.cli import with_appcontext

from . import evals, llm, pricing, runs


@click.command("try-claude")
@click.option("--case", "key", default="data", type=click.Choice([case.key for case in evals.CASES]),
              help="Which test case to match.")
@click.option("--model", default=pricing.DEFAULT_MODEL, type=click.Choice(list(pricing.MODELS)))
@click.option("--prompt", "version", default=runs.PROMPT_VERSION, help="The prompt version, like v1 or v2.")
@with_appcontext
def try_claude_command(key, model, version):
    """Match one test case with the real Claude and print the tries, problems, cost and fits."""
    client = llm.client_for(current_app._get_current_object())
    if client.practice:
        raise click.ClickException("There is no ANTHROPIC_API_KEY, so this would only use practice answers. "
                                   "Put the key in .env first.")
    case = next(case for case in evals.CASES if case.key == key)
    click.echo(f"{case.title}: model {model}, prompt {version}. Asking Claude (three answers at most, with repairs)...")
    replies, began = [], time.perf_counter()
    got = evals.run_case(client, model, version, case, on_reply=lambda reply, attempt: replies.append(reply))
    seconds = time.perf_counter() - began
    cost = sum(reply.cost_micros() for reply in replies)
    total = lambda field: sum(getattr(reply, field) for reply in replies)  # noqa: E731
    click.echo(f"Calls: {len(replies)}. Tokens: {total('input_tokens'):,} in, {total('output_tokens'):,} out, "
               f"cache {total('cache_write'):,} written / {total('cache_read'):,} read.")
    click.echo(f"Cost: {pricing.dollars(cost)}. Time: {seconds:.1f} s. Answered by: "
               f"{', '.join(sorted({reply.model for reply in replies})) or '-'}.")
    if got.get("error"):
        raise click.ClickException(got["error"])
    result = evals.score(case, got)
    click.echo(f"\nScore {got['score']} (expected {case.band[0]} to {case.band[1]}); quotes on their line: "
               f"{sum(got['quotes'])} of {len(got['quotes'])}; problems left after repairs: {got['problems_left']}.")
    for skill, fit in got["fits"].items():
        click.echo(f"  {fit:8} {skill}")
    click.echo("\nPassed the test case." if result["passed"] else "\nDid not pass the test case (see above).")


def init_app(app):
    app.cli.add_command(try_claude_command)
