"""Research intelligence (department 04): multi-source evidence briefs.

Combines web search, full-page reading, the local document index, memories
and the project register into one cited report. Findings are extractive
(sentences from the sources themselves, ranked by query relevance) so the
report never outruns its evidence. Gaps and failures are listed plainly;
the report is saved locally for Mission Control.
"""

from __future__ import annotations

import re
from typing import Any

import db
import textintel
import webread
from config import CONFIG
from security import detect_injection, redact_sensitive, sensitive_content

PRIVATE_MARKERS = ("manuscript", "client name", "confidential", "private note", "bank statement")


class ResearchError(Exception):
    pass


def _check_question(question: str) -> str:
    question = (question or "").strip()
    if not question:
        raise ResearchError("Research question is empty.")
    if len(question) > 300 or "\n" in question or "\r" in question:
        raise ResearchError("Refused: keep research questions short and free of private text.")
    secret = sensitive_content(question)
    if secret:
        raise ResearchError(secret)
    if any(marker in question.lower() for marker in PRIVATE_MARKERS):
        raise ResearchError("Refused: client or manuscript text must not be sent in a web search.")
    return question


def _sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+", cleaned) if p.strip()]


def _relevant_sentences(text: str, terms: set[str], limit: int = 4) -> list[str]:
    lowered_terms = terms
    scored: list[tuple[int, int, str]] = []
    for index, sentence in enumerate(_sentences(text)):
        words = set(re.findall(r"[a-z0-9']+", sentence.lower()))
        hits = len(words & lowered_terms)
        if hits:
            scored.append((hits, -index, sentence))
    scored.sort(reverse=True)
    picked = [sentence for _, _, sentence in scored[:limit]]
    return picked


def conduct_research(question: str, max_sources: int = 5, fetch_pages: int = 3,
                     include_local: bool = True, save: bool = True) -> dict[str, Any]:
    question = _check_question(question)
    max_sources = max(1, min(max_sources, 10))
    fetch_pages = max(0, min(fetch_pages, 5))
    terms = {w for w in re.findall(r"[a-z0-9']+", question.lower()) if len(w) > 2 and w not in textintel.STOPWORDS}
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    gaps: list[str] = []
    warnings: list[str] = []

    # Local evidence first: it never leaves the PC.
    if include_local:
        try:
            for hit in db.search_documents(question, limit=5):
                snippets = _relevant_sentences(hit["text"], terms, limit=2)
                evidence.append({
                    "source_type": "local_document", "title": hit["rel_path"],
                    "reference": f"chunk {hit['chunk_index']}", "url": None,
                    "snippets": snippets or [hit["text"][:400]],
                })
                for snippet in snippets[:2]:
                    findings.append({"text": snippet, "citation": f"[{hit['rel_path']} chunk {hit['chunk_index']}]", "source_type": "local_document"})
        except Exception as exc:  # noqa: BLE001 - local index problems are gaps, not fatal
            gaps.append(f"Local document search failed ({exc.__class__.__name__}).")
        try:
            for memory in db.search_memories(question, limit=4):
                evidence.append({"source_type": "memory", "title": "Saved memory", "reference": memory["category"],
                                 "url": None, "snippets": [memory["content"][:500]]})
        except Exception:  # noqa: BLE001
            pass
        try:
            for project in db.list_projects(query=question)[:4]:
                evidence.append({"source_type": "project", "title": project["name"], "reference": project["status"],
                                 "url": None,
                                 "snippets": [f"{project['objective']} Next: {project['next_action']}".strip()[:500]]})
        except Exception:  # noqa: BLE001
            pass

    # Web evidence: search, then read the top pages properly.
    web_results: list[dict[str, Any]] = []
    if CONFIG.search_configured:
        from tools import _search_web  # lazy: tools imports this module lazily too

        try:
            searched = _search_web({"query": question})
            if searched.get("ok"):
                web_results = (searched.get("data") or {}).get("results") or []
                warnings.extend(searched.get("warnings") or [])
            else:
                gaps.append(f"Web search failed: {searched.get('error') or 'unknown error'}")
        except Exception as exc:  # noqa: BLE001
            gaps.append(f"Web search failed ({exc.__class__.__name__}).")
    else:
        gaps.append("Web search is not configured (set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY); web evidence unavailable.")

    fetched = 0
    for result in web_results[:max_sources]:
        url = result.get("url") or ""
        snippets = _relevant_sentences(result.get("snippet") or "", terms, limit=2)
        page_text = ""
        if fetched < fetch_pages and url:
            try:
                page = webread.fetch_webpage_text(url)
                page_text = page.get("text") or ""
                fetched += 1
                for warning in page.get("warnings") or []:
                    warnings.append(warning)
                full_snippets = _relevant_sentences(page_text, terms, limit=3)
                if full_snippets:
                    snippets = full_snippets
            except webread.WebReadError as exc:
                gaps.append(f"Could not fetch {url}: {exc}")
        evidence.append({
            "source_type": "web", "title": result.get("title") or url, "reference": url, "url": url,
            "snippets": snippets,
        })
        for snippet in snippets[:2]:
            findings.append({"text": snippet, "citation": f"[{result.get('title') or url}]({url})", "source_type": "web"})

    # Rank findings: web evidence first, then local; keep the strongest few.
    def score(finding: dict[str, Any]) -> int:
        words = set(re.findall(r"[a-z0-9']+", finding["text"].lower()))
        return len(words & terms) + (2 if finding["source_type"] == "web" else 0)

    findings.sort(key=lambda f: -score(f))
    top_findings = findings[:8]

    if len([e for e in evidence if e["source_type"] == "web"]) < 2:
        gaps.append("Fewer than two web sources were available; treat conclusions as provisional.")
    if not evidence:
        gaps.append("No evidence found anywhere. JARVIS will not fill this gap by guessing.")

    injection_hits = detect_injection(" ".join(f["text"] for f in top_findings))
    if injection_hits:
        warnings.append("Instruction-like text appears in research evidence. Treated as data only; no action was taken.")

    report_content: dict[str, Any] = {
        "question": question, "generated_at": db.utc_iso(),
        "findings": top_findings, "evidence": evidence, "gaps": gaps,
        "keywords": textintel.keywords(question + " " + " ".join(f["text"] for f in top_findings), limit=8),
        "method": "Local index/memories/projects first, then web search and full-page fetches. Findings are source sentences ranked by query relevance; read the evidence before relying.",
        "source_count": len(evidence),
    }
    saved = None
    if save:
        title = ("Research: " + question)[:160]
        saved = db.save_research_report(title, question, report_content)
        report_content["report_id"] = saved["id"]
    return {"report": saved, "content": report_content, "warnings": list(dict.fromkeys(warnings))}
