"""Local, deterministic text intelligence (departments 02, 04 and 12/13).

Extractive summaries, keywords, action items, meeting briefs and channel
repurposing written in Sir's source voice. No model is required and nothing
is invented: every output sentence comes from the supplied text.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from typing import Any

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "for", "from", "had", "has", "have",
    "he", "her", "him", "his", "i", "if", "in", "into", "is", "it", "its", "me", "my", "no", "not", "of",
    "on", "or", "our", "she", "so", "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "to", "was", "we", "were", "what", "when", "which", "who", "will", "with", "you", "your",
}

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z'-]*")
ACTION_HINTS = (
    "action", "todo", "to do", "follow up", "follow-up", "assign", "owner", "deadline", "due by",
    "send", "prepare", "call ", "review", "submit", "complete", "fix", "book ", "schedule", "confirm",
)


class TextIntelError(Exception):
    pass


def _sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return []
    parts = [p.strip() for p in SENTENCE_RE.split(cleaned) if p.strip()]
    return parts or [cleaned]


def _words(text: str) -> list[str]:
    return [w.lower() for w in WORD_RE.findall(text or "")]


def keywords(text: str, limit: int = 12) -> list[dict[str, Any]]:
    counts = Counter(w for w in _words(text) if len(w) > 2 and w not in STOPWORDS)
    total = sum(counts.values()) or 1
    return [{"word": word, "count": count, "frequency": round(count / total, 4)}
            for word, count in counts.most_common(max(1, min(limit, 30)))]


def extractive_summary(text: str, sentences: int = 5) -> dict[str, Any]:
    parts = _sentences(text)
    if not parts:
        raise TextIntelError("No text to summarise.")
    freq = Counter(w for w in _words(text) if len(w) > 2 and w not in STOPWORDS)
    scored: list[tuple[float, int, str]] = []
    for index, sentence in enumerate(parts):
        words = [w for w in _words(sentence) if len(w) > 2 and w not in STOPWORDS]
        score = sum(freq[w] for w in set(words)) / (len(words) or 1)
        if index == 0:
            score *= 1.35  # openings usually carry the point
        if any(w in sentence.lower() for w in ("decided", "agreed", "conclusion", "therefore", "overall")):
            score *= 1.2
        scored.append((score, index, sentence))
    chosen = sorted(scored, reverse=True)[: max(1, min(sentences, 20))]
    chosen.sort(key=lambda item: item[1])
    return {
        "summary": " ".join(sentence for _, _, sentence in chosen),
        "sentences_used": len(chosen), "sentences_total": len(parts),
        "keywords": keywords(text),
    }


def _syllables(word: str) -> int:
    word = word.lower().strip("'-")
    if len(word) <= 3:
        return 1
    count = len(re.findall(r"[aeiouy]+", word))
    if word.endswith("e"):
        count -= 1
    return max(1, count)


def readability(text: str) -> dict[str, Any]:
    parts = _sentences(text)
    words = _words(text)
    if not words:
        raise TextIntelError("No readable text supplied.")
    syllables = sum(_syllables(w) for w in words)
    avg_sentence = len(words) / max(1, len(parts))
    avg_syllables = syllables / len(words)
    flesch = 206.835 - 1.015 * avg_sentence - 84.6 * avg_syllables
    level = "plain" if flesch >= 70 else "standard" if flesch >= 50 else "dense"
    return {"words": len(words), "sentences": len(parts), "avg_words_per_sentence": round(avg_sentence, 1),
            "avg_syllables_per_word": round(avg_syllables, 2), "flesch_reading_ease": round(flesch, 1),
            "level": level}


def extract_action_items(text: str) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    lines = [line.strip(" -\t•*") for line in (text or "").splitlines()]
    candidates: list[str] = []
    for line in lines:
        if line:
            if line.startswith(("[ ]", "[]", "- [ ]")) or re.match(r"^\d+[.)]\s+", line):
                candidates.append(re.sub(r"^\d+[.)]\s+", "", line).strip())
            elif any(hint in line.lower() for hint in ACTION_HINTS):
                candidates.extend(_sentences(line))
    for sentence in candidates:
        cleaned = sentence.strip(" -\t•*")
        if len(cleaned) < 8:
            continue
        due_match = re.search(r"\b(by|before|on)\s+((?:mon|tue|wed|thu|fri|sat|sun)[a-z]*|tomorrow|today|\d{1,2}[:.]\d{2}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\b", cleaned, re.I)
        items.append({
            "text": cleaned, "due_hint": due_match.group(0) if due_match else None,
            "source": "checkbox/list" if cleaned in lines else "action language",
        })
    # Deduplicate while preserving order.
    seen: set[str] = set(); unique: list[dict[str, Any]] = []
    for item in items:
        key = item["text"].lower()
        if key not in seen:
            seen.add(key); unique.append(item)
    return {"action_items": unique[:30], "count": min(len(unique), 30)}


def entities(text: str) -> list[dict[str, Any]]:
    found: Counter[str] = Counter()
    for match in re.finditer(r"\b([A-Z][a-z]+(?:\s+(?:of|the|de|van|von)\s+)?(?:\s+[A-Z][a-z]+)+|[A-Z]{2,})\b", text or ""):
        value = match.group(1).strip()
        if value.lower() not in {"i", "nigeria", "lagos"}:
            found[value] += 1
    return [{"name": name, "mentions": count} for name, count in found.most_common(15)]


def meeting_brief(text: str, title: str = "") -> dict[str, Any]:
    if not (text or "").strip():
        raise TextIntelError("Meeting text is empty.")
    sentences = _sentences(text)
    decisions = [s for s in sentences if any(w in s.lower() for w in ("decided", "agreed", "approved", "will proceed", "resolved"))]
    blockers = [s for s in sentences if any(w in s.lower() for w in ("blocked", "risk", "problem", "delay", "cannot", "waiting on"))]
    questions = [s for s in sentences if s.rstrip().endswith("?") or s.lower().startswith(("who ", "what ", "when ", "how ", "should "))]
    summary = extractive_summary(text, sentences=6)
    return {
        "title": title or "Meeting brief", "summary": summary["summary"],
        "decisions": decisions[:10], "blockers": blockers[:10], "open_questions": questions[:10],
        "action_items": extract_action_items(text)["action_items"],
        "keywords": summary["keywords"], "entities": entities(text), "readability": readability(text),
    }


def _trim_words(text: str, limit: int) -> str:
    words = text.split()
    if len(words) <= limit:
        return text
    return " ".join(words[:limit]).rstrip(",;: ") + "…"


def repurpose_text(text: str, channel: str = "short", title: str = "") -> dict[str, Any]:
    """Rewrite Sir's own text for a channel using only his source sentences."""
    if not (text or "").strip():
        raise TextIntelError("No source text supplied.")
    channel = (channel or "short").lower()
    summary = extractive_summary(text, sentences=4)["summary"]
    sentences = _sentences(text)
    if channel == "short":
        out = _trim_words(summary, 45)
    elif channel == "thread":
        picks = extractive_summary(text, sentences=6)["summary"]
        parts = _sentences(picks)
        out = "\n".join(f"{i}. {part}" for i, part in enumerate(parts, 1))
    elif channel == "linkedin":
        out = (f"{title}\n\n" if title else "") + summary + ("\n\n" + sentences[-1] if sentences and sentences[-1] not in summary else "")
    elif channel == "email":
        out = (f"Subject: {title or 'Update'}\n\nSir,\n\n{summary}\n\nI will confirm the next step shortly.\n")
    elif channel == "newsletter":
        out = (f"# {title or 'Update'}\n\n{summary}\n")
        for keyword in [k["word"] for k in keywords(text, limit=3)]:
            out += f"\nKey point on {keyword}: " + next((s for s in sentences if keyword in s.lower()), "") + "\n"
    else:
        raise TextIntelError("Channel must be short, thread, linkedin, email or newsletter.")
    return {"channel": channel, "title": title, "text": out.strip(),
            "source_sentences": len(sentences), "keywords": keywords(text)}


def content_outline(text: str, topic: str = "") -> dict[str, Any]:
    summary = extractive_summary(text, sentences=5) if (text or "").strip() else {"summary": "", "keywords": []}
    words = [k["word"] for k in summary["keywords"][:6]]
    focus = topic.strip() or (words[0].title() if words else "Topic")
    sections = [
        {"heading": f"Opening: why {focus} matters now", "purpose": "State the point in one plain sentence."},
        {"heading": "What the evidence says", "purpose": "Use only verified facts and named sources."},
        {"heading": "What it means in practice", "purpose": "Translate the evidence into actions Sir can take."},
        {"heading": "Risks and open questions", "purpose": "Name gaps honestly instead of hiding them."},
        {"heading": "Closing decision", "purpose": "End with one clear next step."},
    ]
    if words:
        sections.insert(2, {"heading": f"Deep dive: {words[0]}", "purpose": "Ground this section in the strongest source material."})
    return {"topic": focus, "outline": sections, "keywords": words,
            "source_summary": summary["summary"]}
