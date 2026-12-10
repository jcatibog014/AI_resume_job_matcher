"""The puzzle look: every page wears it, dark mode matches itself, and the strict CSP holds."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import text

ROOT = Path(__file__).parent.parent / "swak"
CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")


def luminance(hex_colour):
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def block(pattern):
    found = re.search(pattern, CSS, re.S).group(1)
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})\s*;", found))


LIGHT = block(r"\n:root \{(.*?)\n\}")
DARK = block(r":root\[data-theme=\"dark\"\] \{(.*?)\n\}")


def test_dark_mode_is_defined_twice_with_the_same_tokens():
    device = re.search(r"@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme=\"light\"\]\) \{(.*?)\n  \}", CSS, re.S).group(1)
    chosen = re.search(r":root\[data-theme=\"dark\"\] \{(.*?)\n\}", CSS, re.S).group(1)
    values = lambda part: sorted(" ".join(part.split()).split(";"))  # noqa: E731
    assert values(device) == values(chosen)


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_text_is_easy_to_read(theme):
    """4.5:1 for text (WCAG AA), on the page, on cards and on every note colour."""
    for ink, paper in [("--ink", "--board"), ("--ink", "--surface"), ("--muted", "--surface"), ("--muted", "--board"),
                       ("--link", "--surface"), ("--on-accent", "--accent"), ("--danger", "--surface"),
                       ("--ok", "--ok-soft"), ("--warn", "--warn-soft"), ("--danger", "--danger-soft"),
                       ("--link", "--accent-soft")]:
        assert contrast(theme[ink], theme[paper]) >= 4.5, (ink, paper)
    for piece in ("have", "related", "missing", "extra"):
        assert contrast(theme["--piece-ink"], theme[f"--{piece}"]) >= 4.5, piece
        # The edge of a piece must stand out from its fill and from the card it sits on.
        assert contrast(theme[f"--{piece}-edge"], theme["--surface"]) >= 3, piece


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_control_edges_can_be_seen(theme):
    """3:1 for the edges of text boxes and outlined buttons."""
    assert contrast(theme["--control-border"], theme["--surface"]) >= 3
    assert contrast(theme["--control-border"], theme["--board"]) >= 3


def test_the_login_shows_the_logo_name_and_demo(client):
    page = text(client.get("/login"))
    assert 'class="logo-mark"' in page and "Swak" in page and "Try the demo" in page and "Create an account" in page


def test_signed_in_pages_have_the_menu_and_the_tabbed_title(user):
    client, _ = user
    page = text(client.get("/home"))
    assert 'class="sidebar"' in page and 'class="title-tab"' in page


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js isn't installed")
def test_the_scripts_have_no_syntax_errors():
    for script in (ROOT / "static").glob("*.js"):
        result = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, f"{script.name}: {result.stderr}"


def test_no_inline_styles_or_scripts():
    for path in (ROOT / "templates").glob("*.html"):
        source = path.read_text(encoding="utf-8")
        assert 'style="' not in source, path.name
        assert not re.search(r"<script(?![^>]*\bsrc=)", source), path.name
    script = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "style=" not in script  # the strict CSP blocks inline styles


def test_every_page_sends_the_strict_security_headers(client):
    response = client.get("/login")
    policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self'" in policy and "style-src 'self'" in policy and "frame-ancestors 'none'" in policy
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_the_logo_is_the_owners_file_with_no_background():
    """static/icons/logo.svg is docs/logo/swak-logo.svg, it has no fixed size (pages size it), no signed
    metadata, and nothing fills its whole box (it stands on whatever is behind it)."""
    site = (ROOT / "static" / "icons" / "logo.svg").read_text(encoding="utf-8")
    owners = (ROOT.parent / "docs" / "logo" / "swak-logo.svg").read_text(encoding="utf-8")
    assert site == owners
    assert "<metadata" not in site and 'width="1024"' not in site
    view = re.search(r'viewBox="([\d.\s-]+)"', site).group(1).split()
    assert f'x="{view[0]}" y="{view[1]}"' not in site  # no rectangle laid over the whole picture


def test_the_wide_logo_keeps_its_shape(client):
    """logo(size) sets the height; the width follows the logo's 266 by 146 shape."""
    page = text(client.get("/login"))
    assert 'width="153" height="84"' in page


def test_the_menu_is_short_and_jobs_has_two_tabs(demo):
    client, _ = demo
    page = text(client.get("/jobs"))
    menu = page.split('aria-label="Main"')[1].split("</nav>")[0]
    for gone in (">Matches<", ">Find Jobs<", ">Swak API<", ">Resume Builder<", ">Quality Lab<"):
        assert gone not in menu
    # The Resume Builder is part of Resumes: Resumes lights up, and the builder links back to it.
    builder = text(client.get("/builder"))
    builder_menu = builder.split('aria-label="Main"')[1].split("</nav>")[0]
    assert 'href="/resumes" aria-current="page"' in builder_menu and ">Resume Builder<" not in builder_menu
    assert 'class="back-link" href="/resumes"' in builder
    assert 'href="/builder"' in text(client.get("/resumes"))
    assert ">My Saved Jobs</a>" in page and ">Discover Jobs</a>" in page
    discover = text(client.get("/jobs/discover"))
    assert 'aria-current="page">Discover Jobs' in discover
    assert "Match History" in text(client.get("/matches"))


def test_old_addresses_still_work(demo):
    client, _ = demo
    assert client.get("/api").location.endswith("/settings/developer")
    assert client.get("/find?q=analyst").location.endswith("/jobs/discover?q=analyst")


def test_a_skills_actions_are_behind_a_menu(app, demo):
    from sqlalchemy import select
    from swak import db
    from swak.models import Document
    client, user_id = demo
    with app.app_context():
        resume = db.session().scalar(select(Document.id).where(Document.user_id == user_id, Document.role == "resume"))
    page = text(client.get(f"/resumes/{resume}"))
    assert 'class="piece-menu"' in page and 'aria-label="Actions for ' in page


def test_phone_pages_have_their_hooks(app, demo):
    """The phone layout turns tables into cards with labels, and the match page gets jump links."""
    from sqlalchemy import select
    from swak import db
    from swak.models import Match
    client, user_id = demo
    with app.app_context():
        match_id = db.session().scalar(select(Match.id).where(Match.user_id == user_id, Match.score.is_not(None)))
    page = text(client.get(f"/matches/{match_id}"))
    assert 'class="jump-links"' in page and 'href="#why"' in page and 'href="#fit-missing"' in page
    assert 'id="fit-have"' in page and 'id="fit-missing"' in page
    compare = text(client.get("/jobs/compare"))
    assert 'data-label="Job A"' in compare and 'data-label="You"' in compare
    jobs = text(client.get("/jobs"))
    assert 'class="hide-small col-place"' in jobs


def test_phone_menus_open_as_a_sheet():
    css = (Path(__file__).parent.parent / "swak" / "static" / "style.css").read_text(encoding="utf-8")
    phone = css[css.index("/* ---------- Phone view"):]
    assert ".fit-menu-body, .piece-menu-body { position: fixed;" in phone
    assert ".piece-actions .fit-menu-body { display: grid; }" in phone


def test_phones_have_four_tabs_at_the_bottom(user, admin):
    """Below 56rem there is no Menu button: Home, Resumes, Jobs and Profile sit in a bar at the bottom.
    Settings is inside Profile (so are Admin and the Quality Lab, for the admin)."""
    client, _ = user
    page = text(client.get("/resumes"))
    assert "data-menu-button" not in page and 'aria-label="Menu"' not in page
    bar = page.split('<nav class="tab-bar" aria-label="Tabs">')[1].split("</nav>")[0]
    assert [label for label in ("Home", "Resumes", "Jobs", "Profile") if f"<span>{label}</span>" in bar] == ["Home", "Resumes", "Jobs", "Profile"]
    assert bar.count("<li>") == 4 and 'href="/resumes" aria-current="page"' in bar and 'href="/settings"' in bar
    settings = text(client.get("/settings/account"))
    tabs = settings.split('aria-label="Tabs"')[1].split("</nav>")[0]
    assert 'href="/settings" aria-current="page"' in tabs
    assert 'class="profile-head"' in settings and "Admin</span>" not in settings.split('aria-label="Settings"')[1]
    admin_client, _ = admin
    admin_settings = text(admin_client.get("/settings/account"))
    assert '<li class="below-sidebar"><a href="/admin">' in admin_settings
    admin_tabs = text(admin_client.get("/admin")).split('aria-label="Tabs"')[1].split("</nav>")[0]
    assert 'href="/settings" aria-current="page"' in admin_tabs
    assert "setUpMenu" not in (Path(__file__).parent.parent / "swak" / "static" / "app.js").read_text(encoding="utf-8")


def test_the_settings_menu_is_one_row_on_phones():
    css = (Path(__file__).parent.parent / "swak" / "static" / "style.css").read_text(encoding="utf-8")
    block = css[css.index("/* Settings menu on phones and small tablets"):]
    block = block[:block.index("\n}\n")]
    assert "@media (max-width: 55.99rem)" in block and "flex-wrap: nowrap; overflow-x: auto;" in block
    js = (Path(__file__).parent.parent / "swak" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function setUpSettingsMenu()" in js and "setUpSettingsMenu," in js
