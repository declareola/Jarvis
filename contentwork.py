"""Content workbench (Writing 1 specialists 09-12): content strategy, hooks,
editing and multi-format repurposing.

Honesty rules: hooks are templates (statistics must be verified before use —
JARVIS never invents them); repurposing rewrites only what the source text
actually says; edits report readability before/after and never claim a
full human rewrite.
"""

from __future__ import annotations

import re
from typing import Any

import db


class ContentError(Exception):
    pass


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [p.strip() for p in parts if p.strip()]


# ---- Hooks (Writing 1 #10) ----

_HOOK_TEMPLATES = [
    ("question", "What if {topic} changed how you work this week?"),
    ("contrarian", "Most advice about {topic} is wrong. Here is the part nobody says out loud."),
    ("story_first", "It started with a small problem nobody was taking seriously: {topic}."),
    ("mistake", "The costliest mistake in {topic} rarely looks like a mistake at first."),
    ("breakdown", "Let us break {topic} into the three parts that actually matter."),
    ("direct", "{Topic} — explained plainly, with the evidence."),
    ("myth", "Myth: {topic} is only for experts. Reality: it starts with one honest step."),
    ("checklist", "Five checks before you touch {topic} again."),
]


def generate_hooks(topic: str, platform: str = "general", count: int = 5) -> dict[str, Any]:
    if not (topic or "").strip():
        raise ContentError("Topic is empty.")
    topic = topic.strip()
    hooks = []
    for style, template in _HOOK_TEMPLATES[:max(1, min(count, len(_HOOK_TEMPLATES)))]:
        hooks.append({"style": style,
                      "hook": template.format(topic=topic, Topic=topic[:1].upper() + topic[1:])})
    return {"topic": topic, "platform": platform, "hooks": hooks,
            "rule": "Templates, not claims: verify any statistic or quote before publishing. "
                    "Nothing here is posted automatically."}


# ---- Editing (Writing 1 #11) ----

_FILLER = ("just", "really", "very", "actually", "basically", "literally", "quite")


def edit_text(text: str, mode: str = "tighten") -> dict[str, Any]:
    import textintel

    original = text or ""
    if not original.strip():
        raise ContentError("Text is empty.")
    before = textintel.readability(original)
    edited = original
    notes: list[str] = []
    if mode in ("tighten", "polish"):
        sentences = _sentences(edited)
        kept = []
        for sentence in sentences:
            words = sentence.split()
            if len(words) <= 3 and sentence.lower().strip(".!?") in {
                    "so", "well", "and", "but", "yes", "indeed"}:
                notes.append(f"Removed fragment sentence: '{sentence}'")
                continue
            kept.append(sentence)
        edited = " ".join(kept)
        notes.append("Dropped standalone discourse fragments (So/Well/And...) where present.")
    if mode == "polish":
        edited = re.sub(r"\s+", " ", edited).strip()
        edited = re.sub(r"\s+([,.!?])", r"\1", edited)
        notes.append("Normalised spacing and punctuation spacing (mechanical polish only).")
    if mode == "shorten":
        sentences = _sentences(edited)
        target = max(1, (len(sentences) + 1) // 2)
        lowered = re.sub(r"\b(" + "|".join(_FILLER) + r")\b\s*", "", edited, flags=re.I)
        edited = " ".join(_sentences(lowered)[:target])
        notes.append(f"Kept the first {target} of {len(sentences)} sentences and removed filler adverbs.")
    after = textintel.readability(edited)
    return {"mode": mode, "original": original, "edited": edited,
            "readability_before": before, "readability_after": after,
            "notes": notes,
            "rule": "Mechanical light edit. Substantive rewriting stays with the chief_editor specialist."}


# ---- Repurposing (Writing 1 #12) ----

def repurpose(text: str, target_format: str = "thread") -> dict[str, Any]:
    sentences = _sentences(text)
    if not sentences:
        raise ContentError("Text is empty.")
    fmt = (target_format or "thread").lower()
    if fmt == "thread":
        body = "\n\n".join(f"{i}. {s}" for i, s in enumerate(sentences, 1))
    elif fmt == "article_outline":
        body = "\n".join(
            [f"# Outline: {sentences[0][:80]}"]
            + [f"- Section {i}: {s[:100]}" for i, s in enumerate(sentences[1:], 1)]
            + ["- Conclusion: restate the verified takeaway."])
    elif fmt == "short_script":
        body = "\n".join(
            ["[HOOK — use a verified opening, see generate_hooks]"]
            + [f"Point {i}: {s}" for i, s in enumerate(sentences, 1)]
            + ["[CLOSE — one clear call to action]"])
    elif fmt == "newsletter":
        body = f"Subject suggestion: {sentences[0][:60]}\n\n" + "\n\n".join(sentences)
    elif fmt == "summary_card":
        body = " | ".join(sentences[:3])
    else:
        raise ContentError(f"Unknown format '{target_format}'. "
                           "Use thread, article_outline, short_script, newsletter or summary_card.")
    return {"format": fmt, "source_sentences": len(sentences), "result": body,
            "rule": "Reformatted from the source only — no new claims added. "
                    "Review tone and facts before publishing."}


# ---- Content strategy (Writing 1 #09) ----

_PILLARS = ["teach", "story", "proof", "opinion", "offer"]

PIPELINE_STAGES = ["idea", "draft", "review", "ready", "published"]


def content_plan(topic: str, days: int = 7, brand: str = "",
                 platforms: list[str] | None = None) -> dict[str, Any]:
    if not (topic or "").strip():
        raise ContentError("Topic is empty.")
    platforms = platforms or ["general"]
    plan = []
    for day in range(days):
        pillar = _PILLARS[day % len(_PILLARS)]
        hooks = generate_hooks(topic, count=1)["hooks"]
        entry = {"day": day + 1, "pillar": pillar, "topic": topic.strip(),
                 "platform": platforms[day % len(platforms)],
                 "stage": "idea",
                 "suggested_hook": hooks[0]["hook"] if hooks else "",
                 "status": "planned"}
        stored = db.add_content_item(
            title=f"Day {day + 1}: {pillar} — {topic.strip()}"[:200],
            kind="post", stage="idea")
        entry["content_item_id"] = stored["id"]
        plan.append(entry)
    return {"topic": topic, "brand": brand, "days": days, "plan": plan,
            "pipeline": PIPELINE_STAGES,
            "rule": "Plan only. Publishing yourself (or approving each post) keeps quality and "
                    "accountability with Sir."}
