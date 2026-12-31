"""Knowledge graph over JARVIS's registers (department 03).

Projects, tasks, missions, decisions, priorities, contacts, equipment,
research reports and memories become nodes; explicit links (and the derived
project relationships already in the data) become edges. This is what lets
JARVIS answer "how does this connect?" instead of fetching isolated rows.
"""

from __future__ import annotations

from typing import Any

import db


class KnowledgeError(Exception):
    pass


KINDS = {"project", "task", "mission", "asset", "contact", "report", "memory", "decision", "workflow"}


def _label_for(kind: str, record: dict[str, Any]) -> str:
    return str(record.get("name") or record.get("title") or record.get("content") or record.get("decision") or record.get("id") or "")[:160]


def resolve_record(kind: str, ref: str) -> dict[str, Any] | None:
    kind = (kind or "").strip().lower(); ref = (ref or "").strip()
    if kind not in KINDS or not ref:
        return None
    record: dict[str, Any] | None = None
    if kind == "project":
        record = db.get_project(ref)
    elif kind == "task":
        record = db.get_task(ref)
        if not record:
            matches = [t for t in db.list_tasks(query=ref, limit=20) if t["title"].lower() == ref.lower()]
            record = matches[0] if matches else None
    elif kind == "mission":
        record = db.get_mission(ref)
        if not record:
            matches = [m for m in db.list_missions(query=ref, limit=20) if m["title"].lower() == ref.lower()]
            record = matches[0] if matches else None
    elif kind == "asset":
        record = db.get_asset(ref)
    elif kind == "contact":
        record = db.get_contact(ref)
        if not record:
            matches = [c for c in db.list_contacts(query=ref, limit=20) if c["name"].lower() == ref.lower()]
            record = matches[0] if matches else None
    elif kind == "report":
        record = db.get_research_report(ref)
        if not record:
            matches = [r for r in db.list_research_reports(limit=200) if r["title"].lower() == ref.lower()]
            record = db.get_research_report(matches[0]["id"]) if matches else None
    elif kind == "memory":
        record = db.get_memory(ref)
    elif kind == "decision":
        record = next((d for d in db.list_decisions() if d["id"] == ref), None)
    elif kind == "workflow":
        record = db.get_workflow(ref)
    if not record:
        return None
    return {"kind": kind, "id": str(record["id"]), "label": _label_for(kind, record)}


def _derived_links() -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []

    def add(sk: str, sid: str, sl: str, rel: str, tk: str, tid: str, tl: str) -> None:
        links.append({"source_kind": sk, "source_id": sid, "source_label": sl, "relation": rel,
                      "target_kind": tk, "target_id": tid, "target_label": tl, "origin": "register"})

    projects = {p["id"]: p for p in db.list_projects()}
    for task in db.list_tasks(limit=500):
        if task.get("project_id") and task["project_id"] in projects:
            add("task", task["id"], task["title"], "belongs to", "project", task["project_id"], projects[task["project_id"]]["name"])
    for mission in db.list_missions(limit=300):
        if mission.get("project_id") and mission["project_id"] in projects:
            add("mission", mission["id"], mission["title"], "advances", "project", mission["project_id"], projects[mission["project_id"]]["name"])
    for decision in db.list_decisions():
        project = projects.get(decision["project_id"])
        if project:
            add("decision", decision["id"], decision["decision"][:80], "recorded for", "project", project["id"], project["name"])
    for priority in db.list_priorities():
        if priority.get("project_id") and priority["project_id"] in projects:
            add("priority", priority["id"], priority["title"], "prioritises", "project", priority["project_id"], projects[priority["project_id"]]["name"])
    return links


def all_links() -> list[dict[str, Any]]:
    explicit = [{**link, "origin": "explicit"} for link in db.list_knowledge_links(limit=500)]
    return explicit + _derived_links()


def related(kind: str, ref: str) -> dict[str, Any]:
    node = resolve_record(kind, ref)
    if not node:
        raise KnowledgeError(f"Could not find a {kind} record matching '{ref}'.")
    links = [link for link in all_links()
             if (link["source_kind"] == node["kind"] and link["source_id"] == node["id"])
             or (link["target_kind"] == node["kind"] and link["target_id"] == node["id"])]
    neighbours: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for link in links:
        if link["source_kind"] == node["kind"] and link["source_id"] == node["id"]:
            other_kind, other_id, other_label = link["target_kind"], link["target_id"], link["target_label"]
        else:
            other_kind, other_id, other_label = link["source_kind"], link["source_id"], link["source_label"]
        key = (other_kind, other_id)
        if key not in seen:
            seen.add(key)
            neighbours.append({"kind": other_kind, "id": other_id, "label": other_label})
    return {"node": node, "links": links, "neighbours": neighbours, "count": len(links)}


def graph_overview() -> dict[str, Any]:
    links = all_links()
    projects = db.list_projects()
    linked_project_ids = {l["target_id"] for l in links if l["target_kind"] == "project"} | \
                         {l["source_id"] for l in links if l["source_kind"] == "project"}
    assets = db.list_assets(limit=200)
    assets_without_events = [a["name"] for a in assets if len(db.list_asset_events(a["id"], limit=5)) <= 1]
    kind_counts: dict[str, int] = {}
    for link in links:
        kind_counts[link["source_kind"]] = kind_counts.get(link["source_kind"], 0) + 1
        kind_counts[link["target_kind"]] = kind_counts.get(link["target_kind"], 0) + 1
    return {
        "generated_at": db.utc_iso(),
        "link_count": len(links),
        "explicit_links": len(db.list_knowledge_links(limit=500)),
        "derived_links": len(links) - len(db.list_knowledge_links(limit=500)),
        "node_mentions_by_kind": kind_counts,
        "isolated_projects": [p["name"] for p in projects if p["id"] not in linked_project_ids],
        "assets_without_recent_events": assets_without_events[:20],
        "links_sample": links[:30],
    }


def link_records(source_kind: str, source_ref: str, relation: str, target_kind: str, target_ref: str) -> dict[str, Any]:
    source = resolve_record(source_kind, source_ref)
    target = resolve_record(target_kind, target_ref)
    if not source:
        raise KnowledgeError(f"Could not find source {source_kind} record '{source_ref}'.")
    if not target:
        raise KnowledgeError(f"Could not find target {target_kind} record '{target_ref}'.")
    relation = (relation or "").strip()
    if not relation:
        raise KnowledgeError("A relation is required, e.g. 'depends on', 'informs' or 'owns'.")
    return db.add_knowledge_link(source["kind"], source["id"], source["label"], relation,
                                 target["kind"], target["id"], target["label"])
