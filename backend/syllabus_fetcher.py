"""Safe official college/university syllabus lookup for Nexbodh.

Supports:
1. Matching Indian universities & autonomous colleges to their official syllabus portals.
2. Optional live web search if SERPER_API_KEY is configured in environment.
3. SSRF-safe public HTTPS fetching of an official syllabus page or PDF URL
   provided by the student or matched from the portal (never bypasses CAPTCHAs or bot gates).
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from .syllabus_parser import parse_syllabus_pdf, parse_syllabus_text

MAX_FETCH_BYTES = 10 * 1024 * 1024  # 10 MB
FETCH_TIMEOUT_SECS = 8

# Curated directory of official Indian university / engineering syllabus portals
UNIVERSITY_PORTALS: List[Dict[str, Any]] = [
    {
        "id": "jntuh",
        "name": "Jawaharlal Nehru Technological University Hyderabad (JNTUH)",
        "short": "JNTUH",
        "aliases": ["jntuh", "jntu hyderabad", "jntu hyd", "jntuh college"],
        "portal_url": "https://jntuh.ac.in/syllabus",
        "home_url": "https://jntuh.ac.in",
        "regulations": ["R22", "R18", "R16"],
        "state": "Telangana",
    },
    {
        "id": "jntuk",
        "name": "Jawaharlal Nehru Technological University Kakinada (JNTUK)",
        "short": "JNTUK",
        "aliases": ["jntuk", "jntu kakinada", "jntuk college"],
        "portal_url": "https://www.jntuk.edu.in/syllabus/",
        "home_url": "https://www.jntuk.edu.in",
        "regulations": ["R23", "R20", "R19", "R16"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "jntua",
        "name": "Jawaharlal Nehru Technological University Anantapur (JNTUA)",
        "short": "JNTUA",
        "aliases": ["jntua", "jntu anantapur", "jntua college"],
        "portal_url": "https://www.jntua.ac.in/syllabus/",
        "home_url": "https://www.jntua.ac.in",
        "regulations": ["R23", "R20", "R19"],
        "state": "Andhra Pradesh",
    },
    {
        "id": "ou",
        "name": "Osmania University (OU)",
        "short": "OU",
        "aliases": ["osmania", "osmania university", "uceou"],
        "portal_url": "https://www.osmania.ac.in/syllabus.php",
        "home_url": "https://www.osmania.ac.in",
        "regulations": ["CBCS", "AICTE"],
        "state": "Telangana",
    },
    {
        "id": "anna",
        "name": "Anna University, Chennai",
        "short": "Anna Univ",
        "aliases": ["anna university", "anna univ", "ceg", "mit chennai", "cac anna"],
        "portal_url": "https://cac.annauniv.edu/",
        "home_url": "https://www.annauniv.edu",
        "regulations": ["R2021", "R2017", "R2025"],
        "state": "Tamil Nadu",
    },
    {
        "id": "vtu",
        "name": "Visvesvaraya Technological University (VTU)",
        "short": "VTU",
        "aliases": ["vtu", "visvesvaraya", "belagavi"],
        "portal_url": "https://vtu.ac.in/b-e-scheme-syllabus/",
        "home_url": "https://vtu.ac.in",
        "regulations": ["2022 Scheme", "2021 Scheme", "2018 Scheme"],
        "state": "Karnataka",
    },
    {
        "id": "aktu",
        "name": "Dr. A.P.J. Abdul Kalam Technical University (AKTU)",
        "short": "AKTU",
        "aliases": ["aktu", "uptu", "abdul kalam technical"],
        "portal_url": "https://aktu.ac.in/syllabus.html",
        "home_url": "https://aktu.ac.in",
        "regulations": ["AICTE", "NEP2020"],
        "state": "Uttar Pradesh",
    },
    {
        "id": "mu",
        "name": "University of Mumbai (MU)",
        "short": "Mumbai Univ",
        "aliases": ["mumbai university", "university of mumbai", "mu"],
        "portal_url": "https://mu.ac.in/syllabus",
        "home_url": "https://mu.ac.in",
        "regulations": ["Rev-2019 C-Scheme", "NEP2020"],
        "state": "Maharashtra",
    },
    {
        "id": "sppu",
        "name": "Savitribai Phule Pune University (SPPU)",
        "short": "SPPU",
        "aliases": ["sppu", "pune university", "savitribai phule"],
        "portal_url": "http://www.unipune.ac.in/university_files/syllabi.htm",
        "home_url": "http://www.unipune.ac.in",
        "regulations": ["2019 Pattern", "2024 Pattern"],
        "state": "Maharashtra",
    },
    {
        "id": "ktu",
        "name": "APJ Abdul Kalam Technological University (KTU)",
        "short": "KTU",
        "aliases": ["ktu", "kerala technological"],
        "portal_url": "https://ktu.edu.in/eu/acd/academicRegulations.htm",
        "home_url": "https://ktu.edu.in",
        "regulations": ["2019 Scheme", "2024 Scheme"],
        "state": "Kerala",
    },
    {
        "id": "gtu",
        "name": "Gujarat Technological University (GTU)",
        "short": "GTU",
        "aliases": ["gtu", "gujarat technological"],
        "portal_url": "https://syllabus.gtu.ac.in/",
        "home_url": "https://www.gtu.ac.in",
        "regulations": ["BE 2018", "NEP2020"],
        "state": "Gujarat",
    },
    {
        "id": "rgpv",
        "name": "Rajiv Gandhi Proudyogiki Vishwavidyalaya (RGPV)",
        "short": "RGPV",
        "aliases": ["rgpv", "rajiv gandhi proudyogiki"],
        "portal_url": "https://www.rgpv.ac.in/UC/frm_download_file.aspx?Filepath=CDN/Program_Syllabus.pdf",
        "home_url": "https://www.rgpv.ac.in",
        "regulations": ["CBCS", "AICTE"],
        "state": "Madhya Pradesh",
    },
    {
        "id": "makaut",
        "name": "Maulana Abul Kalam Azad University of Technology (MAKAUT)",
        "short": "MAKAUT",
        "aliases": ["makaut", "wbut"],
        "portal_url": "https://makautwb.ac.in/page.php?id=340",
        "home_url": "https://makautwb.ac.in",
        "regulations": ["R18", "R21", "NEP2020"],
        "state": "West Bengal",
    },
    {
        "id": "bput",
        "name": "Biju Patnaik University of Technology (BPUT)",
        "short": "BPUT",
        "aliases": ["bput", "biju patnaik"],
        "portal_url": "https://www.bput.ac.in/syllabus.html",
        "home_url": "https://www.bput.ac.in",
        "regulations": ["CBCS"],
        "state": "Odisha",
    },
    {
        "id": "srm",
        "name": "SRM Institute of Science and Technology",
        "short": "SRM",
        "aliases": ["srm", "srmist", "srm university"],
        "portal_url": "https://www.srmist.edu.in/academics/engineering-and-technology/",
        "home_url": "https://www.srmist.edu.in",
        "regulations": ["R2021", "R2018"],
        "state": "Tamil Nadu",
    },
    {
        "id": "vit",
        "name": "Vellore Institute of Technology (VIT)",
        "short": "VIT",
        "aliases": ["vit", "vit vellore", "vit chennai", "vit ap", "vit bhopal"],
        "portal_url": "https://vit.ac.in/academics/curriculum-and-syllabi",
        "home_url": "https://vit.ac.in",
        "regulations": ["FFCS"],
        "state": "Tamil Nadu",
    },
]


def match_university_portal(college_name: str) -> Optional[Dict[str, Any]]:
    """Find best matching official university portal by name/alias."""
    query = re.sub(r"[^a-z0-9\s]", " ", (college_name or "").lower()).strip()
    if not query:
        return None
    best: Optional[Tuple[int, Dict[str, Any]]] = None
    for portal in UNIVERSITY_PORTALS:
        score = 0
        for alias in portal["aliases"]:
            if alias == query:
                score = max(score, 100)
            elif f" {alias} " in f" {query} ":
                score = max(score, 80 + len(alias))
            elif alias in query:
                score = max(score, 60 + len(alias))
        if query in portal["name"].lower():
            score = max(score, 50)
        if score > 0 and (best is None or score > best[0]):
            best = (score, portal)
    return best[1] if best else None


def list_known_portals() -> List[Dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "short": p["short"],
            "state": p["state"],
            "regulations": p["regulations"],
            "portal_url": p["portal_url"],
        }
        for p in UNIVERSITY_PORTALS
    ]


def _is_safe_public_url(url: str) -> Tuple[bool, str]:
    """Validate URL scheme and block private/loopback/link-local IPs to prevent SSRF."""
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False, "Invalid URL format."
    if parsed.scheme not in ("http", "https"):
        return False, "Only public http:// or https:// URLs are allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        return False, "Local or internal URLs are not allowed."
    if host.endswith(".local") or host.endswith(".internal"):
        return False, "Internal hostnames are not allowed."
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return False, "Could not resolve that website hostname."
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False, "URL resolves to a restricted network address."
        except ValueError:
            continue
    return True, ""


class _LinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[Dict[str, str]] = []
        self._href: Optional[str] = None
        self._text: List[str] = []
        self.text_parts: List[str] = []
        self._in_skip = False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._in_skip = True
            return
        if t == "a":
            href = dict(attrs).get("href")
            if href:
                self._href = href.strip()
                self._text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._in_skip = False
            return
        if t == "a" and self._href is not None:
            label = re.sub(r"\s+", " ", "".join(self._text)).strip()
            self.links.append({"href": self._href, "label": label[:120]})
            self._href = None
            self._text = []
        if t in ("p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4"):
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_skip:
            return
        if self._href is not None:
            self._text.append(data)
        cleaned = data.strip()
        if cleaned:
            self.text_parts.append(cleaned + " ")


def _safe_fetch_url(url: str) -> Tuple[bytes, str, str]:
    """Fetch public URL with size & timeout limits. Returns (body, content_type, final_url)."""
    ok, reason = _is_safe_public_url(url)
    if not ok:
        raise ValueError(reason)

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Nexbodh-SyllabusLookup/1.0 (Student Learning Tool)",
            "Accept": "application/pdf,text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
        },
    )
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECS) as resp:
        final_url = resp.geturl()
        ok2, reason2 = _is_safe_public_url(final_url)
        if not ok2:
            raise ValueError(reason2)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        chunks: List[bytes] = []
        total = 0
        while True:
            block = resp.read(65536)
            if not block:
                break
            total += len(block)
            if total > MAX_FETCH_BYTES:
                raise ValueError("Remote syllabus file exceeds the 10 MB limit.")
            chunks.append(block)
        return b"".join(chunks), ctype, final_url


def _score_link(label: str, href: str, department: str, regulation: str, year: int, semester: int) -> int:
    hay = f"{label} {href}".lower()
    score = 0
    if ".pdf" in href.lower():
        score += 25
    if "syllabus" in hay or "syllabi" in hay or "curriculum" in hay:
        score += 30
    dept_low = (department or "").lower()
    if dept_low and re.search(rf"\b{re.escape(dept_low)}\b", hay):
        score += 25
    if dept_low == "cse" and ("computer science" in hay or "cs" in hay):
        score += 10
    reg_low = re.sub(r"[^a-z0-9]", "", (regulation or "").lower())
    if reg_low and reg_low in re.sub(r"[^a-z0-9]", "", hay):
        score += 25
    if re.search(rf"\b(?:sem|semester)[- ]?{semester}\b", hay):
        score += 20
    if re.search(rf"\b(?:year|yr)[- ]?{year}\b", hay) or f"{year}-{1 if semester % 2 == 1 else 2}" in hay:
        score += 15
    if "b.tech" in hay or "btech" in hay or "b.e" in hay:
        score += 10
    return score


def lookup_syllabus_from_web(
    college_name: str,
    department: str,
    year_of_study: int,
    semester: int,
    regulation: str = "",
    syllabus_url: str = "",
) -> Dict[str, Any]:
    """Resolve college portal and safely attempt to retrieve syllabus PDF/page details."""
    clean_college = (college_name or "").strip()
    clean_url = (syllabus_url or "").strip()
    portal = match_university_portal(clean_college)

    result: Dict[str, Any] = {
        "college_name": portal["name"] if portal and not clean_url else clean_college,
        "entered_college_name": clean_college,
        "university_name": portal["name"] if portal else "",
        "department": (department or "CSE").strip().upper(),
        "year_of_study": year_of_study,
        "semester": semester,
        "regulation": (regulation or "").strip().upper(),
        "portal_url": portal["portal_url"] if portal else "",
        "source_url": clean_url or (portal["portal_url"] if portal else ""),
        "known_regulations": portal["regulations"] if portal else [],
        "candidate_links": [],
        "fetch_status": "portal_matched" if portal else "manual_needed",
        "subjects": [],
        "total_subjects": 0,
        "total_topics": 0,
        "message": "",
    }

    # Optional pluggable live search hook (only used when SERPER_API_KEY env var is configured)
    serper_key = os.environ.get("SERPER_API_KEY", "").strip()
    if not clean_url and serper_key:
        try:
            import json as _json
            q = f"{clean_college} {regulation} {department} year {year_of_study} semester {semester} syllabus pdf"
            payload = _json.dumps({"q": q, "num": 5}).encode("utf-8")
            req = urllib.request.Request(
                "https://google.serper.dev/search",
                data=payload,
                headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                sdata = _json.loads(resp.read().decode("utf-8"))
            hits = sdata.get("organic") or []
            for h in hits:
                link = h.get("link") or ""
                if link:
                    result["candidate_links"].append({"label": h.get("title") or link, "url": link})
            if result["candidate_links"]:
                clean_url = result["candidate_links"][0]["url"]
                result["source_url"] = clean_url
        except Exception:
            pass

    target_url = clean_url or (portal["portal_url"] if portal else "")
    if not target_url:
        result["message"] = (
            "We could not find an official syllabus portal automatically for that college name yet. "
            "Paste the official syllabus page or PDF URL from your college website, or switch to Private PDF Upload."
        )
        return result

    try:
        body, ctype, final_url = _safe_fetch_url(target_url)
        result["source_url"] = final_url
    except Exception as exc:
        err_msg = str(exc)
        result["fetch_status"] = "portal_matched" if portal else "fetch_blocked"
        if portal:
            result["message"] = (
                f"Matched official portal: {portal['name']}. "
                f"Their website blocked automated fetching ({err_msg[:90]}). "
                "Open the official link below to download your semester PDF, then upload it privately in Option 1 (or paste the PDF URL)."
            )
        else:
            result["message"] = (
                f"Could not fetch that website automatically ({err_msg[:90]}). "
                "If the site requires login, JavaScript, or a CAPTCHA, download the PDF directly and use Private PDF Upload."
            )
        return result

    # Case 1: Direct PDF response
    if "application/pdf" in ctype or body[:4] == b"%PDF":
        try:
            parsed = parse_syllabus_pdf(body, filename=urllib.parse.urlparse(final_url).path.split("/")[-1] or "syllabus.pdf")
            result["subjects"] = parsed["subjects"]
            result["total_subjects"] = parsed["total_subjects"]
            result["total_topics"] = parsed["total_topics"]
            if parsed.get("meta", {}).get("regulation_hint") and not result["regulation"]:
                result["regulation"] = parsed["meta"]["regulation_hint"]
            if parsed.get("subjects"):
                result["fetch_status"] = "fetched_pdf"
                result["message"] = (
                    f"Fetched and parsed {parsed['total_subjects']} subjects ({parsed['total_topics']} topics) "
                    "from the official syllabus PDF. Please confirm your college details and review the list below before proceeding."
                )
            else:
                result["fetch_status"] = "pdf_needs_review"
                result["message"] = parsed.get("warning") or "Downloaded PDF, please review or add your subjects manually below."
            return result
        except Exception as exc:
            result["fetch_status"] = "fetch_blocked"
            result["message"] = f"Downloaded file could not be parsed as a syllabus PDF: {exc}"
            return result

    # Case 2: HTML page — extract syllabus PDF links & page text
    try:
        html_text = body.decode("utf-8", errors="ignore")
    except Exception:
        html_text = ""

    parser = _LinkExtractor()
    try:
        parser.feed(html_text)
    except Exception:
        pass

    # Detect bot-check / CAPTCHA pages honestly and stop immediately
    plain_text = "".join(parser.text_parts)
    if re.search(r"(verify you are human|captcha|cloudflare|access denied|attention required)", plain_text[:1500], re.IGNORECASE):
        result["fetch_status"] = "portal_matched" if portal else "fetch_blocked"
        result["message"] = (
            "That college website uses bot/CAPTCHA verification, so Nexbodh cannot fetch it automatically. "
            "Open the official link directly, download your semester PDF, and upload it privately in Option 1."
        )
        return result

    # Score candidate links on the portal page
    scored_links: List[Tuple[int, Dict[str, str]]] = []
    seen_urls = set()
    for lnk in parser.links:
        abs_url = urllib.parse.urljoin(final_url, lnk["href"])
        if not abs_url.startswith(("http://", "https://")) or abs_url in seen_urls:
            continue
        seen_urls.add(abs_url)
        sc = _score_link(lnk["label"], abs_url, department, regulation, year_of_study, semester)
        if sc >= 30:
            scored_links.append((sc, {"label": lnk["label"] or abs_url.split("/")[-1], "url": abs_url, "is_pdf": ".pdf" in abs_url.lower()}))

    scored_links.sort(key=lambda item: item[0], reverse=True)
    result["candidate_links"] = [item[1] for item in scored_links[:6]]

    # Try parsing the top PDF match automatically when the student explicitly supplied a URL or exact portal match
    if scored_links and scored_links[0][0] >= 65 and scored_links[0][1].get("is_pdf"):
        top_pdf = scored_links[0][1]["url"]
        try:
            pdf_bytes, ptype, pfinal = _safe_fetch_url(top_pdf)
            if "pdf" in ptype or pdf_bytes[:4] == b"%PDF":
                parsed = parse_syllabus_pdf(pdf_bytes, filename=pfinal.split("/")[-1] or "syllabus.pdf")
                if parsed["subjects"]:
                    result["source_url"] = pfinal
                    result["subjects"] = parsed["subjects"]
                    result["total_subjects"] = parsed["total_subjects"]
                    result["total_topics"] = parsed["total_topics"]
                    result["fetch_status"] = "fetched_pdf"
                    result["message"] = (
                        f"Found and parsed {parsed['total_subjects']} subjects ({parsed['total_topics']} topics) from the official website PDF. "
                        "Please confirm the college details and syllabus below before proceeding."
                    )
                    return result
        except Exception:
            pass

    # Fallback: try parsing structured syllabus text right from the HTML page
    parsed_html = parse_syllabus_text(plain_text, default_subject_name=f"{department} Sem {semester}")
    if parsed_html["subjects"]:
        result["subjects"] = parsed_html["subjects"]
        result["total_subjects"] = parsed_html["total_subjects"]
        result["total_topics"] = parsed_html["total_topics"]
        result["fetch_status"] = "fetched_page"
        result["message"] = (
            f"Extracted {parsed_html['total_subjects']} subjects from the college webpage. "
            "Please carefully verify your college details and edit any topics before proceeding."
        )
        return result

    # If links were found on portal, present them so user can pick one or download + upload privately
    if result["candidate_links"]:
        result["fetch_status"] = "portal_links_found"
        result["message"] = (
            f"Connected to {result['college_name']} and found {len(result['candidate_links'])} likely syllabus links below. "
            "Click a link to try auto-parsing it, or download the PDF and upload it privately."
        )
        return result

    result["fetch_status"] = "portal_matched" if portal else "manual_needed"
    result["message"] = (
        f"Reached {result['source_url']}, but could not find a matching Year {year_of_study} Sem {semester} {department} syllabus automatically. "
        "Open the official link to grab your PDF and upload it privately, or add your subjects below."
    )
    return result
