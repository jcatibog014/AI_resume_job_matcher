"""Swak, an AI resume and job matcher. "See how well your resume fits the job."

("Swak na swak" is Filipino slang for "fits perfectly".)

Upload a resume and a job description. Swak reads both documents into
numbered lines (parsing.py), Claude pulls out the skills with a quote for
each one (extract.py), and then the app MATCHES them (match.py): code does
the sure matches, Claude judges the rest, and the score comes from a formula
anyone can check on the page. Nothing Claude says is shown without the line
it came from.

Flask builds the app inside create_app() (the "app factory" pattern).
Tests call it with their own settings, so each test gets a fresh app and database.
"""
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

APP_NAME = "Swak"
TAGLINE = "See how well your resume fits the job."
DEV_SECRET_KEY = "dev-only-not-secret"
LOCAL_PORT = 5017


def content_security_policy():
    """What the browser may load. Scripts, styles and fonts come only from this
    site, so even if a job post had a <script> in it, the browser would refuse to run it."""
    return "; ".join([
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    on_render = bool(os.environ.get("RENDER"))  # Render sets RENDER=true on its servers
    app.config.from_mapping(
        # Signs the login cookie and other links. Never change it on the live site.
        SECRET_KEY=os.environ.get("SECRET_KEY", DEV_SECRET_KEY),
        # Local SQLite file, in the instance/ folder (git ignores it).
        DATABASE=str(Path(app.instance_path) / "swak.sqlite"),
        # Set on the live site: then we use PostgreSQL (Neon) instead of SQLite.
        DATABASE_URL=os.environ.get("DATABASE_URL"),
        ON_RENDER=on_render,
        BASE_URL=os.environ.get("BASE_URL", f"http://127.0.0.1:{LOCAL_PORT}").rstrip("/"),
        # Claude. Without a key the app runs in practice mode (llm.FakeClaude), clearly labelled.
        ANTHROPIC_API_KEY=os.environ.get("ANTHROPIC_API_KEY", ""),
        # The most the whole site may spend on Claude in one day (UTC), in US cents.
        DAILY_CAP_CENTS=env_int("DAILY_CAP_CENTS", 100),
        # Real matches one account may start in a day, and one demo visitor.
        USER_MATCHES_PER_DAY=env_int("USER_MATCHES_PER_DAY", 5),
        DEMO_MATCHES_PER_DAY=env_int("DEMO_MATCHES_PER_DAY", 2),
        # Jooble's free key (jooble.org/api/about). Without it, Find Jobs searches Remotive only.
        JOOBLE_API_KEY=os.environ.get("JOOBLE_API_KEY", ""),
        # Claude's work runs in a background thread. Tests run it straight away instead.
        RUN_IN_THREAD=True,
        # The login cookie has its own name. Browsers keep cookies per HOST, not per port,
        # and every Flask app calls its cookie "session": the owner's other apps on
        # 127.0.0.1 (ports 5000-5016) would overwrite Swak's login.
        SESSION_COOKIE_NAME="swak_session",
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=on_render,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        # An upload is at most 2 MB (parsing.py says so nicely).
        MAX_CONTENT_LENGTH=3 * 1000 * 1000,
        # Views that take JSON with an API key instead of a form (api.py): no CSRF token.
        CSRF_EXEMPT=set(),
    )
    if test_config:
        app.config.update(test_config)
    if app.testing:
        app.config["RUN_IN_THREAD"] = bool(test_config and test_config.get("RUN_IN_THREAD"))
    if on_render:
        # Render's proxy talks HTTPS to the visitor and HTTP to us: believe its X-Forwarded-* headers.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        if app.config["SECRET_KEY"] == DEV_SECRET_KEY:
            raise RuntimeError("Set the SECRET_KEY environment variable on Render.")
        if not app.config["DATABASE_URL"]:
            raise RuntimeError("Set the DATABASE_URL environment variable on Render (Neon's connection string).")

    from . import api, auth, cli, db, demo_samples, formatting, seed
    from .views import (admin, advice, api_docs, builder, demo, documents, home, lab, matches,  # noqa: F401
                        ranking, reading, review, settings, sources)

    db.init_app(app)
    auth.init_app(app)
    formatting.init_app(app)
    seed.init_app(app)
    api.init_app(app)
    cli.init_app(app)
    if demo_samples.fill not in seed.fillers:
        seed.fillers.append(demo_samples.fill)
    # auth comes first: its before_request (load_user) must run before the others'.
    for blueprint in (auth.bp, home.bp, documents.resumes_bp, documents.jobs_bp, reading.bp,
                      matches.bp, review.bp, advice.bp, sources.bp, sources.find_bp,
                      api.bp, api_docs.bp, builder.bp, lab.bp, admin.bp, settings.bp, demo.bp):
        app.register_blueprint(blueprint)

    from .dates import utcnow
    app.jinja_env.globals.update(APP_NAME=APP_NAME, TAGLINE=TAGLINE, now=utcnow, zip=zip,
                                 has_page=lambda endpoint: endpoint in app.view_functions)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("Content-Security-Policy", content_security_policy())
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if g.get("user") is not None:
            # Pages with someone's resume on them are never kept by the browser or a proxy.
            response.headers.setdefault("Cache-Control", "no-store")
        if on_render:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    def error_page(code, message):
        return render_template("error.html", code=code, message=message), code

    @app.errorhandler(400)
    def bad_request(error):
        return error_page(400, error.description or "Something in that request was wrong.")

    @app.errorhandler(403)
    def forbidden(error):
        return error_page(403, error.description or "You can't do that.")

    @app.errorhandler(404)
    def not_found(error):
        return error_page(404, "We couldn't find that. It may have been deleted, or it isn't yours to see.")

    @app.errorhandler(409)
    def conflict(error):
        return error_page(409, error.description or "That can't be done right now.")

    @app.errorhandler(413)
    def too_big(error):
        return error_page(413, "That file is too big. A file can be at most 2 MB.")

    @app.errorhandler(429)
    def too_many(error):
        return error_page(429, error.description or "Too many tries. Please wait a little and try again.")

    return app
