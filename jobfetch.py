"""Fetch a job description from a job posting URL."""
import html
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

MAX_BYTES = 3 * 1024 * 1024
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCKED_HINT = ("Couldn't read a job description from that page. Some sites (LinkedIn, Indeed, "
                "Naukri) block automatic access or load jobs with JavaScript. "
                "Open the job, copy the description and paste it instead.")


class FetchError(Exception):
    pass


def _check_host(url: str):
    """Only public http(s) addresses, so the app can't be pointed at your own network."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError("Please enter a full link starting with http:// or https://")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror:
        raise FetchError("Couldn't find that website. Check the link.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise FetchError("That link points to a private or local address.")


def _download(url: str) -> str:
    for _ in range(5):                       # follow redirects manually, re-checking each hop
        _check_host(url)
        try:
            r = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=False, stream=True)
        except requests.RequestException:
            raise FetchError("Couldn't connect to that website. Check the link or your internet.")
        if r.is_redirect or r.status_code in (301, 302, 303, 307, 308):
            url = urljoin(url, r.headers.get("Location", ""))
            r.close()
            continue
        if r.status_code in (401, 403, 429, 999):
            raise FetchError(BLOCKED_HINT)
        if r.status_code >= 400:
            raise FetchError(f"The website returned an error ({r.status_code}).")
        ctype = r.headers.get("Content-Type", "")
        if "html" not in ctype and "text" not in ctype:
            raise FetchError("That link isn't a web page. If it's a PDF, download it and paste the text.")
        data = b""
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > MAX_BYTES:
                break
        r.close()
        enc = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
        return data.decode(enc, errors="replace")
    raise FetchError("Too many redirects.")


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "header", "form", "button"}
    BREAK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif not self.skip:
            if tag in self.BREAK:
                self.parts.append("\n")
            if tag == "li":
                self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif not self.skip and tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    p = _TextExtractor()
    p.feed(markup)
    text = "".join(p.parts)
    lines = [re.sub(r"[ \t ]+", " ", l).strip() for l in text.splitlines()]
    out, blank = [], False
    for l in lines:
        if not l or l == "-":
            if not blank and out:
                out.append("")
            blank = True
        else:
            out.append(l)
            blank = False
    return "\n".join(out).strip()


def _find_job_posting(obj):
    if isinstance(obj, list):
        for o in obj:
            found = _find_job_posting(o)
            if found:
                return found
    elif isinstance(obj, dict):
        t = obj.get("@type")
        if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
            return obj
        if "@graph" in obj:
            return _find_job_posting(obj["@graph"])
    return None


def _structured(page: str):
    """Most job boards embed the posting as schema.org JSON-LD. It is the cleanest source."""
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            job = _find_job_posting(json.loads(m.group(1).strip()))
        except (ValueError, TypeError):
            continue
        if job and job.get("description"):
            org = job.get("hiringOrganization") or {}
            company = org.get("name", "") if isinstance(org, dict) else str(org)
            desc = html_to_text(html.unescape(job["description"]))
            return job.get("title", ""), company, desc
    return None


def fetch_job(url: str) -> dict:
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    page = _download(url)

    found = _structured(page)
    if found and len(found[2]) >= 200:
        title, company, text = found
        source = "structured"
    else:
        title_m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        title = html.unescape(title_m.group(1)).strip() if title_m else ""
        company, source = "", "page"
        text = html_to_text(page)

    if len(text) < 200:
        raise FetchError(BLOCKED_HINT)
    header = " at ".join(x for x in (title.strip(), company.strip()) if x)
    full = (header + "\n\n" + text) if header and header not in text[:300] else text
    return {"title": title.strip(), "company": company.strip(), "text": full[:15000], "source": source}
