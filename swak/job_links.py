"""Import a job from its link: fetch the page and read the job post out of it.

Most job sites put the posting in the page as schema.org "JobPosting" data (a
JSON block made for Google's job search), so we read that first; without it
we take the page's title and its visible text. LinkedIn usually shows job
pages only to people who are logged in, so its links often fail: the page
says so, and the "Send to Swak" bookmark button is the way for those.

Fetching an address someone typed is risky: it could point at a computer
inside the server's own network ("SSRF"). So only http/https, only public
addresses (checked again after every redirect), 10 seconds and 1 MB at most,
and 20 imports an hour per account. (From Hire Wire's quick add.)
"""
import ipaddress
import json
import re
import socket
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

TIMEOUT = 10
MAX_BYTES = 1_000_000
MAX_REDIRECTS = 3
HOURLY_LIMIT = 20
TEXT_LIMIT = 30_000
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Swak/1.0; resume and job matcher)",
           "Accept": "text/html,application/xhtml+xml"}
SITES = {"linkedin.": "LinkedIn", "jobstreet.": "JobStreet", "indeed.": "Indeed", "kalibrr.": "Kalibrr",
         "onlinejobs.ph": "OnlineJobs.ph", "jobsdb.": "JobsDB", "glassdoor.": "Glassdoor", "remotive.": "Remotive",
         "jooble.": "Jooble", "greenhouse.io": "Company site", "lever.co": "Company site",
         "workable.com": "Company site", "myworkdayjobs.com": "Company site", "smartrecruiters.com": "Company site"}


class FetchProblem(Exception):
    """Why the page couldn't be read, in words for the person."""


# ---------- Fetching safely ----------

def resolve(host, port):
    return {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}


def check_address(url, resolver=resolve):
    """Refuse anything that isn't a public web address."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchProblem("Only web addresses (http or https) can be read.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        addresses = resolver(parts.hostname, port)
    except (OSError, ValueError, UnicodeError):
        raise FetchProblem("That site couldn't be found. Check the address.") from None
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise FetchProblem("That address points inside a private network, so it can't be read.")


def fetch(url, get=requests.get, resolver=resolve):
    """(the page's HTML as text, the final address), or raise FetchProblem."""
    for _ in range(MAX_REDIRECTS + 1):
        check_address(url, resolver)
        try:
            response = get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=False, stream=True)
        except requests.RequestException:
            raise FetchProblem("The site didn't answer in time. Try again, or paste the job description.") from None
        try:
            if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                url = urljoin(url, response.headers["Location"])
                continue
            if response.status_code != 200:
                raise FetchProblem(f"The site said no (error {response.status_code}). Some sites, like LinkedIn, "
                                   "only show jobs to people who are logged in: use the Send to Swak button there.")
            if "html" not in response.headers.get("Content-Type", "text/html"):
                raise FetchProblem("That address isn't a web page.")
            body = b""
            for chunk in response.iter_content(64 * 1024):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise FetchProblem("That page is too big to read.")
            return body.decode(response.encoding or "utf-8", errors="replace"), url
        finally:
            response.close()
    raise FetchProblem("That address sends you around too many times.")


# ---------- Reading the posting ----------

def text_of(html, limit=TEXT_LIMIT):
    """HTML -> plain text with one line per paragraph or list item, at most `limit` characters."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "button"]):
        tag.decompose()
    # Each list item becomes one bullet line (parsing.py later turns "• " into a line of its own).
    for item in reversed(soup.find_all("li")):
        item.replace_with(soup.new_string("\n• " + item.get_text(" ", strip=True) + "\n"))
    text = soup.get_text("\n")
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:limit]


def find_posting(data):
    """The first JobPosting in a JSON-LD block (it can sit in a list or an @graph)."""
    if isinstance(data, list):
        for item in data:
            found = find_posting(item)
            if found:
                return found
    elif isinstance(data, dict):
        kind = data.get("@type")
        if kind == "JobPosting" or isinstance(kind, list) and "JobPosting" in kind:
            return data
        if "@graph" in data:
            return find_posting(data["@graph"])
    return None


def name_of(value):
    if isinstance(value, dict):
        return str(value.get("name") or "")
    return str(value or "")


def place_of(location):
    """jobLocation -> "Makati City, Metro Manila" (city and region)."""
    if isinstance(location, list):
        location = location[0] if location else {}
    address = location.get("address", {}) if isinstance(location, dict) else {}
    if isinstance(address, str):
        return address
    parts = [name_of(address.get(key)) for key in ("addressLocality", "addressRegion")]
    if not any(parts):
        parts = [name_of(address.get("addressCountry"))]
    return ", ".join(part for part in parts if part)


def site_of(url):
    host = (urlsplit(url).hostname or "").lower()
    for part, name in SITES.items():
        if part in host:
            return name
    return host.removeprefix("www.")[:60] or "Job site"


def read_posting(html, url):
    """A job page -> {"title", "company", "location", "url", "site", "text", "structured"} (only what was found)."""
    soup = BeautifulSoup(html, "html.parser")
    posting = None
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            posting = find_posting(json.loads(script.string or ""))
        except (json.JSONDecodeError, TypeError):
            continue
        if posting:
            break
    found = {"url": url, "site": site_of(url), "structured": bool(posting)}
    if posting:
        found["title"] = text_of(posting.get("title"), 150)
        found["company"] = name_of(posting.get("hiringOrganization"))[:120]
        place = place_of(posting.get("jobLocation"))
        if str(posting.get("jobLocationType", "")).upper() == "TELECOMMUTE":
            place = f"Remote{', ' + place if place else ''}"
        found["location"] = place[:120]
        found["text"] = "\n".join(part for part in (found["title"], text_of(posting.get("description"))) if part)
    else:
        def meta(*names):
            for name in names:
                tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
                if tag and tag.get("content"):
                    return tag["content"].strip()
            return ""
        title = meta("og:title", "twitter:title") or (soup.title.string.strip() if soup.title and soup.title.string else "")
        found["title"] = title[:150]
        found["company"] = meta("og:site_name")[:120]
        main = soup.find("main") or soup.find("article") or soup.body or soup
        found["text"] = text_of(str(main))
    return {name: value for name, value in found.items() if value not in ("", None)}
