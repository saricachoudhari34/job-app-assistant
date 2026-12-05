import os
import re

import requests

WEAK_PHRASES = ["responsible for", "worked on", "helped with", "helped", "assisted",
                "involved in", "duties included", "tasked with"]
STRONG_VERBS = "Built, Designed, Implemented, Automated, Optimized, Developed, Led, Deployed, Reduced, Integrated"


def rule_based_suggestions(resume: str, analysis: dict) -> list:
    tips = []
    for skill in analysis["missing_skills"][:8]:
        tips.append(
            f"The JD asks for '{skill}'. If you have genuinely used it, add it to your Skills "
            f"section and mention it in a project or experience bullet. If not, consider "
            f"learning the basics or building a small project with it."
        )
    if analysis["missing_keywords"]:
        tips.append("Other JD keywords missing from your resume: "
                    + ", ".join(analysis["missing_keywords"][:8])
                    + ". Work them in naturally where they truthfully apply.")

    lines = [l.strip(" -•*\t") for l in resume.splitlines() if len(l.strip()) > 25]
    weak_hits = 0
    for line in lines:
        if weak_hits >= 4:
            break
        low = line.lower()
        for phrase in WEAK_PHRASES:
            if phrase in low:
                tips.append(f"Weak phrasing: \"{line[:90]}\". Start with a strong verb "
                            f"({STRONG_VERBS}) and state the outcome.")
                weak_hits += 1
                break

    no_metric = [l for l in lines if not re.search(r"\d", l)
                 and re.match(r"(?i)(built|developed|designed|implemented|created|made)", l)]
    for line in no_metric[:3]:
        tips.append(f"Add a measurable result to: \"{line[:90]}\" "
                    f"(users, speed gain, accuracy, time saved, dataset size).")

    for item in analysis["ats_checks"]:
        if not item["passed"]:
            tips.append(f"ATS check failed: {item['check']}.")
    return tips


GAPS_MARKER = "===GAPS==="

PROMPT = """You are an expert resume writer who formats resumes for Applicant Tracking Systems (ATS).
Rewrite the candidate's resume so it targets the job description below.

TRUTH RULES (most important):
- Never invent skills, tools, employers, job titles, degrees, dates or numbers that the resume does not support.
- If the job asks for something the resume does not show, do NOT add it. List it under the gaps instead.
- Keep every real fact; improve wording, ordering and keyword alignment only.

ATS FORMAT RULES:
- Plain text only. No markdown (no #, no **, no _), no tables, no columns, no emojis, no icons.
- Line 1: the candidate's full name. Line 2: contact details on one line separated by " | "
  (only what the resume contains: phone, email, LinkedIn, GitHub, city).
- Section headings in ALL CAPS on their own line, only these standard names, in this order
  when there is content for them: SUMMARY, SKILLS, EXPERIENCE, PROJECTS, EDUCATION, CERTIFICATIONS, ACHIEVEMENTS.
- SUMMARY: 2-3 sentences naming the target role from the job description and the strongest matching skills.
- SKILLS: grouped lines such as "Languages: Python, Java". Put skills the job asks for first.
  When the candidate has a skill the job names, use the job's exact spelling (e.g. "PostgreSQL" not "Postgres").
- EXPERIENCE: for each role a line "Job Title | Organization | Start - End", then 3-5 bullets.
- PROJECTS: for each project a line "Project Name | Main technologies", then 2-4 bullets.
- Every bullet starts with "- " then a strong past-tense action verb, what was done, and a measurable
  result when the resume gives one.
- EDUCATION: "Degree, Field | Institution | Years | CGPA/percentage if given".
- Aim for one page: about 350-650 words.

After the resume, write a line containing exactly {marker} and then list, one per line starting with "- ",
the job requirements the resume does not support. Write nothing else before the name or after the gaps.

Skills already matching the job: {matched}
Skills the job wants that the resume lacks: {missing}

--- RESUME ---
{resume}

--- JOB DESCRIPTION ---
{jd}
"""


def _clean(text: str) -> str:
    text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text.strip())
    lines = []
    for line in text.splitlines():
        line = line.replace("**", "").replace("__", "")
        line = re.sub(r"^\s*#+\s*", "", line)
        line = re.sub(r"^\s*[*•▪●]\s+", "- ", line)
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def _api_error(r) -> str:
    try:
        msg = r.json()["error"]["message"]
    except Exception:
        msg = r.text[:200]
    hints = {
        400: "Gemini rejected the request. Check that GEMINI_API_KEY in .env is correct.",
        403: "Your API key isn't allowed to use Gemini. Create a new key in Google AI Studio.",
        404: "That Gemini model doesn't exist anymore. Set GEMINI_MODEL in .env to a current model, e.g. gemini-3.6-flash.",
        429: "Gemini quota or rate limit reached. Wait a minute and try again.",
    }
    return f"{hints.get(r.status_code, f'Gemini error {r.status_code}.')} ({msg})"


def llm_tailor(resume: str, jd: str, analysis: dict):
    """Returns (tailored_resume, gaps, error). Uses the Gemini REST API; skipped if no key."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None, [], "No GEMINI_API_KEY set, showing rule-based suggestions only."
    model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash").strip()
    prompt = PROMPT.format(
        marker=GAPS_MARKER,
        matched=", ".join(analysis["matched_skills"]) or "none",
        missing=", ".join(analysis["missing_skills"]) or "none",
        resume=resume[:8000], jd=jd[:6000],
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    try:
        # key goes in a header, so it never shows up in URLs or error messages
        r = requests.post(url, headers={"x-goog-api-key": key}, timeout=120,
                          json={"contents": [{"parts": [{"text": prompt}]}]})
    except requests.RequestException:
        return None, [], "Couldn't reach Gemini. Check your internet connection."
    if r.status_code != 200:
        return None, [], _api_error(r)
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
        raw = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    except (KeyError, IndexError, ValueError):
        return None, [], "Gemini returned no text (the request may have been blocked). Try again."

    body, _, gaps_raw = raw.partition(GAPS_MARKER)
    gaps = [g.strip(" -*•\t") for g in gaps_raw.splitlines() if g.strip(" -*•\t")]
    return _clean(body), gaps, None
