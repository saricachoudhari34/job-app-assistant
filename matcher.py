import math
import re
from collections import Counter

from skills import SKILLS, ALIASES

STOPWORDS = set("""
a an the and or but if then else for to of in on at by with from as is are was were be been
being this that these those it its we you your our their they he she i me my will would can
could should may might must shall do does did done have has had having not no yes so than too
very just also into over under about across per via etc using use used including include
within without such any all each other more most some who whom which what when where why how
able ability work works working team role job position candidate company experience years
year required requirements preferred responsibilities looking join strong good great
""".split())

_ALL_TERMS = {s: s for s in SKILLS}
_ALL_TERMS.update(ALIASES)
# longest first so "spring boot" wins over "spring"
_SORTED_TERMS = sorted(_ALL_TERMS, key=len, reverse=True)


def _term_pattern(term: str) -> re.Pattern:
    return re.compile(r"(?<![\w+#])" + re.escape(term) + r"(?![\w+#])", re.IGNORECASE)


_PATTERNS = {t: _term_pattern(t) for t in _SORTED_TERMS}


def extract_skills(text: str) -> set:
    found = set()
    for term in _SORTED_TERMS:
        if _PATTERNS[term].search(text):
            found.add(_ALL_TERMS[term])
    return found


def tokenize(text: str) -> list:
    tokens = re.findall(r"[a-z][a-z0-9+#.]*", text.lower())
    tokens = [t.rstrip(".") for t in tokens]
    return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]


def cosine_tfidf(doc_a: str, doc_b: str) -> float:
    ta, tb = tokenize(doc_a), tokenize(doc_b)
    if not ta or not tb:
        return 0.0
    ca, cb = Counter(ta), Counter(tb)
    vocab = set(ca) | set(cb)
    idf = {}
    for w in vocab:
        df = (w in ca) + (w in cb)
        idf[w] = math.log((1 + 2) / (1 + df)) + 1
    va = {w: (1 + math.log(c)) * idf[w] for w, c in ca.items()}
    vb = {w: (1 + math.log(c)) * idf[w] for w, c in cb.items()}
    dot = sum(va[w] * vb.get(w, 0) for w in va)
    na = math.sqrt(sum(v * v for v in va.values()))
    nb = math.sqrt(sum(v * v for v in vb.values()))
    return dot / (na * nb) if na and nb else 0.0


def top_missing_keywords(resume: str, jd: str, skip: set, limit: int = 12) -> list:
    resume_tokens = set(tokenize(resume))
    counts = Counter(tokenize(jd))
    out = []
    for word, n in counts.most_common():
        if word in resume_tokens or word in skip or len(word) < 4:
            continue
        out.append(word)
        if len(out) >= limit:
            break
    return out


ACTION_VERBS = set("""
built designed developed implemented created engineered architected automated optimized improved
reduced increased led managed delivered deployed launched integrated migrated refactored analyzed
researched trained tested debugged resolved streamlined collaborated coordinated mentored presented
established configured maintained modeled visualized wrote programmed achieved won organized
spearheaded accelerated scaled enhanced upgraded documented secured monitored predicted classified
extracted processed cleaned conducted evaluated published contributed initiated owned drove
""".split())
WEAK_VERBS = {"worked", "helped", "assisted", "involved", "tasked", "participated", "responsible", "handled"}
BULLET_LINE = re.compile(r"^\s*(?:[-*•▪●–‣]|\d+[.)])\s+(.*)")
# emoji, box-drawing, dingbats and similar symbols that ATS parsers often garble
ATS_UNFRIENDLY = re.compile("[─-▟☀-➿\U0001f000-\U0001faff�]")

# (label, weight). Weights add up to 45; keyword match supplies the other 55.
_FORMAT_WEIGHTS = {
    "email": 5, "phone": 5, "education": 5, "skills": 5, "experience": 5,
    "length": 5, "metrics": 6, "verbs": 5, "symbols": 4,
}


def ats_checks(resume: str) -> list:
    low = resume.lower()
    words = len(resume.split())
    bullets = [m.group(1) for m in map(BULLET_LINE.match, resume.splitlines()) if m]
    def is_strong(bullet):
        first = bullet.split()[0].lower().strip(",.:") if bullet.split() else ""
        return first not in WEAK_VERBS and (first in ACTION_VERBS or first.endswith("ed"))
    strong = [b for b in bullets if is_strong(b)]
    bad_symbols = len(ATS_UNFRIENDLY.findall(resume))

    checks = [
        ("email", "Contact email present", bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", resume))),
        ("phone", "Phone number present", bool(re.search(r"\+?\d[\d\s\-().]{8,}\d", resume))),
        ("education", "Education section", "education" in low),
        ("skills", "Skills section", "skills" in low),
        ("experience", "Projects or Experience section",
         any(k in low for k in ("projects", "experience", "internship"))),
        ("length", f"Length is reasonable ({words} words)", 250 <= words <= 1000),
        ("metrics", "Has quantified results (numbers/percentages)",
         len(re.findall(r"\d+%|\d+\+|\b\d{2,}\b", resume)) >= 3),
        ("verbs", f"Bullets start with action verbs ({len(strong)}/{len(bullets)})",
         bool(bullets) and len(strong) / len(bullets) >= 0.6),
        ("symbols", "No emojis, icons or table/box characters", bad_symbols == 0),
    ]
    return [{"id": i, "check": c, "passed": p} for i, c, p in checks]


def keyword_coverage(resume: str, jd: str, top: int = 20) -> float:
    resume_tokens = set(tokenize(resume))
    words = [w for w, _ in Counter(tokenize(jd)).most_common() if len(w) >= 4][:top]
    return sum(w in resume_tokens for w in words) / len(words) if words else 0.0


def ats_score(checks: list, skill_score: float, kw_cov: float, has_jd_skills: bool) -> float:
    keyword_part = (40 * skill_score + 15 * kw_cov) if has_jd_skills else 55 * kw_cov
    format_part = sum(_FORMAT_WEIGHTS.get(c["id"], 0) for c in checks if c["passed"])
    return round(keyword_part + format_part, 1)


def analyze(resume: str, jd: str) -> dict:
    jd_skills = extract_skills(jd)
    resume_skills = extract_skills(resume)
    matched = sorted(jd_skills & resume_skills)
    missing = sorted(jd_skills - resume_skills)
    extra = sorted(resume_skills - jd_skills)

    skill_score = len(matched) / len(jd_skills) if jd_skills else 0.0
    text_sim = cosine_tfidf(resume, jd)
    text_score = min(1.0, text_sim * 2.5)  # raw cosine for resume vs JD is usually low

    if jd_skills:
        overall = 0.65 * skill_score + 0.35 * text_score
    else:
        overall = text_score

    checks = ats_checks(resume)
    kw_cov = keyword_coverage(resume, jd)

    return {
        "overall_score": round(overall * 100, 1),
        "ats_score": ats_score(checks, skill_score, kw_cov, bool(jd_skills)),
        "skill_match_pct": round(skill_score * 100, 1),
        "keyword_coverage_pct": round(kw_cov * 100, 1),
        "text_similarity_pct": round(text_sim * 100, 1),
        "matched_skills": matched,
        "missing_skills": missing,
        "extra_skills": extra,
        "missing_keywords": top_missing_keywords(resume, jd, skip=set(matched) | set(missing)),
        "ats_checks": checks,
    }
