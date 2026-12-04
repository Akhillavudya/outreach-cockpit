"""Grades a business's web presence into something you can sell against.

A yes/no website flag throws away the most useful distinction there is.
"Has no website" is the harder pitch - you're arguing they should care.
"Your website is down" or "Chrome warns your patients it isn't secure" is a
problem they already believe in, and someone already took their money for it
once. Those are the five buckets below, plus a list of specific faults you
can quote on the call.
"""

from __future__ import annotations

import datetime as dt
import re
import ssl
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

# Present online, but with nowhere to actually book or learn anything.
SOCIAL_HOSTS = {
    "facebook.com", "fb.com", "fb.me", "m.facebook.com", "instagram.com",
    "youtube.com", "youtu.be", "twitter.com", "x.com", "linkedin.com",
    "wa.me", "api.whatsapp.com", "t.me", "pinterest.com",
}

# Indian directory listings. The business thinks it "has a page"; in reality
# a third party owns the traffic and rents it back to them.
DIRECTORY_HOSTS = {
    "justdial.com", "practo.com", "sulekha.com", "urbanpro.com",
    "urbancompany.com", "indiamart.com", "zomato.com", "swiggy.com",
    "yellowpages.in", "tradeindia.com", "weddingwire.in", "wedmegood.com",
    "bookmyshow.com", "nearbuy.com", "magicpin.com",
}

# Free or near-free builders. Slow, poorly ranked, and they look it.
# Squarespace and Shopify are deliberately absent - those are real paid
# products and the redesign pitch is much weaker.
BUILDER_HOSTS = {
    "wix.com", "wixsite.com", "weebly.com", "linktr.ee", "sites.google.com",
    "business.site", "blogspot.com", "wordpress.com", "godaddysites.com",
    "mystrikingly.com", "webnode.com", "webnode.page", "jimdosite.com",
    "site123.me", "ucraft.net", "carrd.co", "bio.link", "taplink.cc",
    "zohosites.com", "webs.com", "yolasite.com", "simplesite.com",
}

# Text that means the domain resolves but there's no business behind it.
PARKED_MARKERS = [
    "this domain is for sale", "buy this domain", "domain for sale",
    "parked free", "courtesy of godaddy", "under construction",
    "coming soon", "site not published", "future home of",
    "default web page", "it works!", "index of /",
    "account suspended", "bandwidth limit exceeded",
]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

TIMEOUT = 12.0
SLOW_SECONDS = 4.0

# Cloudflare and friends. These mean "we won't tell you", not "we're down".
BLOCKED_CODES = {401, 403, 405, 406, 429, 503}

_PHONE = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}")
_YEAR = re.compile(r"(?:©|&copy;|copyright)\s*[^\d]{0,12}(20\d{2})", re.I)


def _host(url: str) -> str:
    try:
        h = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def _matches(host: str, group: set[str]) -> bool:
    return any(host == h or host.endswith("." + h) for h in group)


def _is_ssl_problem(exc: BaseException) -> bool:
    """httpx buries certificate errors inside ConnectError, so walk the chain."""
    seen = exc
    for _ in range(5):
        if isinstance(seen, ssl.SSLError):
            return True
        if "certificate" in str(seen).lower() or "ssl" in type(seen).__name__.lower():
            return True
        if seen.__cause__ is None:
            break
        seen = seen.__cause__
    return False


def classify_url(url: str | None) -> str | None:
    """Bucket from the URL alone. None means 'needs an actual visit'."""
    if not url or not url.strip():
        return "None"
    host = _host(url.strip())
    if not host:
        return "None"
    if _matches(host, SOCIAL_HOSTS) or _matches(host, DIRECTORY_HOSTS):
        return "Social Only"
    if _matches(host, BUILDER_HOSTS):
        return "Free Builder"
    return None  # looks like a real domain - go and look at it


def inspect(url: str | None) -> dict:
    """Fetch the site and report what's wrong with it.

    Returns {web_status, web_issues, final_url}. A builder or social page is
    still fetched, because a dead Wix site is a stronger opener than a live
    one and we'd rather know.
    """
    early = classify_url(url)
    if early == "None":
        return {"web_status": "None", "web_issues": "", "final_url": ""}

    url = url.strip()
    if not urlparse(url).scheme:
        url = "http://" + url

    issues: list[str] = []

    def fetch(verify: bool):
        with httpx.Client(
            follow_redirects=True, timeout=TIMEOUT, verify=verify,
            headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"},
        ) as client:
            return client.get(url)

    def dead(reason: str, where: str) -> dict:
        # Anything already found still gets reported - a dead site with a
        # bad certificate is worth saying out loud.
        return {"web_status": "Dead Site",
                "web_issues": "; ".join(issues + [reason]), "final_url": where}

    response = None
    for attempt in range(2):  # small local sites drop the odd connection
        try:
            response = fetch(verify=True)
            break
        except Exception as exc:
            # A broken certificate is worth knowing about rather than
            # treating as dead - "your site shows a security warning to your
            # patients" is one of the easiest openers there is.
            if _is_ssl_problem(exc):
                try:
                    response = fetch(verify=False)
                    issues.append("Invalid SSL certificate")
                    break
                except Exception:
                    return dead("Site did not load", url)
            if attempt == 1:
                return dead("Site did not load", url)

    if response is None:
        return dead("Site did not load", url)

    elapsed = response.elapsed.total_seconds()

    # A bot block is not a broken site. Saying "your website is down" to
    # someone whose website is fine costs you the call, so when we can't
    # tell, we say we can't tell.
    if response.status_code in BLOCKED_CODES:
        return {"web_status": classify_url(str(response.url)) or "Real Site",
                "web_issues": "; ".join(issues + ["Could not check - site blocked us"]),
                "final_url": str(response.url)}

    if response.status_code >= 400:
        return dead(f"Returns HTTP {response.status_code}", str(response.url))

    final = str(response.url)
    body = response.text or ""
    low = body[:200_000].lower()

    if any(marker in low for marker in PARKED_MARKERS):
        return dead("Parked or unfinished page", final)
    # Deliberately low. A real page can be small; below this there is
    # genuinely nothing on it.
    if len(body.strip()) < 256:
        return dead("Page is effectively empty", final)

    # A redirect can land somewhere quite different from what Maps listed.
    bucket = early or classify_url(final) or "Real Site"

    if not final.lower().startswith("https://"):
        issues.append("No HTTPS")
    if elapsed > SLOW_SECONDS:
        issues.append("Slow")

    try:
        soup = BeautifulSoup(body, "html.parser")
    except Exception:
        soup = None

    if soup is not None:
        if not soup.find("meta", attrs={"name": re.compile("^viewport$", re.I)}):
            issues.append("Not mobile-friendly")
        text = soup.get_text(" ", strip=True)
        if not _PHONE.search(text):
            issues.append("No phone on page")
        match = _YEAR.search(text)
        if match and int(match.group(1)) <= dt.date.today().year - 2:
            issues.append("Looks abandoned")

    return {"web_status": bucket, "web_issues": "; ".join(issues), "final_url": final}


def enrich_all(leads: list[dict], workers: int = 8, on_progress=None) -> None:
    """Grade every lead's site in parallel, writing back in place."""
    def work(lead: dict) -> None:
        result = inspect(lead.get("website"))
        lead["web_status"] = result["web_status"]
        lead["web_issues"] = result["web_issues"]
        if result["final_url"] and result["web_status"] != "Dead Site":
            lead["website"] = result["final_url"]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, _ in enumerate(pool.map(work, leads), start=1):
            if on_progress:
                on_progress(i, len(leads))
