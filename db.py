"""SQLite storage with FTS5 keyword search. All timestamps in UTC."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Iterator

from config import CONFIG
from security import format_lagos, fts_query, parse_utc, redact_sensitive, sensitive_content, utc_iso

MEMORY_CATEGORIES = (
    "profile",
    "preference",
    "project",
    "decision",
    "correction",
    "temporary",
)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _refuse_sensitive(value: Any) -> None:
    """Keep the storage layer safe even when a caller bypasses the API."""
    if isinstance(value, str):
        secret = sensitive_content(value)
        if secret:
            raise ValueError(secret)
    elif isinstance(value, dict):
        for item in value.values():
            _refuse_sensitive(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _refuse_sensitive(item)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    CONFIG.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CONFIG.db_path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    # FULL synchronous: a committed write survives OS crash/power loss, not
    # just an app crash — Sir's work must not be lost (docs/PERSISTENCE.md).
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed',
    expires_at TEXT,
    updated_at TEXT NOT NULL,
    use_count INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    objective TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unverified',
    next_action TEXT NOT NULL DEFAULT '',
    deadline_at TEXT,
    updated_at TEXT NOT NULL,
    percent_complete INTEGER,
    plan TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    original_deadline_at TEXT,
    deadline_history TEXT NOT NULL DEFAULT '[]',
    challenges TEXT NOT NULL DEFAULT '',
    dependencies TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tool_log (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    input TEXT NOT NULL,
    result TEXT NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    input TEXT NOT NULL,
    preview TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS priorities (
    id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE CHECK (position BETWEEN 1 AND 3),
    title TEXT NOT NULL,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS email_drafts (
    id TEXT PRIMARY KEY,
    to_addr TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_email_drafts_status ON email_drafts(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_priorities_position ON priorities(position);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    priority TEXT NOT NULL DEFAULT 'normal',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    percent_complete INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    register_status TEXT NOT NULL DEFAULT '',
    dependencies TEXT NOT NULL DEFAULT '[]',
    work_completed TEXT NOT NULL DEFAULT '',
    outstanding_work TEXT NOT NULL DEFAULT '',
    challenges TEXT NOT NULL DEFAULT '',
    next_action TEXT NOT NULL DEFAULT '',
    original_due_at TEXT,
    deadline_history TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, due_at);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);

CREATE TABLE IF NOT EXISTS missions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    objective TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned',
    specialist TEXT NOT NULL DEFAULT 'general',
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mission_steps (
    id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    specialist TEXT NOT NULL DEFAULT 'general',
    status TEXT NOT NULL DEFAULT 'pending',
    detail TEXT NOT NULL DEFAULT '',
    order_index INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mission_steps_mission ON mission_steps(mission_id, order_index);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    definition_json TEXT NOT NULL DEFAULT '{"steps":[]}',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_runs (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'running',
    result_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_workflow ON workflow_runs(workflow_id, started_at);

CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    organization TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contacts_name ON contacts(name);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL DEFAULT 'other',
    location TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unknown',
    telemetry_json TEXT NOT NULL DEFAULT '{}',
    maintenance_due_at TEXT,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asset_events (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_asset_events_asset ON asset_events(asset_id, created_at);

CREATE TABLE IF NOT EXISTS research_reports (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    content_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS file_snapshots (
    path TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    size INTEGER NOT NULL,
    digest TEXT NOT NULL,
    modified_at TEXT,
    captured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_links (
    id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_label TEXT NOT NULL DEFAULT '',
    relation TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_links_source ON knowledge_links(source_kind, source_id);
CREATE INDEX IF NOT EXISTS idx_links_target ON knowledge_links(target_kind, target_id);

CREATE TABLE IF NOT EXISTS news_items (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    is_breaking INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_news_fetched ON news_items(fetched_at);
CREATE INDEX IF NOT EXISTS idx_news_breaking ON news_items(is_breaking, seen);

CREATE TABLE IF NOT EXISTS security_events (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_security_created ON security_events(created_at);

CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL DEFAULT '',
    rating INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_reviews (
    id TEXT PRIMARY KEY,
    report TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Operating-partner divisions (25-division build)
CREATE TABLE IF NOT EXISTS life_goals (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, area TEXT NOT NULL DEFAULT 'personal',
    horizon TEXT NOT NULL DEFAULT 'medium', target_date TEXT, progress REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active', notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS habits (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, cadence TEXT NOT NULL DEFAULT 'daily',
    target_per_week INTEGER NOT NULL DEFAULT 7, archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS habit_logs (
    id TEXT PRIMARY KEY, habit_id TEXT NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
    logged_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS commitments (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, person TEXT NOT NULL DEFAULT '',
    project_id TEXT, due_at TEXT, status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS important_dates (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL,
    recurrence TEXT NOT NULL DEFAULT 'yearly', person TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS expenses (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, amount REAL NOT NULL, currency TEXT NOT NULL DEFAULT 'NGN',
    kind TEXT NOT NULL DEFAULT 'expense', category TEXT NOT NULL DEFAULT 'general',
    spent_at TEXT NOT NULL, account TEXT NOT NULL DEFAULT '', subscription INTEGER NOT NULL DEFAULT 0,
    renewal_at TEXT, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_spent ON expenses(spent_at);
CREATE TABLE IF NOT EXISTS budgets (
    id TEXT PRIMARY KEY, category TEXT NOT NULL, period TEXT NOT NULL DEFAULT 'monthly',
    amount REAL NOT NULL, currency TEXT NOT NULL DEFAULT 'NGN', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices (
    id TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE, title TEXT NOT NULL, client TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL, currency TEXT NOT NULL DEFAULT 'NGN', status TEXT NOT NULL DEFAULT 'draft',
    issued_at TEXT, due_at TEXT, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS debts (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, creditor TEXT NOT NULL DEFAULT '', amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'NGN', due_at TEXT, status TEXT NOT NULL DEFAULT 'open',
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS opportunities (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'business',
    description TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '', deadline_at TEXT,
    value_estimate REAL, currency TEXT NOT NULL DEFAULT 'NGN', score REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'new', eligibility_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brands (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, handles TEXT NOT NULL DEFAULT '',
    voice TEXT NOT NULL DEFAULT '', assets_notes TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mentions (
    id TEXT PRIMARY KEY, brand_id TEXT, title TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '', sentiment TEXT NOT NULL DEFAULT 'neutral',
    flagged INTEGER NOT NULL DEFAULT 0, detected_at TEXT NOT NULL, updated_at TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS negotiations (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, counterparty TEXT NOT NULL DEFAULT '',
    our_position TEXT NOT NULL DEFAULT '', their_offer TEXT NOT NULL DEFAULT '',
    leverage TEXT NOT NULL DEFAULT '', threshold_notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'preparing', outcome TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS legal_matters (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'contract',
    counterparty TEXT NOT NULL DEFAULT '', deadline_at TEXT, status TEXT NOT NULL DEFAULT 'open',
    risk_notes TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, level INTEGER NOT NULL DEFAULT 0,
    target INTEGER NOT NULL DEFAULT 3, notes TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS study_sessions (
    id TEXT PRIMARY KEY, topic TEXT NOT NULL, minutes INTEGER NOT NULL DEFAULT 0,
    logged_at TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS reading_items (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'want', created_at TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS health_logs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, value REAL, unit TEXT NOT NULL DEFAULT '',
    logged_at TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS travel_trips (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, destination TEXT NOT NULL DEFAULT '',
    starts_at TEXT, ends_at TEXT, budget_amount REAL, currency TEXT NOT NULL DEFAULT 'NGN',
    status TEXT NOT NULL DEFAULT 'planning', notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, organization TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT 'new', value REAL,
    currency TEXT NOT NULL DEFAULT 'NGN', source TEXT NOT NULL DEFAULT '',
    last_contact_at TEXT, next_followup_at TEXT, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suppliers (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, contact TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '', rating INTEGER, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_items (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'app',
    notes TEXT NOT NULL DEFAULT '', review_due_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS content_items (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'post',
    brand_id TEXT, stage TEXT NOT NULL DEFAULT 'idea', publish_at TEXT,
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decision_records (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, options TEXT NOT NULL DEFAULT '[]',
    recommendation TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open',
    outcome TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

-- JARVIS Strategic Intelligence Institute (JSII): investigations, evidence
-- ledger, source register, intelligence products, watch topics, advantage
-- positions. See docs/JARVIS_Strategic_Investigative_Intelligence.pdf.
CREATE TABLE IF NOT EXISTS investigations (
    id TEXT PRIMARY KEY, title TEXT NOT NULL,
    bureau TEXT NOT NULL DEFAULT 'investigative',
    subject_type TEXT NOT NULL DEFAULT 'topic', subject_name TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '', depth TEXT NOT NULL DEFAULT 'full',
    status TEXT NOT NULL DEFAULT 'assigned', impact TEXT NOT NULL DEFAULT 'standard',
    priority INTEGER NOT NULL DEFAULT 3,
    investigator_role TEXT NOT NULL DEFAULT '', verifier_role TEXT NOT NULL DEFAULT '',
    verification_verdict TEXT NOT NULL DEFAULT '', verification_notes TEXT NOT NULL DEFAULT '',
    confidence TEXT NOT NULL DEFAULT 'unknown',
    conflict_of_interest TEXT NOT NULL DEFAULT '',
    deadline_at TEXT, findings_summary TEXT NOT NULL DEFAULT '', next_steps TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_investigations_status ON investigations(status);

CREATE TABLE IF NOT EXISTS evidence_items (
    id TEXT PRIMARY KEY, investigation_id TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    claim TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'unverified',
    stance TEXT NOT NULL DEFAULT 'contextual',
    source_name TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT 'other', reliability TEXT NOT NULL DEFAULT 'unknown',
    independent_group TEXT NOT NULL DEFAULT '', excerpt TEXT NOT NULL DEFAULT '',
    event_at TEXT, captured_at TEXT, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_inv ON evidence_items(investigation_id);

CREATE TABLE IF NOT EXISTS intel_sources (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'other',
    url TEXT NOT NULL DEFAULT '', reliability_notes TEXT NOT NULL DEFAULT '',
    independence_group TEXT NOT NULL DEFAULT '',
    confidential INTEGER NOT NULL DEFAULT 0, handling_notes TEXT NOT NULL DEFAULT '',
    last_used_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intel_products (
    id TEXT PRIMARY KEY, investigation_id TEXT,
    product_type TEXT NOT NULL DEFAULT 'investigative_dossier', title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft', confidence TEXT NOT NULL DEFAULT 'unknown',
    summary TEXT NOT NULL DEFAULT '', body_path TEXT NOT NULL DEFAULT '',
    conflict_of_interest TEXT NOT NULL DEFAULT '', correction_history TEXT NOT NULL DEFAULT '[]',
    published_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_intel_products_status ON intel_products(status);

CREATE TABLE IF NOT EXISTS intel_watch_topics (
    id TEXT PRIMARY KEY, topic TEXT NOT NULL, bureau TEXT NOT NULL DEFAULT 'foresight',
    why_it_matters TEXT NOT NULL DEFAULT '', early_warning_indicators TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'monitoring', review_due_at TEXT, last_reviewed_at TEXT,
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS advantage_positions (
    id TEXT PRIMARY KEY, area TEXT NOT NULL DEFAULT 'professional',
    subject TEXT NOT NULL DEFAULT '', viewpoint TEXT NOT NULL DEFAULT '',
    evidence_refs TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'developing',
    review_due_at TEXT, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

-- JARVIS OMEGA governance, safety control plane and autonomous systems
-- (docs/JARVIS_OMEGA_Master_Architecture.pdf §§16, 27, 36-40): singleton
-- safety state, manufacturer interlocks, robot fleet + missions, agent
-- conflict register, controlled-improvement proposals.
CREATE TABLE IF NOT EXISTS safety_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    mode TEXT NOT NULL DEFAULT 'normal',
    reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS safety_interlocks (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, device TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'untested', tested_at TEXT,
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS robots (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'mobile',
    connection TEXT NOT NULL DEFAULT 'none', status TEXT NOT NULL DEFAULT 'registered',
    battery_pct REAL, safety_boundary TEXT NOT NULL DEFAULT '',
    telemetry_summary TEXT NOT NULL DEFAULT '', last_telemetry_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS robot_missions (
    id TEXT PRIMARY KEY, robot_id TEXT NOT NULL REFERENCES robots(id) ON DELETE CASCADE,
    objective TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned',
    steps_json TEXT NOT NULL DEFAULT '[]', safe_stop_criteria TEXT NOT NULL DEFAULT '',
    return_to_base INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_robot_missions_robot ON robot_missions(robot_id);
CREATE TABLE IF NOT EXISTS agent_conflicts (
    id TEXT PRIMARY KEY, division_a TEXT NOT NULL DEFAULT '', division_b TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL, positions_json TEXT NOT NULL DEFAULT '[]',
    resolution TEXT NOT NULL DEFAULT '', escalated INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS improvement_proposals (
    id TEXT PRIMARY KEY, limitation TEXT NOT NULL, proposal TEXT NOT NULL,
    division TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'proposed',
    approval_ref TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

-- Prompt Library v2 agent framework + Billionaire 2027 wealth charter:
-- agent definitions/evaluations, technology evaluations, pricing analyses,
-- job applications, household inventory + meal plans, itineraries,
-- meetings + actions, wealth opportunities/positions/target/assessments.
CREATE TABLE IF NOT EXISTS agent_definitions (
    id TEXT PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    mission TEXT NOT NULL DEFAULT '', target_user TEXT NOT NULL DEFAULT '',
    expected_outcome TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT '',
    limitations TEXT NOT NULL DEFAULT '', inputs_json TEXT NOT NULL DEFAULT '{}',
    permissions_json TEXT NOT NULL DEFAULT '{}', output_structure_json TEXT NOT NULL DEFAULT '[]',
    qa_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_evaluations (
    id TEXT PRIMARY KEY, agent_key TEXT NOT NULL, scores_json TEXT NOT NULL DEFAULT '{}',
    total REAL NOT NULL DEFAULT 0, band TEXT NOT NULL DEFAULT '', security_override INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '', evaluator TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_evals_key ON agent_evaluations(agent_key);
CREATE TABLE IF NOT EXISTS tech_evaluations (
    id TEXT PRIMARY KEY, repo_name TEXT NOT NULL, repo_url TEXT NOT NULL DEFAULT '',
    responsibility TEXT NOT NULL DEFAULT '', criteria_json TEXT NOT NULL DEFAULT '{}',
    verdict TEXT NOT NULL DEFAULT 'candidate', assessment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pricing_analyses (
    id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', inputs_json TEXT NOT NULL DEFAULT '{}',
    results_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_applications (
    id TEXT PRIMARY KEY, role_title TEXT NOT NULL, company TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'researching',
    deadline_at TEXT, requirements_json TEXT NOT NULL DEFAULT '{}',
    cv_match_json TEXT NOT NULL DEFAULT '{}', gaps_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS household_items (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'pantry',
    quantity REAL NOT NULL DEFAULT 1, unit TEXT NOT NULL DEFAULT '', expiry_at TEXT,
    location TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meal_plans (
    id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', household_size INTEGER NOT NULL DEFAULT 1,
    days INTEGER NOT NULL DEFAULT 5, meals_json TEXT NOT NULL DEFAULT '[]',
    shopping_json TEXT NOT NULL DEFAULT '[]', estimated_cost REAL,
    allergy_flags_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS itineraries (
    id TEXT PRIMARY KEY, trip_name TEXT NOT NULL, legs_json TEXT NOT NULL DEFAULT '[]',
    stays_json TEXT NOT NULL DEFAULT '[]', costs_json TEXT NOT NULL DEFAULT '[]',
    buffers_json TEXT NOT NULL DEFAULT '[]', checklist_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meetings (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, meeting_at TEXT,
    attendees_json TEXT NOT NULL DEFAULT '[]', source_kind TEXT NOT NULL DEFAULT 'notes',
    summary TEXT NOT NULL DEFAULT '', brief_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_actions (
    id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    action TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', deadline_hint TEXT NOT NULL DEFAULT '',
    due_at TEXT, priority TEXT NOT NULL DEFAULT 'normal', status TEXT NOT NULL DEFAULT 'open',
    classification TEXT NOT NULL DEFAULT 'action', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_meeting_actions_meeting ON meeting_actions(meeting_id);
CREATE TABLE IF NOT EXISTS wealth_opportunities (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, organisation TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '', country TEXT NOT NULL DEFAULT '', industry TEXT NOT NULL DEFAULT '',
    opp_type TEXT NOT NULL DEFAULT 'commercial', amount_estimate REAL, amount_label TEXT NOT NULL DEFAULT 'unknown',
    deadline_at TEXT, eligibility TEXT NOT NULL DEFAULT '', gaps TEXT NOT NULL DEFAULT '',
    effort_hours REAL, status TEXT NOT NULL DEFAULT 'discovered', stage TEXT NOT NULL DEFAULT '',
    scores_json TEXT NOT NULL DEFAULT '{}', total_score REAL, gates_json TEXT NOT NULL DEFAULT '{}',
    commercial_value_est REAL, value_label TEXT NOT NULL DEFAULT 'estimate', notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wealth_opps_status ON wealth_opportunities(status);
CREATE TABLE IF NOT EXISTS wealth_positions (
    id TEXT PRIMARY KEY, label TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'asset',
    amount REAL NOT NULL DEFAULT 0, currency TEXT NOT NULL DEFAULT '', verified INTEGER NOT NULL DEFAULT 0,
    source_note TEXT NOT NULL DEFAULT '', as_of TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wealth_target (
    id INTEGER PRIMARY KEY CHECK (id = 1), amount REAL, currency TEXT NOT NULL DEFAULT '',
    target_date TEXT, confirmed INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commercialisation_assessments (
    id TEXT PRIMARY KEY, project_name TEXT NOT NULL, what_exists TEXT NOT NULL DEFAULT '',
    sellable_now TEXT NOT NULL DEFAULT '', buyer TEXT NOT NULL DEFAULT '',
    price_hypothesis TEXT NOT NULL DEFAULT '', price_label TEXT NOT NULL DEFAULT 'estimate',
    delivery_route TEXT NOT NULL DEFAULT '', resources_needed TEXT NOT NULL DEFAULT '',
    first_customer_step TEXT NOT NULL DEFAULT '', classification TEXT NOT NULL DEFAULT 'unassessed',
    priority INTEGER NOT NULL DEFAULT 3, notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

-- SENTINEL (docs/SENTINEL.md): append-only, hash-chained security events.
-- Rows are never updated/deleted by any tool; prev_hash chains tampering out.
CREATE TABLE IF NOT EXISTS sentinel_events (
    id TEXT PRIMARY KEY, level TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '', blocked TEXT NOT NULL DEFAULT '',
    sir_action TEXT NOT NULL DEFAULT '', prev_hash TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sentinel_created ON sentinel_events(created_at);
-- WEALTH ENGINE (docs/WEALTH_ENGINE.md): Sir's hunter profile (singleton),
-- the 9-stage opportunity pipeline with 1-5 component scores, honest
-- attempts log, and the books income stream. Amounts stay estimates until
-- business_transactions prove cash (per-currency, never summed).
CREATE TABLE IF NOT EXISTS wealth_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weekly_hours REAL, starting_budget REAL, budget_currency TEXT NOT NULL DEFAULT 'NGN',
    income_target REAL, target_date TEXT NOT NULL DEFAULT '', risk_limit TEXT NOT NULL DEFAULT '',
    assets_contacts TEXT NOT NULL DEFAULT '', wont_do TEXT NOT NULL DEFAULT '',
    skills_notes TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS engine_opportunities (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, sector TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'verify', status TEXT NOT NULL DEFAULT 'queued',
    score_demand INTEGER NOT NULL DEFAULT 0, score_ability INTEGER NOT NULL DEFAULT 0,
    score_access INTEGER NOT NULL DEFAULT 0, score_profit INTEGER NOT NULL DEFAULT 0,
    score_speed INTEGER NOT NULL DEFAULT 0, engine_score INTEGER NOT NULL DEFAULT 0,
    expected_value REAL, currency TEXT NOT NULL DEFAULT 'NGN', cost_estimate REAL,
    next_action TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT 'JARVIS',
    due_at TEXT, stop_limit TEXT NOT NULL DEFAULT '', buyer TEXT NOT NULL DEFAULT '',
    offer TEXT NOT NULL DEFAULT '', price_notes TEXT NOT NULL DEFAULT '',
    red_flags TEXT NOT NULL DEFAULT '', diagnosis TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_engine_opps_status ON engine_opportunities(status);
CREATE TABLE IF NOT EXISTS engine_attempts (
    id TEXT PRIMARY KEY, opportunity_id TEXT NOT NULL, outcome TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
-- IDEA HUNTER (docs/IDEA_HUNTER.md): publicly-shown IdeaBrowser ideas,
-- harvested daily, deduped by slug; verdict = Wealth Engine scoring mapped
-- transparently from the idea's own published metrics. Paywall content is
-- never fetched or stored — access_level records only what was public.
CREATE TABLE IF NOT EXISTS harvested_ideas (
    id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, url TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '',
    ib_index REAL, downloads_text TEXT NOT NULL DEFAULT '',
    arr_range TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}', access_level TEXT NOT NULL DEFAULT 'public',
    verdict_json TEXT NOT NULL DEFAULT '{}', engine_opportunity_id TEXT NOT NULL DEFAULT '',
    exported_at TEXT NOT NULL DEFAULT '', first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_harvested_seen ON harvested_ideas(last_seen_at);
CREATE TABLE IF NOT EXISTS ops_activity_log (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    project_id TEXT NOT NULL DEFAULT '',
    task_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'recorded',
    mode TEXT NOT NULL DEFAULT 'online',
    payload_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    synced_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ops_activity_sync ON ops_activity_log(synced_at, ts);
CREATE TABLE IF NOT EXISTS ops_reports (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    wat_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sent',
    sent_at TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(kind, wat_date)
);
CREATE TABLE IF NOT EXISTS ops_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    mode TEXT NOT NULL DEFAULT 'unknown',
    last_sync_at TEXT,
    last_sync_status TEXT NOT NULL DEFAULT '',
    last_monitor_at TEXT,
    alert_fingerprint_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS engine_campaigns (
    id TEXT PRIMARY KEY, offer TEXT NOT NULL, platform TEXT NOT NULL DEFAULT '',
    audience TEXT NOT NULL DEFAULT '', hook TEXT NOT NULL DEFAULT '',
    asset TEXT NOT NULL DEFAULT '', call_to_action TEXT NOT NULL DEFAULT '',
    timing TEXT NOT NULL DEFAULT '', viewers INTEGER NOT NULL DEFAULT 0,
    leads INTEGER NOT NULL DEFAULT 0, customers INTEGER NOT NULL DEFAULT 0,
    repeat_customers INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS engine_books (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, reader TEXT NOT NULL DEFAULT '',
    promise TEXT NOT NULL DEFAULT '', cover_notes TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '', keywords TEXT NOT NULL DEFAULT '',
    price REAL, currency TEXT NOT NULL DEFAULT 'NGN', channels TEXT NOT NULL DEFAULT '',
    launch_plan TEXT NOT NULL DEFAULT '', promo_plan TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'concept', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

-- Per-business money measurement (ITECH GROUPS NIGERIA etc.): every recorded
-- in/out flow so "how much has been made" is provable from records, per currency.
CREATE TABLE IF NOT EXISTS business_transactions (
    id TEXT PRIMARY KEY, business_name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'income',
    amount REAL NOT NULL DEFAULT 0, currency TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '', counterparty TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '', txn_date TEXT, reference TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_business_txn_name ON business_transactions(business_name);

-- Mk II cognition core: autonomy policies per domain, deliberation records,
-- compiled execution plans.
CREATE TABLE IF NOT EXISTS autonomy_policies (
    id TEXT PRIMARY KEY, domain TEXT NOT NULL UNIQUE, level INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliberation_records (
    id TEXT PRIMARY KEY, topic TEXT NOT NULL, lenses_json TEXT NOT NULL DEFAULT '[]',
    consensus TEXT NOT NULL DEFAULT '', recommendation TEXT NOT NULL DEFAULT '',
    dissent_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_records (
    id TEXT PRIMARY KEY, goal TEXT NOT NULL, steps_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'compiled', results_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    pages INTEGER,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_path ON document_chunks(path);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(text, rel_path, content='document_chunks', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON document_chunks BEGIN
  INSERT INTO documents_fts(rowid, text, rel_path) VALUES (new.rowid, new.text, new.rel_path);
END;
CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON document_chunks BEGIN
  INSERT INTO documents_fts(documents_fts, rowid, text, rel_path) VALUES('delete', old.rowid, old.text, old.rel_path);
END;
CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON document_chunks BEGIN
  INSERT INTO documents_fts(documents_fts, rowid, text, rel_path) VALUES('delete', old.rowid, old.text, old.rel_path);
  INSERT INTO documents_fts(rowid, text, rel_path) VALUES (new.rowid, new.text, new.rel_path);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(content, category, content='memories', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, content, category) VALUES (new.rowid, new.content, new.category);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.rowid, old.content, old.category);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.rowid, old.content, old.category);
  INSERT INTO memories_fts(rowid, content, category) VALUES (new.rowid, new.content, new.category);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS projects_fts USING fts5(name, objective, next_action, content='projects', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS projects_ai AFTER INSERT ON projects BEGIN
  INSERT INTO projects_fts(rowid, name, objective, next_action) VALUES (new.rowid, new.name, new.objective, new.next_action);
END;
CREATE TRIGGER IF NOT EXISTS projects_ad AFTER DELETE ON projects BEGIN
  INSERT INTO projects_fts(projects_fts, rowid, name, objective, next_action) VALUES('delete', old.rowid, old.name, old.objective, old.next_action);
END;
CREATE TRIGGER IF NOT EXISTS projects_au AFTER UPDATE ON projects BEGIN
  INSERT INTO projects_fts(projects_fts, rowid, name, objective, next_action) VALUES('delete', old.rowid, old.name, old.objective, old.next_action);
  INSERT INTO projects_fts(rowid, name, objective, next_action) VALUES (new.rowid, new.name, new.objective, new.next_action);
END;
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a table was first created (existing DBs)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(reminders)").fetchall()}
    if columns and "recurrence" not in columns:
        conn.execute("ALTER TABLE reminders ADD COLUMN recurrence TEXT NOT NULL DEFAULT ''")
    project_columns = {row[1] for row in conn.execute("PRAGMA table_info(projects)").fetchall()}
    if project_columns and "deadline_at" not in project_columns:
        conn.execute("ALTER TABLE projects ADD COLUMN deadline_at TEXT")
    memory_columns = {row[1] for row in conn.execute("PRAGMA table_info(memories)").fetchall()}
    if memory_columns and "use_count" not in memory_columns:
        conn.execute("ALTER TABLE memories ADD COLUMN use_count INTEGER NOT NULL DEFAULT 0")
    if memory_columns and "last_used_at" not in memory_columns:
        conn.execute("ALTER TABLE memories ADD COLUMN last_used_at TEXT")
    expense_columns = {row[1] for row in conn.execute("PRAGMA table_info(expenses)").fetchall()}
    if expense_columns and "updated_at" not in expense_columns:
        conn.execute("ALTER TABLE expenses ADD COLUMN updated_at TEXT")
    for table in ("habits", "important_dates", "mentions", "reading_items"):
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if cols and "updated_at" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN updated_at TEXT")
    for table, missing in (("habit_logs", ("created_at", "updated_at")),
                           ("mentions", ("created_at",)),
                           ("skills", ("created_at",)),
                           ("study_sessions", ("created_at", "updated_at")),
                           ("health_logs", ("created_at", "updated_at")),
                           ("autonomy_policies", ("created_at",))):
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for column in missing:
            if cols and column not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    # Operations Command register fields (docs/OPERATIONS.md): existing rows
    # gain the columns; original deadlines are backfilled from current ones so
    # later changes can record history against a known starting point.
    ops_task_columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if ops_task_columns:
        for column, ddl in (
            ("percent_complete", "INTEGER NOT NULL DEFAULT 0"),
            ("started_at", "TEXT"),
            ("register_status", "TEXT NOT NULL DEFAULT ''"),
            ("dependencies", "TEXT NOT NULL DEFAULT '[]'"),
            ("work_completed", "TEXT NOT NULL DEFAULT ''"),
            ("outstanding_work", "TEXT NOT NULL DEFAULT ''"),
            ("challenges", "TEXT NOT NULL DEFAULT ''"),
            ("next_action", "TEXT NOT NULL DEFAULT ''"),
            ("original_due_at", "TEXT"),
            ("deadline_history", "TEXT NOT NULL DEFAULT '[]'"),
        ):
            if column not in ops_task_columns:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {column} {ddl}")
        conn.execute("UPDATE tasks SET original_due_at = due_at "
                     "WHERE original_due_at IS NULL AND due_at IS NOT NULL")
    ops_project_columns = {row[1] for row in conn.execute("PRAGMA table_info(projects)").fetchall()}
    if ops_project_columns:
        for column, ddl in (
            ("percent_complete", "INTEGER"),
            ("plan", "TEXT NOT NULL DEFAULT ''"),
            ("started_at", "TEXT"),
            ("original_deadline_at", "TEXT"),
            ("deadline_history", "TEXT NOT NULL DEFAULT '[]'"),
            ("challenges", "TEXT NOT NULL DEFAULT ''"),
            ("dependencies", "TEXT NOT NULL DEFAULT '[]'"),
        ):
            if column not in ops_project_columns:
                conn.execute(f"ALTER TABLE projects ADD COLUMN {column} {ddl}")
        conn.execute("UPDATE projects SET original_deadline_at = deadline_at "
                     "WHERE original_deadline_at IS NULL AND deadline_at IS NOT NULL")
    # Backfill any pre-migration autonomy rows so ordering by created_at is sane.
    conn.execute("UPDATE autonomy_policies SET created_at = updated_at "
                 "WHERE created_at IS NULL")


def init_db(seed_if_empty: bool = True) -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        if seed_if_empty:
            count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            if count == 0:
                seed(conn)


def seed(conn: sqlite3.Connection) -> None:
    """Seed confirmed profile facts and the portfolio from Sir's charter."""
    now = utc_iso()
    profile = [
        ("profile", "Sir is Olabode Johnson Ilesanmi, based in Nigeria (Africa/Lagos, UTC+1)."),
        ("profile", "Sir is an author, technology professional, AI product builder, entrepreneur, football media creator and Christian."),
        ("profile", "Sir has a Computer Science degree from Madonna University, Okija (Second Class Upper) and is building ITECH GROUPS NIGERIA, his new business (pre-revenue at charter time; its income/expenses are measured in the business transaction ledger)."),
        ("preference", "Sir strongly dislikes artificial AI-sounding writing: use plain language, be direct, avoid em dashes, exaggerated claims, and unnecessary headings or bold."),
        ("preference", "Be brief by default (1-3 sentences unless the task needs detail). Never invent facts, quotes, statistics or tool results."),
        ("preference", "For Bible study, prefer the King James Version (KJV), name the translation, explain context and distinguish interpretation from scripture."),
        ("preference", "Prime Time World is Sir's football media brand (@prime_time_world); verify current-season facts before publication. OLAR Couture is his fashion brand; do not add unwanted logos or handles to its visuals."),
        ("preference", "Times are shown in Africa/Lagos (WAT); project status older than 14 days must be flagged 'check before relying'."),
    ]
    for category, content in profile:
        conn.execute(
            "INSERT INTO memories(id, category, content, source, status, updated_at) VALUES (?,?,?,?,?,?)",
            (new_id(), category, content, "told by Sir", "confirmed", now),
        )

    projects = [
        ("PAIOS", "Personal AI Operating System coordinating Sir's work and projects."),
        ("AfriScope AI", "AI decision-support platform for African development systems."),
        ("Decision Layer", "Decision-support product for executive and institutional choices."),
        ("Enterprise Business Performance Intelligence", "Business intelligence dashboard for revenue, profitability and operations."),
        ("Fleet Operations Intelligence", "Fleet and inventory analytics platform."),
        ("Tax Technology and Civic Transparency", "Technology for tax administration and public financial accountability."),
        ("Prime Time World", "Football media brand, content strategy and audience growth."),
        ("OLAR Couture", "Fashion and bridal creative direction and marketing."),
        ("Publishing Portfolio", "Books, manuscripts, covers and KDP publishing continuity."),
    ]
    for name, objective in projects:
        conn.execute(
            "INSERT INTO projects(id, name, objective, status, next_action, updated_at) VALUES (?,?,?,?,?,?)",
            (
                new_id(),
                name,
                objective,
                "unverified",
                "Confirm current status and next deliverable with Sir",
                now,
            ),
        )


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


# ---- Messages ----

def add_message(session_id: str, role: str, content: str) -> dict[str, Any]:
    _refuse_sensitive(content)
    row = {"id": new_id(), "session_id": session_id, "role": role, "content": content, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages(id, session_id, role, content, created_at) VALUES (:id,:session_id,:role,:content,:created_at)",
            row,
        )
    return row


def get_messages(session_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE session_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    return list(reversed(rows_to_dicts(rows)))


def clear_session(session_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))


# ---- Memories ----

def list_memories(category: str = "", query: str = "") -> list[dict[str, Any]]:
    now = utc_iso()
    with connect() as conn:
        if query:
            rows = conn.execute(
                """SELECT m.* FROM memories m JOIN memories_fts f ON f.rowid = m.rowid
                   WHERE memories_fts MATCH ? AND (m.expires_at IS NULL OR m.expires_at > ?)
                   ORDER BY m.updated_at DESC""",
                (fts_query(query), now),
            ).fetchall()
        elif category:
            rows = conn.execute(
                "SELECT * FROM memories WHERE category=? AND (expires_at IS NULL OR expires_at > ?) ORDER BY updated_at DESC",
                (category, now),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM memories WHERE expires_at IS NULL OR expires_at > ? ORDER BY updated_at DESC",
                (now,),
            ).fetchall()
    return rows_to_dicts(rows)


def search_memories(query: str, limit: int = 6) -> list[dict[str, Any]]:
    q = fts_query(query)
    now = utc_iso()
    with connect() as conn:
        rows = conn.execute(
            """SELECT m.*, bm25(memories_fts) AS rank FROM memories m
               JOIN memories_fts ON memories_fts.rowid = m.rowid
               WHERE memories_fts MATCH ? AND (m.expires_at IS NULL OR m.expires_at > ?)
               ORDER BY rank LIMIT ?""",
            (q, now, limit),
        ).fetchall()
        if not rows:
            tokens = [t for t in query.lower().split() if len(t) > 2]
            all_rows = conn.execute(
                "SELECT * FROM memories WHERE expires_at IS NULL OR expires_at > ? ORDER BY updated_at DESC",
                (now,),
            ).fetchall()
            hits = [dict(r) for r in all_rows if any(t in r["content"].lower() for t in tokens)]
            record_memory_use([h["id"] for h in hits[:limit]])
            return hits[:limit]
    results = rows_to_dicts(rows)
    record_memory_use([r["id"] for r in results])
    return results


def get_memory(memory_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
    return dict(row) if row else None


def add_memory(category: str, content: str, source: str, status: str = "confirmed", expires_at: str | None = None) -> dict[str, Any]:
    _refuse_sensitive(content)
    now = utc_iso()
    with connect() as conn:
        # Re-saving the same fact refreshes it instead of creating duplicates.
        existing = conn.execute(
            "SELECT id FROM memories WHERE category=? AND content=? ORDER BY updated_at DESC LIMIT 1",
            (category, content),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE memories SET source=?, status=?, expires_at=?, updated_at=? WHERE id=?",
                (source, status, expires_at, now, existing["id"]),
            )
            row = conn.execute("SELECT * FROM memories WHERE id=?", (existing["id"],)).fetchone()
            return dict(row)
        row = {
            "id": new_id(),
            "category": category,
            "content": content,
            "source": source,
            "status": status,
            "expires_at": expires_at,
            "updated_at": now,
            "use_count": 0,
            "last_used_at": None,
        }
        conn.execute(
            """INSERT INTO memories(id, category, content, source, status, expires_at, updated_at)
               VALUES (:id,:category,:content,:source,:status,:expires_at,:updated_at)""",
            row,
        )
    return row


def update_memory(memory_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    _refuse_sensitive(fields)
    allowed = {"category", "content", "source", "status", "expires_at"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return get_memory(memory_id)
    fields["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        cur = conn.execute(f"UPDATE memories SET {sets} WHERE id=:id", {**fields, "id": memory_id})
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
    return dict(row) if row else None


def delete_memory(memory_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM memories WHERE id=?", (memory_id,))
    return bool(cur.rowcount)


# ---- Projects & decisions ----

def list_projects(query: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if query:
            rows = conn.execute(
                """SELECT p.* FROM projects p JOIN projects_fts f ON f.rowid = p.rowid
                   WHERE projects_fts MATCH ? ORDER BY p.updated_at DESC""",
                (fts_query(query),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
    return rows_to_dicts(rows)


def get_project(project: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE lower(name)=lower(?) OR id=?", (project, project)
        ).fetchone()
    return dict(row) if row else None


def add_project(name: str, objective: str = "", status: str = "unverified", next_action: str = "", deadline_at: str | None = None) -> dict[str, Any]:
    _refuse_sensitive({"name": name, "objective": objective, "status": status, "next_action": next_action})
    row = {"id": new_id(), "name": name, "objective": objective, "status": status, "next_action": next_action, "deadline_at": deadline_at or None, "updated_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO projects(id,name,objective,status,next_action,deadline_at,updated_at) VALUES (:id,:name,:objective,:status,:next_action,:deadline_at,:updated_at)",
            row,
        )
    return row


def update_project(project: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    _refuse_sensitive(fields)
    allowed = {"name", "objective", "status", "next_action", "deadline_at"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return get_project(project)
    fields["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE lower(name)=lower(?) OR id=?", (project, project)).fetchone()
        if not row:
            return None
        conn.execute(f"UPDATE projects SET {sets} WHERE id=:id", {**fields, "id": row["id"]})
        updated = conn.execute("SELECT * FROM projects WHERE id=?", (row["id"],)).fetchone()
    return dict(updated) if updated else None


def add_decision(project_id: str, decision: str, reason: str = "") -> dict[str, Any]:
    _refuse_sensitive({"decision": decision, "reason": reason})
    row = {"id": new_id(), "project_id": project_id, "decision": decision, "reason": reason, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO decisions(id,project_id,decision,reason,created_at) VALUES (:id,:project_id,:decision,:reason,:created_at)",
            row,
        )
    return row


def list_decisions(project_id: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if project_id:
            rows = conn.execute("SELECT * FROM decisions WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM decisions ORDER BY created_at DESC").fetchall()
    return rows_to_dicts(rows)


# ---- Reminders ----

REMINDER_RECURRENCES = ("", "daily", "weekly")


def add_reminder(text: str, due_at: str, recurrence: str = "") -> dict[str, Any]:
    _refuse_sensitive(text)
    if recurrence not in REMINDER_RECURRENCES:
        raise ValueError("Reminder recurrence must be '', 'daily' or 'weekly'.")
    row = {
        "id": new_id(),
        "text": text,
        "due_at": due_at,
        "state": "pending",
        "recurrence": recurrence,
        "created_at": utc_iso(),
    }
    with connect() as conn:
        conn.execute(
            """INSERT INTO reminders(id,text,due_at,state,recurrence,created_at)
               VALUES (:id,:text,:due_at,:state,:recurrence,:created_at)""",
            row,
        )
    return row


def list_reminders(state: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if state:
            rows = conn.execute("SELECT * FROM reminders WHERE state=? ORDER BY due_at ASC", (state,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM reminders ORDER BY due_at ASC").fetchall()
    return rows_to_dicts(rows)


def update_reminder(reminder_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"text", "due_at", "state", "recurrence"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return None
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        cur = conn.execute(f"UPDATE reminders SET {sets} WHERE id=:id", {**fields, "id": reminder_id})
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
    return dict(row) if row else None


def delete_reminder(reminder_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
    return bool(cur.rowcount)


def due_reminders() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM reminders WHERE state='pending' AND due_at <= ?", (utc_iso(),)).fetchall()
    return rows_to_dicts(rows)


def fire_due_reminder(reminder_id: str) -> dict[str, Any] | None:
    """Atomically fire one due reminder and return its notification.

    The state change, notification, and action-log row commit together. A second
    worker therefore cannot fire the same reminder, and a failed insert rolls
    back the state change so a later polling pass can retry it.
    """
    now = utc_iso()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE reminders SET state='fired' WHERE id=? AND state='pending' AND due_at<=?",
            (reminder_id, now),
        )
        if not cur.rowcount:
            return None
        reminder = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
        if reminder is None:
            return None
        message = f"Reminder: {reminder['text']} (due {format_lagos(reminder['due_at'])})"
        _refuse_sensitive(message)
        notification = {
            "id": new_id(),
            "kind": "reminder",
            "message": message,
            "created_at": now,
        }
        conn.execute(
            "INSERT INTO notifications(id,kind,message,created_at) VALUES (:id,:kind,:message,:created_at)",
            notification,
        )
        log = {
            "id": new_id(),
            "tool": "reminder_fired",
            "input": redact_sensitive(json.dumps({"id": reminder["id"], "text": reminder["text"]}, ensure_ascii=False)),
            "result": redact_sensitive(json.dumps({"fired_at": now, "notification_id": notification["id"]}, ensure_ascii=False)),
            "approved": 1,
            "created_at": now,
        }
        conn.execute(
            "INSERT INTO tool_log(id,tool,input,result,approved,created_at) VALUES (:id,:tool,:input,:result,:approved,:created_at)",
            log,
        )
        # Recurring reminders reschedule themselves in the same transaction:
        # fired once, next occurrence pending. One-shot reminders stop here.
        recurrence = reminder["recurrence"] if "recurrence" in reminder.keys() else ""
        if recurrence in {"daily", "weekly"}:
            from datetime import timedelta

            step = timedelta(days=1) if recurrence == "daily" else timedelta(weeks=1)
            next_due = utc_iso(parse_utc(reminder["due_at"]) + step)
            conn.execute(
                """INSERT INTO reminders(id,text,due_at,state,recurrence,created_at)
                   VALUES (?,?,?,?,?,?)""",
                (new_id(), reminder["text"], next_due, "pending", recurrence, now),
            )
        return notification


# ---- Approvals, logs, notifications ----

def add_approval(tool: str, tool_input: dict[str, Any], preview: dict[str, Any]) -> dict[str, Any]:
    _refuse_sensitive(tool_input)
    _refuse_sensitive(preview)
    row = {
        "id": new_id(),
        "tool": tool,
        "input": json.dumps(tool_input, ensure_ascii=False),
        "preview": json.dumps(preview, ensure_ascii=False),
        "status": "pending",
        "created_at": utc_iso(),
        "resolved_at": None,
    }
    with connect() as conn:
        conn.execute(
            "INSERT INTO approvals(id,tool,input,preview,status,created_at,resolved_at) VALUES (:id,:tool,:input,:preview,:status,:created_at,:resolved_at)",
            row,
        )
    return row


def get_approval(approval_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def pending_approvals() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM approvals WHERE status='pending' ORDER BY created_at DESC").fetchall()
    return rows_to_dicts(rows)


def resolve_approval(approval_id: str, approve: bool) -> dict[str, Any] | None:
    status = "approved" if approve else "cancelled"
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status=?, resolved_at=? WHERE id=? AND status='pending'",
            (status, utc_iso(), approval_id),
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def claim_approval(approval_id: str) -> dict[str, Any] | None:
    """Atomically claim an explicitly approved row for one execution."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status='executing' WHERE id=? AND status='approved'",
            (approval_id,),
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def finish_approval(approval_id: str, ok: bool) -> dict[str, Any] | None:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status=?, resolved_at=? WHERE id=? AND status='executing'",
            ("completed" if ok else "failed", utc_iso(), approval_id),
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    return dict(row) if row else None


def add_log(tool: str, tool_input: Any, result: Any, approved: bool = False) -> dict[str, Any]:
    if tool == "search_web" and isinstance(tool_input, dict) and "query" in tool_input:
        query = str(tool_input["query"])
        markers = ("manuscript", "client name", "confidential", "private note", "bank statement")
        if len(query) > 300 or "\n" in query or any(marker in query.lower() for marker in markers):
            tool_input = {**tool_input, "query": "[REDACTED PRIVATE SEARCH QUERY]"}
    row = {
        "id": new_id(),
        "tool": tool,
        "input": redact_sensitive(json.dumps(tool_input, ensure_ascii=False, default=str))[:8000],
        "result": redact_sensitive(json.dumps(result, ensure_ascii=False, default=str))[:16000],
        "approved": int(bool(approved)),
        "created_at": utc_iso(),
    }
    with connect() as conn:
        conn.execute(
            "INSERT INTO tool_log(id,tool,input,result,approved,created_at) VALUES (:id,:tool,:input,:result,:approved,:created_at)",
            row,
        )
    return row


def list_log(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM tool_log ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
    return rows_to_dicts(rows)


def add_notification(kind: str, message: str) -> dict[str, Any]:
    _refuse_sensitive(message)
    row = {"id": new_id(), "kind": kind, "message": message, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute("INSERT INTO notifications(id,kind,message,created_at) VALUES (:id,:kind,:message,:created_at)", row)
    return row


def list_notifications(since: str = "", limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        if since:
            rows = conn.execute(
                "SELECT * FROM notifications WHERE created_at > ? ORDER BY created_at ASC LIMIT ?", (since, limit)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return rows_to_dicts(rows)


DATA_TABLES = [
    "messages", "memories", "decisions", "reminders", "tool_log", "approvals",
    "notifications", "priorities", "email_drafts", "document_chunks", "tasks",
    "mission_steps", "missions", "workflow_runs", "workflows", "contacts",
    "asset_events", "assets", "research_reports", "file_snapshots",
    "knowledge_links", "projects", "news_items", "security_events",
    "feedback", "learning_reviews", "life_goals", "habits", "habit_logs",
    "commitments", "important_dates", "expenses", "budgets", "invoices",
    "debts", "opportunities", "brands", "mentions", "negotiations",
    "legal_matters", "skills", "study_sessions", "reading_items",
    "health_logs", "travel_trips", "leads", "suppliers", "inventory_items",
    "content_items", "decision_records", "investigations", "evidence_items",
    "intel_sources", "intel_products", "intel_watch_topics", "advantage_positions",
    "safety_state", "safety_interlocks", "robots", "robot_missions",
    "agent_conflicts", "improvement_proposals",
    "agent_definitions", "agent_evaluations", "tech_evaluations",
    "pricing_analyses", "job_applications", "household_items", "meal_plans",
    "itineraries", "meetings", "meeting_actions", "wealth_opportunities",
    "wealth_positions", "wealth_target", "commercialisation_assessments",
    "business_transactions",
    "autonomy_policies", "deliberation_records", "plan_records",
    "sentinel_events", "wealth_profile", "engine_opportunities",
    "engine_attempts", "engine_books", "engine_campaigns", "harvested_ideas",
    "ops_activity_log", "ops_reports", "ops_state",
]


def export_all() -> dict[str, Any]:
    with connect() as conn:
        return {t: rows_to_dicts(conn.execute(f"SELECT * FROM {t}").fetchall()) for t in DATA_TABLES}


def wipe_all() -> None:
    with connect() as conn:
        for table in DATA_TABLES:
            conn.execute(f"DELETE FROM {table}")


def notification_exists(kind: str, created_prefix: str) -> bool:
    """True when a notification of this kind was already created on that date (UTC prefix)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM notifications WHERE kind=? AND created_at LIKE ? LIMIT 1",
            (kind, created_prefix + "%"),
        ).fetchone()
    return row is not None


# ---- Priorities (Sir's top three) ----

def list_priorities() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT pr.*, p.name AS project_name FROM priorities pr
               LEFT JOIN projects p ON p.id = pr.project_id
               ORDER BY pr.position ASC"""
        ).fetchall()
    return rows_to_dicts(rows)


def set_priority(position: int, title: str, project_id: str = "") -> dict[str, Any]:
    _refuse_sensitive(title)
    if position not in (1, 2, 3):
        raise ValueError("Priority position must be 1, 2 or 3.")
    title = title.strip()
    if not title:
        raise ValueError("Priority title must not be empty.")
    linked = project_id.strip() or None
    now = utc_iso()
    with connect() as conn:
        if linked is not None:
            exists = conn.execute("SELECT id FROM projects WHERE id=?", (linked,)).fetchone()
            if not exists:
                raise ValueError("Priority project not found.")
        existing = conn.execute("SELECT id FROM priorities WHERE position=?", (position,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE priorities SET title=?, project_id=?, updated_at=? WHERE id=?",
                (title, linked, now, existing["id"]),
            )
            row_id = existing["id"]
        else:
            row_id = new_id()
            conn.execute(
                "INSERT INTO priorities(id,position,title,project_id,updated_at) VALUES (?,?,?,?,?)",
                (row_id, position, title, linked, now),
            )
        row = conn.execute(
            """SELECT pr.*, p.name AS project_name FROM priorities pr
               LEFT JOIN projects p ON p.id = pr.project_id WHERE pr.id=?""",
            (row_id,),
        ).fetchone()
    return dict(row)


def delete_priority(priority_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM priorities WHERE id=?", (priority_id,))
    return bool(cur.rowcount)


# ---- Email drafts (read/draft in V2; sending always needs approval) ----

def add_draft(to_addr: str, subject: str, body: str) -> dict[str, Any]:
    _refuse_sensitive({"to": to_addr, "subject": subject, "body": body})
    now = utc_iso()
    row = {
        "id": new_id(),
        "to_addr": to_addr.strip(),
        "subject": subject.strip(),
        "body": body,
        "status": "draft",
        "created_at": now,
        "updated_at": now,
    }
    with connect() as conn:
        conn.execute(
            """INSERT INTO email_drafts(id,to_addr,subject,body,status,created_at,updated_at)
               VALUES (:id,:to_addr,:subject,:body,:status,:created_at,:updated_at)""",
            row,
        )
    return row


def get_draft(draft_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM email_drafts WHERE id=?", (draft_id,)).fetchone()
    return dict(row) if row else None


def list_drafts(status: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM email_drafts WHERE status=? ORDER BY updated_at DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM email_drafts ORDER BY updated_at DESC").fetchall()
    return rows_to_dicts(rows)


def update_draft(draft_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    _refuse_sensitive(fields)
    allowed = {"to_addr", "subject", "body", "status"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return get_draft(draft_id)
    fields["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in fields)
    with connect() as conn:
        cur = conn.execute(f"UPDATE email_drafts SET {sets} WHERE id=:id", {**fields, "id": draft_id})
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM email_drafts WHERE id=?", (draft_id,)).fetchone()
    return dict(row) if row else None


def delete_draft(draft_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM email_drafts WHERE id=?", (draft_id,))
    return bool(cur.rowcount)


def set_draft_status(draft_id: str, status: str) -> dict[str, Any] | None:
    return update_draft(draft_id, {"status": status})


# ---- Backup & restore (M3: back up, restore once, prove it) ----

BACKUP_PREFIX = "jarvis-backup-"


def _backups_dir() -> Any:
    folder = CONFIG.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def backup_db() -> dict[str, Any]:
    """Take a consistent online backup of the SQLite database."""
    import datetime as _dt

    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"{BACKUP_PREFIX}{stamp}.db"
    dest = _backups_dir() / name
    suffix = 1
    while dest.exists():
        suffix += 1
        name = f"{BACKUP_PREFIX}{stamp}-{suffix}.db"
        dest = _backups_dir() / name
    src = sqlite3.connect(str(CONFIG.db_path), timeout=15)
    try:
        dst = sqlite3.connect(str(dest), timeout=15)
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return {"name": name, "size": dest.stat().st_size, "created_at": utc_iso()}


def list_backups() -> list[dict[str, Any]]:
    folder = _backups_dir()
    out = []
    for path in sorted(folder.glob(f"{BACKUP_PREFIX}*.db"), key=lambda p: p.name, reverse=True):
        try:
            stat = path.stat()
            created = _dt_from_name(path.name) or utc_iso(_dt_from_mtime(stat.st_mtime))
        except OSError:
            continue
        out.append({"name": path.name, "size": stat.st_size, "created_at": created})
    return out


def _dt_from_name(name: str) -> str | None:
    import datetime as _dt

    raw = name[len(BACKUP_PREFIX):-3] if name.startswith(BACKUP_PREFIX) and name.endswith(".db") else ""
    raw = raw.split("-")[0]
    try:
        parsed = _dt.datetime.strptime(raw, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    return utc_iso(parsed)


def _dt_from_mtime(mtime: float) -> Any:
    import datetime as _dt

    return _dt.datetime.fromtimestamp(mtime, tz=_dt.timezone.utc)


def restore_backup(name: str) -> dict[str, Any]:
    """Restore a backup created by backup_db(). The name must be a plain backup filename."""
    if not isinstance(name, str) or "/" in name or "\\" in name or ".." in name:
        raise ValueError("Invalid backup name.")
    if not (name.startswith(BACKUP_PREFIX) and name.endswith(".db")):
        raise ValueError("That file is not a JARVIS backup.")
    src = _backups_dir() / name
    if not src.is_file():
        raise ValueError("Backup not found.")
    check = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=15)
    try:
        integrity = check.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise ValueError("Backup failed its integrity check; nothing was restored.")
        tables = {
            row[0]
            for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        required = {"memories", "projects", "reminders"}
        if not required.issubset(tables):
            raise ValueError("Backup is missing JARVIS tables; nothing was restored.")
    finally:
        check.close()
    CONFIG.db_path.parent.mkdir(parents=True, exist_ok=True)
    import shutil

    tmp = CONFIG.db_path.with_suffix(".db.restore-tmp")
    shutil.copy2(src, tmp)
    # WAL sidecars belong to the old database file; remove them with the swap.
    for sidecar in (CONFIG.db_path.with_name(CONFIG.db_path.name + "-wal"),
                    CONFIG.db_path.with_name(CONFIG.db_path.name + "-shm")):
        try:
            sidecar.unlink(missing_ok=True)
        except OSError:
            pass
    tmp.replace(CONFIG.db_path)
    return {"restored": name, "size": CONFIG.db_path.stat().st_size}


# ---- Document index (approved-folder RAG over FTS5) ----

def replace_document_chunks(path: str, rel_path: str, chunks: list[str], pages: int | None = None) -> int:
    """Replace all chunks for one file path. Returns the chunk count stored."""
    for chunk in chunks:
        _refuse_sensitive(chunk[:5000])
    now = utc_iso()
    with connect() as conn:
        conn.execute("DELETE FROM document_chunks WHERE path=?", (path,))
        for index, chunk in enumerate(chunks):
            conn.execute(
                """INSERT INTO document_chunks(id,path,rel_path,chunk_index,text,pages,updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (new_id(), path, rel_path, index, chunk, pages, now),
            )
    return len(chunks)


def delete_document_chunks(path: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM document_chunks WHERE path=?", (path,))
    return bool(cur.rowcount)


def clear_document_index() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM document_chunks")


def search_documents(query: str, limit: int = 6) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT d.*, bm25(documents_fts) AS rank FROM document_chunks d
               JOIN documents_fts ON documents_fts.rowid = d.rowid
               WHERE documents_fts MATCH ? ORDER BY rank LIMIT ?""",
            (fts_query(query), limit),
        ).fetchall()
    return rows_to_dicts(rows)


def document_index_stats() -> dict[str, Any]:
    with connect() as conn:
        chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]
        file_count = conn.execute("SELECT COUNT(DISTINCT path) FROM document_chunks").fetchone()[0]
    return {"chunks": chunk_count, "files": file_count}


# ---- Memory maintenance ----

def count_expired_memories() -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (utc_iso(),),
        ).fetchone()
    return int(row[0]) if row else 0


def prune_expired_memories() -> int:
    """Delete expired temporary memories. Returns how many were removed."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (utc_iso(),),
        )
    return int(cur.rowcount or 0)


def duplicate_memory_groups() -> list[dict[str, Any]]:
    """Near-duplicate memories (same category, same normalised text) for Sir to review."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT category, lower(trim(content)) AS norm, COUNT(*) AS n
               FROM memories GROUP BY category, norm HAVING n > 1 ORDER BY n DESC"""
        ).fetchall()
    return rows_to_dicts(rows)


# ---- Mission Control: tasks, missions, workflows, contacts, assets ----

TASK_STATUSES = ("open", "in_progress", "done", "cancelled")
TASK_PRIORITIES = ("low", "normal", "high", "urgent")
MISSION_STATUSES = ("planned", "active", "paused", "completed", "cancelled")
MISSION_STEP_STATUSES = ("pending", "in_progress", "done", "blocked", "skipped")
ASSET_KINDS = ("computer", "robot", "vehicle", "equipment", "appliance", "sensor", "tool", "other")
ASSET_STATUSES = ("online", "offline", "maintenance", "unknown")


def _validate_iso(value: str | None, field: str) -> str | None:
    if value is None or value == "":
        return None
    try:
        return utc_iso(parse_utc(str(value)))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO UTC datetime.") from exc


def _canonical_project_id(project_ref: str = "") -> str | None:
    ref = (project_ref or "").strip()
    if not ref:
        return None
    project = get_project(ref)
    if not project:
        raise ValueError(f"Project '{ref}' was not found.")
    return project["id"]


def add_task(title: str, details: str = "", project_id: str = "", due_at: str | None = None, priority: str = "normal") -> dict[str, Any]:
    title = (title or "").strip()
    if not title:
        raise ValueError("Task title must not be empty.")
    if priority not in TASK_PRIORITIES:
        raise ValueError(f"Task priority must be one of {', '.join(TASK_PRIORITIES)}.")
    _refuse_sensitive({"title": title, "details": details})
    now = utc_iso()
    row = {
        "id": new_id(), "title": title, "details": details or "",
        "project_id": _canonical_project_id(project_id), "due_at": _validate_iso(due_at, "due_at"),
        "status": "open", "priority": priority, "created_at": now, "updated_at": now, "completed_at": None,
    }
    with connect() as conn:
        conn.execute(
            """INSERT INTO tasks(id,title,details,project_id,due_at,status,priority,created_at,updated_at,completed_at)
               VALUES (:id,:title,:details,:project_id,:due_at,:status,:priority,:created_at,:updated_at,:completed_at)""",
            row,
        )
    return get_task(row["id"]) or row


def list_tasks(status: str = "", project_id: str = "", query: str = "", limit: int = 200) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if status:
        if status not in TASK_STATUSES:
            raise ValueError(f"Task status must be one of {', '.join(TASK_STATUSES)}.")
        clauses.append("t.status=:status"); params["status"] = status
    if project_id:
        canonical = _canonical_project_id(project_id)
        clauses.append("t.project_id=:project_id"); params["project_id"] = canonical
    if query:
        clauses.append("(t.title LIKE :q OR t.details LIKE :q OR p.name LIKE :q)"); params["q"] = f"%{query.strip()}%"
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connect() as conn:
        rows = conn.execute(
            f"""SELECT t.*, p.name AS project_name FROM tasks t
                LEFT JOIN projects p ON p.id=t.project_id{where}
                ORDER BY CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
                         t.due_at IS NULL, t.due_at ASC, t.updated_at DESC LIMIT :limit""",
            {**params, "limit": max(1, min(limit, 500))},
        ).fetchall()
    return rows_to_dicts(rows)


def get_task(task_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT t.*, p.name AS project_name FROM tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE t.id=?",
            (task_id,),
        ).fetchone()
    return dict(row) if row else None


def update_task(task_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"title", "details", "project_id", "due_at", "status", "priority"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown task field(s): {', '.join(sorted(unknown))}.")
    values: dict[str, Any] = {}
    if "title" in fields:
        title = str(fields["title"]).strip()
        if not title:
            raise ValueError("Task title must not be empty.")
        values["title"] = title
    if "details" in fields:
        values["details"] = str(fields["details"])
    if "project_id" in fields:
        values["project_id"] = _canonical_project_id(str(fields["project_id"] or ""))
    if "due_at" in fields:
        values["due_at"] = _validate_iso(fields.get("due_at"), "due_at")
    if "status" in fields:
        if fields["status"] not in TASK_STATUSES:
            raise ValueError(f"Task status must be one of {', '.join(TASK_STATUSES)}.")
        values["status"] = fields["status"]
        values["completed_at"] = utc_iso() if fields["status"] == "done" else None
    if "priority" in fields:
        if fields["priority"] not in TASK_PRIORITIES:
            raise ValueError(f"Task priority must be one of {', '.join(TASK_PRIORITIES)}.")
        values["priority"] = fields["priority"]
    _refuse_sensitive({k: v for k, v in values.items() if isinstance(v, str)})
    if not values:
        return get_task(task_id)
    values["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with connect() as conn:
        cur = conn.execute(f"UPDATE tasks SET {sets} WHERE id=:id", {**values, "id": task_id})
        if not cur.rowcount:
            return None
    return get_task(task_id)


def delete_task(task_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    return bool(cur.rowcount)


def task_stats() -> dict[str, Any]:
    now = utc_iso()
    soon = utc_iso(parse_utc(now).timestamp() and __import__('datetime').datetime.now(__import__('datetime').timezone.utc) + __import__('datetime').timedelta(days=7))
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        open_count = conn.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('open','in_progress')").fetchone()[0]
        overdue = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status IN ('open','in_progress') AND due_at IS NOT NULL AND due_at<?", (now,)
        ).fetchone()[0]
        due_soon = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status IN ('open','in_progress') AND due_at>=? AND due_at<=?", (now, soon)
        ).fetchone()[0]
        done = conn.execute("SELECT COUNT(*) FROM tasks WHERE status='done'").fetchone()[0]
    return {"total": total, "open": open_count, "overdue": overdue, "due_next_7_days": due_soon, "done": done}


def add_mission(title: str, objective: str = "", specialist: str = "general", project_id: str = "") -> dict[str, Any]:
    title = (title or "").strip()
    if not title:
        raise ValueError("Mission title must not be empty.")
    specialist = (specialist or "general").strip().lower() or "general"
    _refuse_sensitive({"title": title, "objective": objective, "specialist": specialist})
    now = utc_iso()
    row = {
        "id": new_id(), "title": title, "objective": objective or "", "status": "planned",
        "specialist": specialist, "project_id": _canonical_project_id(project_id),
        "created_at": now, "updated_at": now,
    }
    with connect() as conn:
        conn.execute(
            """INSERT INTO missions(id,title,objective,status,specialist,project_id,created_at,updated_at)
               VALUES (:id,:title,:objective,:status,:specialist,:project_id,:created_at,:updated_at)""",
            row,
        )
    return get_mission(row["id"]) or row


def get_mission(mission_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT m.*, p.name AS project_name FROM missions m LEFT JOIN projects p ON p.id=m.project_id WHERE m.id=?",
            (mission_id,),
        ).fetchone()
        if not row:
            return None
        steps = conn.execute(
            "SELECT * FROM mission_steps WHERE mission_id=? ORDER BY order_index ASC, created_at ASC", (mission_id,)
        ).fetchall()
    mission = dict(row)
    mission["steps"] = rows_to_dicts(steps)
    total = len(steps)
    done = sum(1 for s in steps if s["status"] == "done")
    blocked = sum(1 for s in steps if s["status"] == "blocked")
    mission["progress"] = {"total_steps": total, "done_steps": done, "blocked_steps": blocked,
                           "percent": round((100 * done / total) if total else 0, 1)}
    return mission


def list_missions(status: str = "", query: str = "", limit: int = 100) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if status:
        if status not in MISSION_STATUSES:
            raise ValueError(f"Mission status must be one of {', '.join(MISSION_STATUSES)}.")
        clauses.append("m.status=:status"); params["status"] = status
    if query:
        clauses.append("(m.title LIKE :q OR m.objective LIKE :q OR p.name LIKE :q)"); params["q"] = f"%{query.strip()}%"
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connect() as conn:
        rows = conn.execute(
            f"""SELECT m.*, p.name AS project_name FROM missions m LEFT JOIN projects p ON p.id=m.project_id{where}
                ORDER BY m.updated_at DESC LIMIT :limit""",
            {**params, "limit": max(1, min(limit, 300))},
        ).fetchall()
    missions = rows_to_dicts(rows)
    if missions:
        ids = [m["id"] for m in missions]
        placeholders = ",".join("?" for _ in ids)
        with connect() as conn:
            step_rows = conn.execute(
                f"SELECT mission_id, COUNT(*) AS total, SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS done, SUM(CASE WHEN status='blocked' THEN 1 ELSE 0 END) AS blocked FROM mission_steps WHERE mission_id IN ({placeholders}) GROUP BY mission_id", ids
            ).fetchall()
        stats = {r["mission_id"]: dict(r) for r in step_rows}
        for mission in missions:
            s = stats.get(mission["id"], {"total": 0, "done": 0, "blocked": 0})
            total = int(s["total"] or 0); done = int(s["done"] or 0)
            mission["progress"] = {"total_steps": total, "done_steps": done, "blocked_steps": int(s["blocked"] or 0),
                                   "percent": round((100 * done / total) if total else 0, 1)}
    return missions


def update_mission(mission_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"title", "objective", "status", "specialist", "project_id"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown mission field(s): {', '.join(sorted(unknown))}.")
    values: dict[str, Any] = {}
    if "title" in fields:
        title = str(fields["title"]).strip()
        if not title:
            raise ValueError("Mission title must not be empty.")
        values["title"] = title
    if "objective" in fields:
        values["objective"] = str(fields["objective"])
    if "status" in fields:
        if fields["status"] not in MISSION_STATUSES:
            raise ValueError(f"Mission status must be one of {', '.join(MISSION_STATUSES)}.")
        values["status"] = fields["status"]
    if "specialist" in fields:
        values["specialist"] = str(fields["specialist"]).strip().lower() or "general"
    if "project_id" in fields:
        values["project_id"] = _canonical_project_id(str(fields["project_id"] or ""))
    _refuse_sensitive({k: v for k, v in values.items() if isinstance(v, str)})
    if not values:
        return get_mission(mission_id)
    values["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with connect() as conn:
        cur = conn.execute(f"UPDATE missions SET {sets} WHERE id=:id", {**values, "id": mission_id})
        if not cur.rowcount:
            return None
    return get_mission(mission_id)


def delete_mission(mission_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM missions WHERE id=?", (mission_id,))
    return bool(cur.rowcount)


def add_mission_step(mission_id: str, title: str, specialist: str = "general", detail: str = "", order_index: int | None = None) -> dict[str, Any]:
    title = (title or "").strip()
    if not title:
        raise ValueError("Mission step title must not be empty.")
    _refuse_sensitive({"title": title, "detail": detail, "specialist": specialist})
    now = utc_iso()
    with connect() as conn:
        mission = conn.execute("SELECT specialist FROM missions WHERE id=?", (mission_id,)).fetchone()
        if not mission:
            raise ValueError("Mission not found.")
        if order_index is None:
            row = conn.execute("SELECT COALESCE(MAX(order_index), -1)+1 FROM mission_steps WHERE mission_id=?", (mission_id,)).fetchone()
            order_index = int(row[0])
        step = {
            "id": new_id(), "mission_id": mission_id, "title": title,
            "specialist": (specialist or mission["specialist"] or "general").strip().lower(),
            "status": "pending", "detail": detail or "", "order_index": int(order_index),
            "created_at": now, "updated_at": now,
        }
        conn.execute(
            """INSERT INTO mission_steps(id,mission_id,title,specialist,status,detail,order_index,created_at,updated_at)
               VALUES (:id,:mission_id,:title,:specialist,:status,:detail,:order_index,:created_at,:updated_at)""",
            step,
        )
        conn.execute("UPDATE missions SET updated_at=? WHERE id=?", (now, mission_id))
    return get_mission(mission_id) or {}


def update_mission_step(step_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"title", "specialist", "status", "detail", "order_index"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown mission step field(s): {', '.join(sorted(unknown))}.")
    values: dict[str, Any] = {}
    if "title" in fields:
        title = str(fields["title"]).strip()
        if not title:
            raise ValueError("Mission step title must not be empty.")
        values["title"] = title
    if "specialist" in fields:
        values["specialist"] = str(fields["specialist"]).strip().lower() or "general"
    if "status" in fields:
        if fields["status"] not in MISSION_STEP_STATUSES:
            raise ValueError(f"Mission step status must be one of {', '.join(MISSION_STEP_STATUSES)}.")
        values["status"] = fields["status"]
    if "detail" in fields:
        values["detail"] = str(fields["detail"])
    if "order_index" in fields:
        values["order_index"] = int(fields["order_index"])
    _refuse_sensitive({k: v for k, v in values.items() if isinstance(v, str)})
    if not values:
        return None
    values["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with connect() as conn:
        cur = conn.execute(f"UPDATE mission_steps SET {sets} WHERE id=:id", {**values, "id": step_id})
        if not cur.rowcount:
            return None
        mission_id = conn.execute("SELECT mission_id FROM mission_steps WHERE id=?", (step_id,)).fetchone()[0]
        conn.execute("UPDATE missions SET updated_at=? WHERE id=?", (values["updated_at"], mission_id))
    return get_mission(mission_id)


def add_contact(name: str, email: str = "", phone: str = "", organization: str = "", notes: str = "") -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        raise ValueError("Contact name must not be empty.")
    _refuse_sensitive({"name": name, "email": email, "organization": organization, "notes": notes})
    now = utc_iso()
    row = {"id": new_id(), "name": name, "email": (email or "").strip(), "phone": (phone or "").strip(),
           "organization": organization or "", "notes": notes or "", "created_at": now, "updated_at": now}
    with connect() as conn:
        conn.execute(
            """INSERT INTO contacts(id,name,email,phone,organization,notes,created_at,updated_at)
               VALUES (:id,:name,:email,:phone,:organization,:notes,:created_at,:updated_at)""", row)
    return row


def list_contacts(query: str = "", limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        if query:
            q = f"%{query.strip()}%"
            rows = conn.execute(
                "SELECT * FROM contacts WHERE name LIKE ? OR email LIKE ? OR organization LIKE ? OR notes LIKE ? ORDER BY name LIMIT ?",
                (q, q, q, q, max(1, min(limit, 500))),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM contacts ORDER BY name LIMIT ?", (max(1, min(limit, 500)),)).fetchall()
    return rows_to_dicts(rows)


def get_contact(contact_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM contacts WHERE id=? OR lower(email)=lower(?)", (contact_id, contact_id)).fetchone()
    return dict(row) if row else None


def update_contact(contact_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"name", "email", "phone", "organization", "notes"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown contact field(s): {', '.join(sorted(unknown))}.")
    values = {k: str(v).strip() if k in {"name", "email", "phone"} else str(v) for k, v in fields.items()}
    if "name" in values and not values["name"]:
        raise ValueError("Contact name must not be empty.")
    _refuse_sensitive({k: v for k, v in values.items() if k != "phone"})
    contact = get_contact(contact_id)
    if not contact:
        return None
    values["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with connect() as conn:
        conn.execute(f"UPDATE contacts SET {sets} WHERE id=:id", {**values, "id": contact["id"]})
    return get_contact(contact["id"])


def delete_contact(contact_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM contacts WHERE id=?", (contact_id,))
    return bool(cur.rowcount)


def add_asset(name: str, kind: str = "other", location: str = "", status: str = "unknown", telemetry: dict[str, Any] | None = None, maintenance_due_at: str | None = None, notes: str = "") -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        raise ValueError("Asset name must not be empty.")
    if kind not in ASSET_KINDS:
        raise ValueError(f"Asset kind must be one of {', '.join(ASSET_KINDS)}.")
    if status not in ASSET_STATUSES:
        raise ValueError(f"Asset status must be one of {', '.join(ASSET_STATUSES)}.")
    _refuse_sensitive({"name": name, "location": location, "notes": notes})
    now = utc_iso()
    row = {"id": new_id(), "name": name, "kind": kind, "location": location or "", "status": status,
           "telemetry_json": json.dumps(telemetry or {}, ensure_ascii=False, default=str),
           "maintenance_due_at": _validate_iso(maintenance_due_at, "maintenance_due_at"), "notes": notes or "",
           "created_at": now, "updated_at": now}
    with connect() as conn:
        conn.execute(
            """INSERT INTO assets(id,name,kind,location,status,telemetry_json,maintenance_due_at,notes,created_at,updated_at)
               VALUES (:id,:name,:kind,:location,:status,:telemetry_json,:maintenance_due_at,:notes,:created_at,:updated_at)""", row)
        conn.execute(
            "INSERT INTO asset_events(id,asset_id,event_type,message,data_json,created_at) VALUES (?,?,?,?,?,?)",
            (new_id(), row["id"], "registered", "Asset registered in JARVIS equipment register.", "{}", now),
        )
    return get_asset(row["id"]) or row


def get_asset(asset_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM assets WHERE id=? OR lower(name)=lower(?)", (asset_id, asset_id)).fetchone()
    if not row:
        return None
    asset = dict(row)
    try:
        asset["telemetry"] = json.loads(asset.pop("telemetry_json") or "{}")
    except ValueError:
        asset["telemetry"] = {}
    return asset


def list_assets(kind: str = "", status: str = "", query: str = "", limit: int = 200) -> list[dict[str, Any]]:
    clauses: list[str] = []; params: dict[str, Any] = {}
    if kind:
        if kind not in ASSET_KINDS:
            raise ValueError(f"Asset kind must be one of {', '.join(ASSET_KINDS)}.")
        clauses.append("kind=:kind"); params["kind"] = kind
    if status:
        if status not in ASSET_STATUSES:
            raise ValueError(f"Asset status must be one of {', '.join(ASSET_STATUSES)}.")
        clauses.append("status=:status"); params["status"] = status
    if query:
        clauses.append("(name LIKE :q OR location LIKE :q OR notes LIKE :q)"); params["q"] = f"%{query.strip()}%"
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connect() as conn:
        rows = conn.execute(f"SELECT * FROM assets{where} ORDER BY kind, name LIMIT :limit", {**params, "limit": max(1, min(limit, 500))}).fetchall()
    return [get_asset(r["id"]) or dict(r) for r in rows]


def update_asset(asset_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"name", "kind", "location", "status", "maintenance_due_at", "notes"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown asset field(s): {', '.join(sorted(unknown))}.")
    values: dict[str, Any] = {}
    if "name" in fields:
        name = str(fields["name"]).strip()
        if not name:
            raise ValueError("Asset name must not be empty.")
        values["name"] = name
    if "kind" in fields:
        if fields["kind"] not in ASSET_KINDS:
            raise ValueError(f"Asset kind must be one of {', '.join(ASSET_KINDS)}.")
        values["kind"] = fields["kind"]
    if "location" in fields:
        values["location"] = str(fields["location"])
    if "status" in fields:
        if fields["status"] not in ASSET_STATUSES:
            raise ValueError(f"Asset status must be one of {', '.join(ASSET_STATUSES)}.")
        values["status"] = fields["status"]
    if "maintenance_due_at" in fields:
        values["maintenance_due_at"] = _validate_iso(fields.get("maintenance_due_at"), "maintenance_due_at")
    if "notes" in fields:
        values["notes"] = str(fields["notes"])
    _refuse_sensitive({k: v for k, v in values.items() if isinstance(v, str)})
    asset = get_asset(asset_id)
    if not asset:
        return None
    if not values:
        return asset
    values["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with connect() as conn:
        conn.execute(f"UPDATE assets SET {sets} WHERE id=:id", {**values, "id": asset["id"]})
    return get_asset(asset["id"])


def record_asset_event(asset_id: str, event_type: str, message: str = "", data: dict[str, Any] | None = None, status: str | None = None, telemetry: dict[str, Any] | None = None) -> dict[str, Any] | None:
    asset = get_asset(asset_id)
    if not asset:
        return None
    if status is not None and status not in ASSET_STATUSES:
        raise ValueError(f"Asset status must be one of {', '.join(ASSET_STATUSES)}.")
    _refuse_sensitive({"event_type": event_type, "message": message})
    now = utc_iso()
    event = {"id": new_id(), "asset_id": asset["id"], "event_type": (event_type or "update").strip(),
             "message": message or "", "data_json": json.dumps(data or {}, ensure_ascii=False, default=str), "created_at": now}
    with connect() as conn:
        conn.execute(
            "INSERT INTO asset_events(id,asset_id,event_type,message,data_json,created_at) VALUES (:id,:asset_id,:event_type,:message,:data_json,:created_at)",
            event,
        )
        if status is not None or telemetry is not None:
            merged = dict(asset.get("telemetry") or {})
            if telemetry:
                merged.update(telemetry)
            conn.execute(
                "UPDATE assets SET status=COALESCE(?,status), telemetry_json=?, updated_at=? WHERE id=?",
                (status, json.dumps(merged, ensure_ascii=False, default=str), now, asset["id"]),
            )
        else:
            conn.execute("UPDATE assets SET updated_at=? WHERE id=?", (now, asset["id"]))
    return get_asset(asset["id"])


def list_asset_events(asset_id: str, limit: int = 50) -> list[dict[str, Any]]:
    asset = get_asset(asset_id)
    if not asset:
        return []
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM asset_events WHERE asset_id=? ORDER BY created_at DESC LIMIT ?",
            (asset["id"], max(1, min(limit, 200))),
        ).fetchall()
    events = rows_to_dicts(rows)
    for event in events:
        try:
            event["data"] = json.loads(event.pop("data_json") or "{}")
        except ValueError:
            event["data"] = {}
    return events


def delete_asset(asset_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM assets WHERE id=?", (asset_id,))
    return bool(cur.rowcount)


def add_workflow(name: str, definition: dict[str, Any], description: str = "", enabled: bool = True) -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        raise ValueError("Workflow name must not be empty.")
    if not isinstance(definition, dict) or not isinstance(definition.get("steps"), list):
        raise ValueError("Workflow definition must be an object with a steps list.")
    _refuse_sensitive({"name": name, "description": description})
    now = utc_iso()
    row = {"id": new_id(), "name": name, "description": description or "",
           "definition_json": json.dumps(definition, ensure_ascii=False, default=str),
           "enabled": 1 if enabled else 0, "created_at": now, "updated_at": now}
    with connect() as conn:
        conn.execute(
            "INSERT INTO workflows(id,name,description,definition_json,enabled,created_at,updated_at) VALUES (:id,:name,:description,:definition_json,:enabled,:created_at,:updated_at)",
            row,
        )
    return get_workflow(row["id"]) or row


def _workflow_row(row: sqlite3.Row) -> dict[str, Any]:
    workflow = dict(row)
    try:
        workflow["definition"] = json.loads(workflow.pop("definition_json") or "{}")
    except ValueError:
        workflow["definition"] = {}
    workflow["enabled"] = bool(workflow.get("enabled"))
    return workflow


def get_workflow(workflow_ref: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM workflows WHERE id=? OR lower(name)=lower(?)", (workflow_ref, workflow_ref)).fetchone()
    return _workflow_row(row) if row else None


def list_workflows(enabled_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        if enabled_only:
            rows = conn.execute("SELECT * FROM workflows WHERE enabled=1 ORDER BY name LIMIT ?", (max(1, min(limit, 300)),)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM workflows ORDER BY name LIMIT ?", (max(1, min(limit, 300)),)).fetchall()
    return [_workflow_row(r) for r in rows]


def update_workflow(workflow_ref: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"name", "description", "definition", "enabled"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown workflow field(s): {', '.join(sorted(unknown))}.")
    workflow = get_workflow(workflow_ref)
    if not workflow:
        return None
    values: dict[str, Any] = {}
    if "name" in fields:
        name = str(fields["name"]).strip()
        if not name:
            raise ValueError("Workflow name must not be empty.")
        values["name"] = name
    if "description" in fields:
        values["description"] = str(fields["description"])
    if "definition" in fields:
        definition = fields["definition"]
        if not isinstance(definition, dict) or not isinstance(definition.get("steps"), list):
            raise ValueError("Workflow definition must be an object with a steps list.")
        values["definition_json"] = json.dumps(definition, ensure_ascii=False, default=str)
    if "enabled" in fields:
        values["enabled"] = 1 if fields["enabled"] else 0
    _refuse_sensitive({k: v for k, v in values.items() if isinstance(v, str)})
    if not values:
        return workflow
    values["updated_at"] = utc_iso()
    sets = ", ".join(f"{k}=:{k}" for k in values)
    with connect() as conn:
        conn.execute(f"UPDATE workflows SET {sets} WHERE id=:id", {**values, "id": workflow["id"]})
    return get_workflow(workflow["id"])


def delete_workflow(workflow_ref: str) -> bool:
    workflow = get_workflow(workflow_ref)
    if not workflow:
        return False
    with connect() as conn:
        cur = conn.execute("DELETE FROM workflows WHERE id=?", (workflow["id"],))
    return bool(cur.rowcount)


def create_workflow_run(workflow_id: str) -> dict[str, Any]:
    row = {"id": new_id(), "workflow_id": workflow_id, "status": "running", "result_json": "{}", "started_at": utc_iso(), "finished_at": None}
    with connect() as conn:
        conn.execute(
            "INSERT INTO workflow_runs(id,workflow_id,status,result_json,started_at,finished_at) VALUES (:id,:workflow_id,:status,:result_json,:started_at,:finished_at)",
            row,
        )
    return row


def finish_workflow_run(run_id: str, status: str, result: dict[str, Any]) -> dict[str, Any] | None:
    if status not in {"running", "completed", "failed", "approval_required", "cancelled"}:
        raise ValueError("Invalid workflow run status.")
    with connect() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status=?, result_json=?, finished_at=? WHERE id=?",
            (status, json.dumps(result, ensure_ascii=False, default=str), utc_iso(), run_id),
        )
        row = conn.execute("SELECT * FROM workflow_runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        return None
    run = dict(row)
    try:
        run["result"] = json.loads(run.pop("result_json") or "{}")
    except ValueError:
        run["result"] = {}
    return run


def list_workflow_runs(workflow_ref: str = "", limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        if workflow_ref:
            workflow = get_workflow(workflow_ref)
            if not workflow:
                return []
            rows = conn.execute(
                "SELECT * FROM workflow_runs WHERE workflow_id=? ORDER BY started_at DESC LIMIT ?",
                (workflow["id"], max(1, min(limit, 200))),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM workflow_runs ORDER BY started_at DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    runs = rows_to_dicts(rows)
    for run in runs:
        try:
            run["result"] = json.loads(run.pop("result_json") or "{}")
        except ValueError:
            run["result"] = {}
    return runs


def save_research_report(title: str, question: str, content: dict[str, Any]) -> dict[str, Any]:
    _refuse_sensitive({"title": title, "question": question})
    row = {"id": new_id(), "title": title, "question": question,
           "content_json": json.dumps(content, ensure_ascii=False, default=str), "created_at": utc_iso()}
    with connect() as conn:
        conn.execute("INSERT INTO research_reports(id,title,question,content_json,created_at) VALUES (:id,:title,:question,:content_json,:created_at)", row)
    return get_research_report(row["id"]) or row


def get_research_report(report_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM research_reports WHERE id=?", (report_id,)).fetchone()
    if not row:
        return None
    report = dict(row)
    try:
        report["content"] = json.loads(report.pop("content_json") or "{}")
    except ValueError:
        report["content"] = {}
    return report


def list_research_reports(limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT id,title,question,created_at FROM research_reports ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    return rows_to_dicts(rows)


def replace_file_snapshots(rows: list[dict[str, Any]]) -> int:
    now = utc_iso()
    with connect() as conn:
        conn.execute("DELETE FROM file_snapshots")
        for row in rows:
            conn.execute(
                "INSERT INTO file_snapshots(path,rel_path,size,digest,modified_at,captured_at) VALUES (?,?,?,?,?,?)",
                (row["path"], row["rel_path"], int(row["size"]), row["digest"], row.get("modified_at"), now),
            )
    return len(rows)


def list_file_snapshots() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM file_snapshots ORDER BY rel_path").fetchall()
    return rows_to_dicts(rows)


def replace_file_snapshots_scope(prefix: str, rows: list[dict[str, Any]]) -> int:
    """Replace the baseline for one folder/file prefix, leaving other baselines intact."""
    now = utc_iso()
    prefix = (prefix or "").rstrip("/\\")
    with connect() as conn:
        if prefix:
            conn.execute(
                "DELETE FROM file_snapshots WHERE path=? OR substr(path, 1, ?)=?",
                (prefix, len(prefix) + 1, prefix + "/"),
            )
        else:
            conn.execute("DELETE FROM file_snapshots")
        for row in rows:
            conn.execute(
                "INSERT OR REPLACE INTO file_snapshots(path,rel_path,size,digest,modified_at,captured_at) VALUES (?,?,?,?,?,?)",
                (row["path"], row["rel_path"], int(row["size"]), row["digest"], row.get("modified_at"), now),
            )
    return len(rows)


def add_knowledge_link(source_kind: str, source_id: str, source_label: str, relation: str, target_kind: str, target_id: str, target_label: str) -> dict[str, Any]:
    _refuse_sensitive({"source_label": source_label, "relation": relation, "target_label": target_label})
    row = {"id": new_id(), "source_kind": source_kind.strip(), "source_id": source_id.strip(), "source_label": source_label.strip(),
           "relation": relation.strip(), "target_kind": target_kind.strip(), "target_id": target_id.strip(),
           "target_label": target_label.strip(), "created_at": utc_iso()}
    if not all(row[k] for k in ("source_kind", "source_id", "relation", "target_kind", "target_id")):
        raise ValueError("Knowledge link source, relation and target are required.")
    with connect() as conn:
        conn.execute(
            """INSERT INTO knowledge_links(id,source_kind,source_id,source_label,relation,target_kind,target_id,target_label,created_at)
               VALUES (:id,:source_kind,:source_id,:source_label,:relation,:target_kind,:target_id,:target_label,:created_at)""", row)
    return row


def list_knowledge_links(kind: str = "", record_id: str = "", limit: int = 200) -> list[dict[str, Any]]:
    clauses: list[str] = []; params: dict[str, Any] = {}
    if kind:
        clauses.append("(source_kind=:k OR target_kind=:k)"); params["k"] = kind.strip()
    if record_id:
        clauses.append("(source_id=:rid OR target_id=:rid)"); params["rid"] = record_id.strip()
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connect() as conn:
        rows = conn.execute(f"SELECT * FROM knowledge_links{where} ORDER BY created_at DESC LIMIT :limit", {**params, "limit": max(1, min(limit, 500))}).fetchall()
    return rows_to_dicts(rows)


def delete_knowledge_link(link_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM knowledge_links WHERE id=?", (link_id,))
    return bool(cur.rowcount)


def database_integrity() -> dict[str, Any]:
    with connect() as conn:
        integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        quick = [str(r[0]) for r in conn.execute("PRAGMA quick_check").fetchall()]
        fk_errors = [dict(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
    return {"integrity_check": integrity, "quick_check": quick, "foreign_key_violations": len(fk_errors),
            "ok": integrity == ["ok"] and not fk_errors}


def tool_log_stats(limit: int = 1000) -> dict[str, Any]:
    entries = list_log(max(1, min(limit, 5000)))
    failures = 0
    approvals = 0
    by_tool: dict[str, int] = {}
    for entry in entries:
        by_tool[entry["tool"]] = by_tool.get(entry["tool"], 0) + 1
        if entry.get("approved"):
            approvals += 1
        result = entry.get("result") or ""
        if '"ok": false' in result or '"ok":false' in result or result.startswith("Refused") or "failed" in result.lower():
            failures += 1
    return {"sampled": len(entries), "failures_sampled": failures, "approved_actions_sampled": approvals,
            "top_tools": sorted(by_tool.items(), key=lambda item: -item[1])[:10]}


def knowledge_link_count() -> int:
    with connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM knowledge_links").fetchone()[0])


def _partner_counts(now: Any) -> dict[str, Any]:
    """Counts across the operating-partner registers (best-effort per register)."""
    def safe(fn, default):
        try:
            return fn()
        except Exception:  # noqa: BLE001 - overview must never fail on one register
            return default

    overdue_commitments = safe(lambda: sum(
        1 for c in list_commitments(status="open", limit=300)
        if c.get("due_at") and parse_utc(c["due_at"]) < now), 0)
    opportunities_open = safe(lambda: len([
        o for o in list_opportunities(limit=300)
        if o["status"] not in {"won", "lost", "dismissed"}]), 0)
    leads_followup_due = safe(lambda: sum(
        1 for lead in list_leads(limit=300)
        if lead.get("next_followup_at") and parse_utc(lead["next_followup_at"]) <= now
        and lead["stage"] not in {"won", "lost"}), 0)
    return {
        "life_goals_active": safe(lambda: len(list_life_goals(status="active", limit=200)), 0),
        "commitments_overdue": overdue_commitments,
        "opportunities_open": opportunities_open,
        "overdue_invoices": safe(lambda: len(list_invoices(status="overdue", limit=200)), 0),
        "open_debts": safe(lambda: len(list_debts(status="open", limit=200)), 0),
        "leads_followup_due": leads_followup_due,
        "legal_open_deadlines_14d": safe(lambda: sum(
            1 for m in list_legal_matters(status="open", limit=200)
            if m.get("deadline_at") and now - timedelta(days=1) <= parse_utc(m["deadline_at"]) <= now + timedelta(days=14)), 0),
        "brands": safe(lambda: len(list_brands(limit=100)), 0),
        "inventory_items": safe(lambda: len(list_inventory_items(limit=300)), 0),
        "skills_tracked": safe(lambda: len(list_skills(limit=300)), 0),
    }


def executive_overview() -> dict[str, Any]:
    now = parse_utc(utc_iso())
    tasks = task_stats()
    overdue_tasks = [t for t in list_tasks(status="open", limit=100) if t.get("due_at") and parse_utc(t["due_at"]) < now]
    overdue_tasks += [t for t in list_tasks(status="in_progress", limit=100) if t.get("due_at") and parse_utc(t["due_at"]) < now]
    missions = list_missions(limit=100)
    assets = list_assets(limit=200)
    maintenance_due = [a for a in assets if a.get("maintenance_due_at") and parse_utc(a["maintenance_due_at"]) <= now and a["status"] != "maintenance"]
    workflows = list_workflows(limit=100)
    runs = list_workflow_runs(limit=20)
    return {
        "tasks": tasks,
        "overdue_tasks": overdue_tasks[:10],
        "missions": {
            "total": len(missions),
            "active": sum(1 for m in missions if m["status"] == "active"),
            "blocked_steps": sum(int((m.get("progress") or {}).get("blocked_steps") or 0) for m in missions),
            "active_missions": [m for m in missions if m["status"] == "active"][:5],
        },
        "assets": {
            "total": len(assets),
            "online": sum(1 for a in assets if a["status"] == "online"),
            "offline": sum(1 for a in assets if a["status"] == "offline"),
            "maintenance_due": maintenance_due[:10],
        },
        "workflows": {"total": len(workflows), "enabled": sum(1 for w in workflows if w.get("enabled")),
                      "recent_failed_runs": sum(1 for r in runs if r["status"] == "failed")},
        "contacts": len(list_contacts(limit=1)) and len(list_contacts(limit=500)),
        "research_reports": len(list_research_reports(limit=500)),
        "knowledge_links": knowledge_link_count(),
        "file_snapshots": len(list_file_snapshots()),
        "partner": _partner_counts(now),
    }


# ---- Breaking-news monitor ----

def add_news_item(url: str, title: str, source: str, summary: str,
                  published_at: str | None, is_breaking: bool) -> dict[str, Any] | None:
    """Insert a news item; returns None when the URL was already stored."""
    try:
        _refuse_sensitive(title)
    except Exception:  # noqa: BLE001 - a sensitive-looking headline is skipped, never stored
        return None
    row = {
        "id": new_id(), "url": url[:1000], "title": title[:500], "source": source[:200],
        "summary": summary[:1200], "published_at": published_at or None,
        "fetched_at": utc_iso(), "is_breaking": 1 if is_breaking else 0, "seen": 0,
    }
    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO news_items(id,url,title,source,summary,published_at,fetched_at,is_breaking,seen)
                   VALUES (:id,:url,:title,:source,:summary,:published_at,:fetched_at,:is_breaking,:seen)""", row)
    except Exception:  # noqa: BLE001 - duplicate URL (UNIQUE) means "already known"
        return None
    return row


def list_news(limit: int = 25, breaking_only: bool = False, unseen_only: bool = False,
              source: str = "") -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if breaking_only:
        clauses.append("is_breaking=1")
    if unseen_only:
        clauses.append("seen=0")
    if source:
        clauses.append("source=?")
        params.append(source)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM news_items{where} ORDER BY fetched_at DESC, rowid DESC LIMIT ?", (*params, limit)
        ).fetchall()
    return rows_to_dicts(rows)


def unseen_breaking_count() -> int:
    with connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM news_items WHERE is_breaking=1 AND seen=0").fetchone()[0])


def mark_news_seen(item_ids: list[str] | None = None) -> int:
    with connect() as conn:
        if item_ids:
            placeholders = ",".join("?" for _ in item_ids)
            cur = conn.execute(f"UPDATE news_items SET seen=1 WHERE id IN ({placeholders})", item_ids)
        else:
            cur = conn.execute("UPDATE news_items SET seen=1 WHERE seen=0")
        return int(cur.rowcount or 0)


def prune_old_news(older_than_days: int = 30) -> int:
    cutoff = utc_iso(parse_utc(utc_iso()) - timedelta(days=older_than_days))
    with connect() as conn:
        cur = conn.execute("DELETE FROM news_items WHERE fetched_at < ?", (cutoff,))
        return int(cur.rowcount or 0)


def latest_news_fetch_at() -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT MAX(fetched_at) AS m FROM news_items").fetchone()
    return row["m"] if row and row["m"] else None


# ---- Security events ----

def add_security_event(kind: str, detail: str, dedupe_hours: int = 1) -> dict[str, Any] | None:
    """Record a security-relevant event. Repeats of the same kind+detail
    within the dedupe window return None instead of flooding the log."""
    detail = detail[:300]
    if dedupe_hours > 0:
        cutoff = utc_iso(parse_utc(utc_iso()) - timedelta(hours=dedupe_hours))
        with connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM security_events WHERE kind=? AND detail=? AND created_at>? LIMIT 1",
                (kind, detail, cutoff),
            ).fetchone()
        if row:
            return None
    row = {"id": new_id(), "kind": kind, "detail": detail, "created_at": utc_iso()}
    with connect() as conn:
        conn.execute("INSERT INTO security_events(id,kind,detail,created_at) VALUES (:id,:kind,:detail,:created_at)", row)
    return row


def list_security_events(limit: int = 50, kind: str = "") -> list[dict[str, Any]]:
    with connect() as conn:
        if kind:
            rows = conn.execute(
                "SELECT * FROM security_events WHERE kind=? ORDER BY created_at DESC LIMIT ?", (kind, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM security_events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return rows_to_dicts(rows)


# ---- Feedback & learning ----

FEEDBACK_RATINGS = {1, -1}


def add_feedback(message_id: str, rating: int, note: str = "") -> dict[str, Any]:
    if rating not in FEEDBACK_RATINGS:
        raise ValueError("rating must be 1 (helpful) or -1 (not helpful).")
    _refuse_sensitive(note)
    row = {"id": new_id(), "message_id": (message_id or "")[:100], "rating": rating,
           "note": note[:500], "created_at": utc_iso()}
    with connect() as conn:
        conn.execute(
            "INSERT INTO feedback(id,message_id,rating,note,created_at) VALUES (:id,:message_id,:rating,:note,:created_at)", row)
    return row


def feedback_stats() -> dict[str, Any]:
    with connect() as conn:
        up = int(conn.execute("SELECT COUNT(*) FROM feedback WHERE rating=1").fetchone()[0])
        down = int(conn.execute("SELECT COUNT(*) FROM feedback WHERE rating=-1").fetchone()[0])
        notes = [r["note"] for r in conn.execute(
            "SELECT note FROM feedback WHERE rating=-1 AND note!='' ORDER BY created_at DESC LIMIT 5").fetchall()] if down else []
    return {"up": up, "down": down, "total": up + down, "down_notes": notes}


def save_learning_review(report: dict[str, Any]) -> dict[str, Any]:
    row = {"id": new_id(), "report": json.dumps(report), "created_at": utc_iso()}
    with connect() as conn:
        conn.execute("INSERT INTO learning_reviews(id,report,created_at) VALUES (:id,:report,:created_at)", row)
    return {**report, "review_id": row["id"], "created_at": row["created_at"]}


def list_learning_reviews(limit: int = 5) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM learning_reviews ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    reviews = []
    for row in rows_to_dicts(rows):
        try:
            parsed = json.loads(row["report"])
        except (TypeError, ValueError):
            parsed = {"raw": row["report"]}
        reviews.append({**parsed, "review_id": row["id"], "created_at": row["created_at"]})
    return reviews


def latest_learning_review_at() -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT MAX(created_at) AS m FROM learning_reviews").fetchone()
    return row["m"] if row and row["m"] else None


# ---- Memory use tracking (learning loop evidence) ----

def record_memory_use(memory_ids: list[str]) -> None:
    """Best-effort: bump use counters for memories recalled in a search."""
    ids = [m for m in memory_ids if m]
    if not ids:
        return
    now = utc_iso()
    try:
        with connect() as conn:
            for memory_id in ids[:20]:
                conn.execute(
                    "UPDATE memories SET use_count=use_count+1, last_used_at=? WHERE id=?", (now, memory_id))
    except Exception:  # noqa: BLE001 - usage tracking must never break recall
        pass


def memory_usage_report(limit: int = 10) -> dict[str, Any]:
    with connect() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0])
        used = int(conn.execute("SELECT COUNT(*) FROM memories WHERE use_count>0").fetchone()[0])
        never_rows = conn.execute(
            "SELECT id, category, content, updated_at FROM memories WHERE use_count=0 ORDER BY updated_at ASC LIMIT ?",
            (limit,)).fetchall()
        top_rows = conn.execute(
            "SELECT id, category, content, use_count, last_used_at FROM memories WHERE use_count>0 ORDER BY use_count DESC LIMIT ?",
            (limit,)).fetchall()
        stale_rows = conn.execute(
            """SELECT id, category, content, updated_at, use_count FROM memories
               WHERE status='confirmed' AND use_count<=1 AND updated_at < ? ORDER BY updated_at ASC LIMIT ?""",
            (utc_iso(parse_utc(utc_iso()) - timedelta(days=90)), limit)).fetchall()
    return {
        "total": total, "ever_used": used, "never_used": total - used,
        "most_used": rows_to_dicts(top_rows),
        "never_used_samples": rows_to_dicts(never_rows),
        "stale_candidates": rows_to_dicts(stale_rows),
    }


# ---- Operating-partner registers (generic helpers) ----

def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _reg_insert(table: str, row: dict[str, Any]) -> dict[str, Any]:
    with connect() as conn:
        stored = {k: v for k, v in row.items() if k in _table_columns(conn, table)}
        cols = ", ".join(stored.keys())
        marks = ", ".join(":" + k for k in stored.keys())
        conn.execute(f"INSERT INTO {table}({cols}) VALUES ({marks})", stored)
    return stored


def _reg_list(table: str, order: str = "created_at DESC", limit: int = 100,
              where: str = "", params: tuple = ()) -> list[dict[str, Any]]:
    clause = f" WHERE {where}" if where else ""
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM {table}{clause} ORDER BY {order} LIMIT ?", (*params, limit)).fetchall()
    return rows_to_dicts(rows)


def _reg_get(table: str, row_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (row_id,)).fetchone()
    return dict(row) if row else None


def _reg_update(table: str, row_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    with connect() as conn:
        known = _table_columns(conn, table)
    clean = {k: v for k, v in fields.items() if v is not None and k in known}
    if not clean:
        return _reg_get(table, row_id)
    sets = ", ".join(f"{k}=:{k}" for k in clean)
    with connect() as conn:
        conn.execute(f"UPDATE {table} SET {sets} WHERE id=:rid", {**clean, "rid": row_id})
    return _reg_get(table, row_id)


def _reg_delete(table: str, row_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
        return bool(cur.rowcount)


def _stamp_new(row: dict[str, Any]) -> dict[str, Any]:
    now = utc_iso()
    row.setdefault("id", new_id())
    row.setdefault("created_at", now)
    if "updated_at" in row or True:
        row.setdefault("updated_at", now)
    return row


# Life goals / habits / commitments / dates
def add_life_goal(title: str, area: str = "personal", horizon: str = "medium",
                  target_date: str | None = None, notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(notes)
    return _reg_insert("life_goals", _stamp_new({
        "title": title, "area": area, "horizon": horizon, "target_date": target_date,
        "progress": 0.0, "status": "active", "notes": notes}))


def list_life_goals(status: str = "", limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("life_goals", where="status=?" if status else "", params=(status,) if status else ())


def get_life_goal(goal_id: str) -> dict[str, Any] | None: return _reg_get("life_goals", goal_id)
def update_life_goal(goal_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("life_goals", goal_id, fields)
def delete_life_goal(goal_id: str) -> bool: return _reg_delete("life_goals", goal_id)


def add_habit(name: str, cadence: str = "daily", target_per_week: int = 7) -> dict[str, Any]:
    _refuse_sensitive(name)
    return _reg_insert("habits", _stamp_new({"name": name, "cadence": cadence,
                                              "target_per_week": int(target_per_week), "archived": 0}))


def list_habits(limit: int = 100, include_archived: bool = False) -> list[dict[str, Any]]:
    return _reg_list("habits", where="" if include_archived else "archived=0", limit=limit)


def get_habit(habit_id: str) -> dict[str, Any] | None: return _reg_get("habits", habit_id)
def update_habit(habit_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    return _reg_update("habits", habit_id, fields)
def delete_habit(habit_id: str) -> bool: return _reg_delete("habits", habit_id)


def log_habit(habit_id: str, logged_at: str | None = None, note: str = "") -> dict[str, Any]:
    _refuse_sensitive(note)
    return _reg_insert("habit_logs", {"id": new_id(), "habit_id": habit_id,
                                      "logged_at": logged_at or utc_iso(), "note": note})


def list_habit_logs(habit_id: str, limit: int = 365) -> list[dict[str, Any]]:
    return _reg_list("habit_logs", order="logged_at DESC", limit=limit, where="habit_id=?", params=(habit_id,))


def add_commitment(title: str, person: str = "", project_id: str | None = None,
                   due_at: str | None = None) -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(person)
    return _reg_insert("commitments", _stamp_new({
        "title": title, "person": person, "project_id": project_id, "due_at": due_at, "status": "open"}))


def list_commitments(status: str = "", limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("commitments", where="status=?" if status else "", params=(status,) if status else ())


def get_commitment(cid: str) -> dict[str, Any] | None: return _reg_get("commitments", cid)
def update_commitment(cid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("commitments", cid, fields)
def delete_commitment(cid: str) -> bool: return _reg_delete("commitments", cid)


def add_important_date(title: str, month: int, day: int, recurrence: str = "yearly",
                       person: str = "", notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(notes)
    return _reg_insert("important_dates", _stamp_new({
        "title": title, "month": int(month), "day": int(day), "recurrence": recurrence,
        "person": person, "notes": notes}))


def list_important_dates(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("important_dates", order="month, day", limit=limit)


def get_important_date(did: str) -> dict[str, Any] | None: return _reg_get("important_dates", did)
def delete_important_date(did: str) -> bool: return _reg_delete("important_dates", did)


# Finance: expenses, budgets, invoices, debts
def add_expense(title: str, amount: float, currency: str = "NGN", kind: str = "expense",
                category: str = "general", spent_at: str | None = None, account: str = "",
                subscription: bool = False, renewal_at: str | None = None, notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(notes)
    return _reg_insert("expenses", _stamp_new({
        "title": title, "amount": float(amount), "currency": currency, "kind": kind,
        "category": category, "spent_at": spent_at or utc_iso(), "account": account,
        "subscription": 1 if subscription else 0, "renewal_at": renewal_at, "notes": notes}))


def list_expenses(limit: int = 200, kind: str = "", category: str = "", since: str = "") -> list[dict[str, Any]]:
    clauses: list[str] = []; params: list[Any] = []
    if kind: clauses.append("kind=?"); params.append(kind)
    if category: clauses.append("category=?"); params.append(category)
    if since: clauses.append("spent_at>=?"); params.append(since)
    return _reg_list("expenses", order="spent_at DESC", limit=limit,
                     where=" AND ".join(clauses), params=tuple(params))


def get_expense(eid: str) -> dict[str, Any] | None: return _reg_get("expenses", eid)
def update_expense(eid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("expenses", eid, fields)
def delete_expense(eid: str) -> bool: return _reg_delete("expenses", eid)


def add_budget(category: str, amount: float, period: str = "monthly", currency: str = "NGN") -> dict[str, Any]:
    return _reg_insert("budgets", _stamp_new({"category": category, "period": period,
                                              "amount": float(amount), "currency": currency}))


def list_budgets(limit: int = 100) -> list[dict[str, Any]]: return _reg_list("budgets", limit=limit)
def update_budget(bid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("budgets", bid, fields)
def delete_budget(bid: str) -> bool: return _reg_delete("budgets", bid)


def add_invoice(number: str, title: str, client: str = "", amount: float = 0.0, currency: str = "NGN",
                status: str = "draft", issued_at: str | None = None, due_at: str | None = None,
                notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(client); _refuse_sensitive(notes)
    return _reg_insert("invoices", _stamp_new({
        "number": number, "title": title, "client": client, "amount": float(amount),
        "currency": currency, "status": status, "issued_at": issued_at, "due_at": due_at, "notes": notes}))


def list_invoices(status: str = "", limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("invoices", where="status=?" if status else "", params=(status,) if status else ())


def get_invoice(iid: str) -> dict[str, Any] | None: return _reg_get("invoices", iid)
def get_invoice_by_number(number: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE number=?", (number,)).fetchone()
    return dict(row) if row else None
def update_invoice(iid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("invoices", iid, fields)
def delete_invoice(iid: str) -> bool: return _reg_delete("invoices", iid)


def add_debt(name: str, creditor: str = "", amount: float = 0.0, currency: str = "NGN",
             due_at: str | None = None, notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(notes)
    return _reg_insert("debts", _stamp_new({
        "name": name, "creditor": creditor, "amount": float(amount), "currency": currency,
        "due_at": due_at, "status": "open", "notes": notes}))


def list_debts(status: str = "", limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("debts", where="status=?" if status else "", params=(status,) if status else ())


def update_debt(did: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("debts", did, fields)
def delete_debt(did: str) -> bool: return _reg_delete("debts", did)


# Opportunities
def add_opportunity(title: str, kind: str = "business", description: str = "", source_url: str = "",
                    deadline_at: str | None = None, value_estimate: float | None = None,
                    currency: str = "NGN", score: float = 0.0, eligibility_notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(description); _refuse_sensitive(eligibility_notes)
    return _reg_insert("opportunities", _stamp_new({
        "title": title, "kind": kind, "description": description, "source_url": source_url,
        "deadline_at": deadline_at, "value_estimate": value_estimate, "currency": currency,
        "score": float(score), "status": "new", "eligibility_notes": eligibility_notes}))


def list_opportunities(status: str = "", kind: str = "", limit: int = 100) -> list[dict[str, Any]]:
    clauses: list[str] = []; params: list[Any] = []
    if status: clauses.append("status=?"); params.append(status)
    if kind: clauses.append("kind=?"); params.append(kind)
    return _reg_list("opportunities", order="score DESC, created_at DESC", limit=limit,
                     where=" AND ".join(clauses), params=tuple(params))


def get_opportunity(oid: str) -> dict[str, Any] | None: return _reg_get("opportunities", oid)
def update_opportunity(oid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("opportunities", oid, fields)
def delete_opportunity(oid: str) -> bool: return _reg_delete("opportunities", oid)


# Brands & mentions
def add_brand(name: str, handles: str = "", voice: str = "", assets_notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(handles)
    return _reg_insert("brands", _stamp_new({"name": name, "handles": handles, "voice": voice,
                                             "assets_notes": assets_notes, "status": "active"}))


def list_brands(limit: int = 50) -> list[dict[str, Any]]: return _reg_list("brands", limit=limit)
def get_brand(bid: str) -> dict[str, Any] | None: return _reg_get("brands", bid)
def update_brand(bid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("brands", bid, fields)
def delete_brand(bid: str) -> bool: return _reg_delete("brands", bid)


def add_mention(title: str, url: str = "", source: str = "", sentiment: str = "neutral",
                brand_id: str | None = None, flagged: bool = False) -> dict[str, Any] | None:
    try:
        _refuse_sensitive(title)
    except Exception:  # noqa: BLE001 - sensitive-looking headlines are skipped
        return None
    row = _stamp_new({"title": title, "url": url, "source": source, "sentiment": sentiment,
                      "brand_id": brand_id, "flagged": 1 if flagged else 0})
    row["detected_at"] = utc_iso()
    return _reg_insert("mentions", row)


def list_mentions(limit: int = 100, brand_id: str = "", flagged_only: bool = False) -> list[dict[str, Any]]:
    clauses: list[str] = []; params: list[Any] = []
    if brand_id: clauses.append("brand_id=?"); params.append(brand_id)
    if flagged_only: clauses.append("flagged=1")
    return _reg_list("mentions", order="detected_at DESC", limit=limit,
                     where=" AND ".join(clauses), params=tuple(params))


# Negotiations & legal
def add_negotiation(title: str, counterparty: str = "", our_position: str = "", their_offer: str = "",
                    leverage: str = "", threshold_notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(our_position); _refuse_sensitive(their_offer)
    return _reg_insert("negotiations", _stamp_new({
        "title": title, "counterparty": counterparty, "our_position": our_position,
        "their_offer": their_offer, "leverage": leverage, "threshold_notes": threshold_notes,
        "status": "preparing", "outcome": ""}))


def list_negotiations(limit: int = 50) -> list[dict[str, Any]]: return _reg_list("negotiations", limit=limit)
def get_negotiation(nid: str) -> dict[str, Any] | None: return _reg_get("negotiations", nid)
def update_negotiation(nid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("negotiations", nid, fields)
def delete_negotiation(nid: str) -> bool: return _reg_delete("negotiations", nid)


def add_legal_matter(title: str, kind: str = "contract", counterparty: str = "",
                     deadline_at: str | None = None, risk_notes: str = "", summary: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(risk_notes); _refuse_sensitive(summary)
    return _reg_insert("legal_matters", _stamp_new({
        "title": title, "kind": kind, "counterparty": counterparty, "deadline_at": deadline_at,
        "status": "open", "risk_notes": risk_notes, "summary": summary}))


def list_legal_matters(status: str = "", limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("legal_matters", where="status=?" if status else "", params=(status,) if status else ())


def get_legal_matter(mid: str) -> dict[str, Any] | None: return _reg_get("legal_matters", mid)
def update_legal_matter(mid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("legal_matters", mid, fields)
def delete_legal_matter(mid: str) -> bool: return _reg_delete("legal_matters", mid)


# Education: skills, study, reading
def upsert_skill(name: str, level: int, target: int, notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(notes)
    existing = None
    with connect() as conn:
        row = conn.execute("SELECT * FROM skills WHERE name=?", (name,)).fetchone()
        existing = dict(row) if row else None
    if existing:
        return _reg_update("skills", existing["id"], {"level": int(level), "target": int(target),
                                                      "notes": notes, "updated_at": utc_iso()})  # type: ignore[return-value]
    return _reg_insert("skills", {"id": new_id(), "name": name, "level": int(level),
                                  "target": int(target), "notes": notes, "updated_at": utc_iso()})


def list_skills(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("skills", order="level ASC", limit=limit)


def add_study_session(topic: str, minutes: int, logged_at: str | None = None, notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(topic); _refuse_sensitive(notes)
    return _reg_insert("study_sessions", {"id": new_id(), "topic": topic, "minutes": int(minutes),
                                          "logged_at": logged_at or utc_iso(), "notes": notes})


def list_study_sessions(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("study_sessions", order="logged_at DESC", limit=limit)


def add_reading_item(title: str, author: str = "", url: str = "") -> dict[str, Any]:
    _refuse_sensitive(title)
    return _reg_insert("reading_items", _stamp_new({"title": title, "author": author, "url": url, "status": "want"}))


def list_reading_items(status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("reading_items", where="status=?" if status else "", params=(status,) if status else ())


def update_reading_item(rid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    return _reg_update("reading_items", rid, fields)
def delete_reading_item(rid: str) -> bool: return _reg_delete("reading_items", rid)


# Health & wellbeing (organised records only — never diagnosis)
def add_health_log(kind: str, value: float | None = None, unit: str = "", logged_at: str | None = None,
                   notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(notes)
    return _reg_insert("health_logs", {"id": new_id(), "kind": kind, "value": value, "unit": unit,
                                       "logged_at": logged_at or utc_iso(), "notes": notes})


def list_health_logs(limit: int = 200, kind: str = "") -> list[dict[str, Any]]:
    return _reg_list("health_logs", order="logged_at DESC", limit=limit,
                     where="kind=?" if kind else "", params=(kind,) if kind else ())


# Travel
def add_trip(title: str, destination: str = "", starts_at: str | None = None, ends_at: str | None = None,
             budget_amount: float | None = None, currency: str = "NGN", notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(notes)
    return _reg_insert("travel_trips", _stamp_new({
        "title": title, "destination": destination, "starts_at": starts_at, "ends_at": ends_at,
        "budget_amount": budget_amount, "currency": currency, "status": "planning", "notes": notes}))


def list_trips(status: str = "", limit: int = 50) -> list[dict[str, Any]]:
    return _reg_list("travel_trips", where="status=?" if status else "", params=(status,) if status else ())


def update_trip(tid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("travel_trips", tid, fields)
def delete_trip(tid: str) -> bool: return _reg_delete("travel_trips", tid)


# Business: leads, suppliers, content, inventory, decisions
def add_lead(name: str, organization: str = "", email: str = "", stage: str = "new",
             value: float | None = None, currency: str = "NGN", source: str = "",
             last_contact_at: str | None = None, next_followup_at: str | None = None,
             notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(notes)
    return _reg_insert("leads", _stamp_new({
        "name": name, "organization": organization, "email": email, "stage": stage,
        "value": value, "currency": currency, "source": source,
        "last_contact_at": last_contact_at, "next_followup_at": next_followup_at, "notes": notes}))


def list_leads(stage: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("leads", where="stage=?" if stage else "", params=(stage,) if stage else ())


def get_lead(lid: str) -> dict[str, Any] | None: return _reg_get("leads", lid)
def update_lead(lid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("leads", lid, fields)
def delete_lead(lid: str) -> bool: return _reg_delete("leads", lid)


def add_supplier(name: str, contact: str = "", category: str = "", rating: int | None = None,
                 notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(notes)
    return _reg_insert("suppliers", _stamp_new({
        "name": name, "contact": contact, "category": category, "rating": rating, "notes": notes}))


def list_suppliers(limit: int = 100) -> list[dict[str, Any]]: return _reg_list("suppliers", limit=limit)
def update_supplier(sid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("suppliers", sid, fields)
def delete_supplier(sid: str) -> bool: return _reg_delete("suppliers", sid)


def add_content_item(title: str, kind: str = "post", brand_id: str | None = None, stage: str = "idea",
                     publish_at: str | None = None, notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(notes)
    return _reg_insert("content_items", _stamp_new({
        "title": title, "kind": kind, "brand_id": brand_id, "stage": stage,
        "publish_at": publish_at, "notes": notes}))


def list_content_items(stage: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("content_items", where="stage=?" if stage else "", params=(stage,) if stage else ())


def update_content_item(cid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("content_items", cid, fields)
def delete_content_item(cid: str) -> bool: return _reg_delete("content_items", cid)


def add_inventory_item(name: str, kind: str = "app", notes: str = "", review_due_at: str | None = None) -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(notes)
    return _reg_insert("inventory_items", _stamp_new({
        "name": name, "kind": kind, "notes": notes, "review_due_at": review_due_at}))


def list_inventory_items(limit: int = 200) -> list[dict[str, Any]]: return _reg_list("inventory_items", limit=limit)
def update_inventory_item(iid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("inventory_items", iid, fields)
def delete_inventory_item(iid: str) -> bool: return _reg_delete("inventory_items", iid)


def add_decision_record(title: str, options_json: str, recommendation: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(recommendation)
    return _reg_insert("decision_records", _stamp_new({
        "title": title, "options": options_json, "recommendation": recommendation,
        "status": "open", "outcome": ""}))


def list_decision_records(limit: int = 50) -> list[dict[str, Any]]:
    return _reg_list("decision_records", limit=limit)


def update_decision_record(did: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("decision_records", did, fields)
def delete_decision_record(did: str) -> bool: return _reg_delete("decision_records", did)


# ---- Strategic Intelligence Institute (JSII) ----

def add_investigation(title: str, bureau: str = "investigative", subject_type: str = "topic",
                      subject_name: str = "", question: str = "", depth: str = "full",
                      impact: str = "standard", priority: int = 3,
                      investigator_role: str = "", conflict_of_interest: str = "",
                      deadline_at: str | None = None) -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(subject_name); _refuse_sensitive(question)
    _refuse_sensitive(conflict_of_interest)
    return _reg_insert("investigations", _stamp_new({
        "title": title, "bureau": bureau, "subject_type": subject_type,
        "subject_name": subject_name, "question": question, "depth": depth,
        "status": "assigned", "impact": impact, "priority": priority,
        "investigator_role": investigator_role, "verifier_role": "",
        "verification_verdict": "", "verification_notes": "", "confidence": "unknown",
        "conflict_of_interest": conflict_of_interest, "deadline_at": deadline_at,
        "findings_summary": "", "next_steps": ""}))


def list_investigations(status: str = "", bureau: str = "", limit: int = 200) -> list[dict[str, Any]]:
    clauses: list[str] = []; params: list[Any] = []
    if status: clauses.append("status=?"); params.append(status)
    if bureau: clauses.append("bureau=?"); params.append(bureau)
    return _reg_list("investigations", where=" AND ".join(clauses), params=tuple(params), limit=limit)


def get_investigation(iid: str) -> dict[str, Any] | None: return _reg_get("investigations", iid)
def update_investigation(iid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("investigations", iid, fields)
def delete_investigation(iid: str) -> bool: return _reg_delete("investigations", iid)


def add_evidence_item(investigation_id: str, claim: str, classification: str = "unverified",
                      stance: str = "contextual", source_name: str = "", source_url: str = "",
                      source_kind: str = "other", reliability: str = "unknown",
                      independent_group: str = "", excerpt: str = "",
                      event_at: str | None = None, captured_at: str | None = None,
                      notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(claim); _refuse_sensitive(excerpt); _refuse_sensitive(source_name)
    return _reg_insert("evidence_items", _stamp_new({
        "investigation_id": investigation_id, "claim": claim, "classification": classification,
        "stance": stance, "source_name": source_name, "source_url": source_url,
        "source_kind": source_kind, "reliability": reliability,
        "independent_group": independent_group, "excerpt": excerpt,
        "event_at": event_at, "captured_at": captured_at or utc_iso(), "notes": notes}))


def list_evidence(investigation_id: str = "", limit: int = 300) -> list[dict[str, Any]]:
    return _reg_list("evidence_items", order="captured_at DESC",
                     where="investigation_id=?" if investigation_id else "",
                     params=(investigation_id,) if investigation_id else (), limit=limit)


def get_evidence_item(eid: str) -> dict[str, Any] | None: return _reg_get("evidence_items", eid)
def update_evidence_item(eid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("evidence_items", eid, fields)
def delete_evidence_item(eid: str) -> bool: return _reg_delete("evidence_items", eid)


def add_intel_source(name: str, kind: str = "other", url: str = "", reliability_notes: str = "",
                     independence_group: str = "", confidential: bool = False,
                     handling_notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(reliability_notes); _refuse_sensitive(handling_notes)
    return _reg_insert("intel_sources", _stamp_new({
        "name": name, "kind": kind, "url": url, "reliability_notes": reliability_notes,
        "independence_group": independence_group, "confidential": 1 if confidential else 0,
        "handling_notes": handling_notes, "last_used_at": None}))


def list_intel_sources(kind: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("intel_sources", where="kind=?" if kind else "",
                     params=(kind,) if kind else (), limit=limit)


def get_intel_source(sid: str) -> dict[str, Any] | None: return _reg_get("intel_sources", sid)
def update_intel_source(sid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("intel_sources", sid, fields)
def delete_intel_source(sid: str) -> bool: return _reg_delete("intel_sources", sid)


def add_intel_product(title: str, product_type: str = "investigative_dossier",
                      investigation_id: str | None = None, confidence: str = "unknown",
                      summary: str = "", body_path: str = "",
                      conflict_of_interest: str = "") -> dict[str, Any]:
    _refuse_sensitive(title); _refuse_sensitive(summary); _refuse_sensitive(conflict_of_interest)
    return _reg_insert("intel_products", _stamp_new({
        "investigation_id": investigation_id, "product_type": product_type, "title": title,
        "status": "draft", "confidence": confidence, "summary": summary,
        "body_path": body_path, "conflict_of_interest": conflict_of_interest,
        "correction_history": "[]", "published_at": None}))


def list_intel_products(status: str = "", product_type: str = "", limit: int = 200) -> list[dict[str, Any]]:
    clauses: list[str] = []; params: list[Any] = []
    if status: clauses.append("status=?"); params.append(status)
    if product_type: clauses.append("product_type=?"); params.append(product_type)
    return _reg_list("intel_products", where=" AND ".join(clauses), params=tuple(params), limit=limit)


def get_intel_product(pid: str) -> dict[str, Any] | None: return _reg_get("intel_products", pid)
def update_intel_product(pid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("intel_products", pid, fields)
def delete_intel_product(pid: str) -> bool: return _reg_delete("intel_products", pid)


# ---- OMEGA (governance, safety plane, autonomous systems) ----

def get_safety_state() -> dict[str, Any]:
    """Singleton safety-plane state; defaults to normal on first use."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM safety_state WHERE id = 1").fetchone()
        if row is None:
            now = utc_iso()
            conn.execute(
                "INSERT INTO safety_state (id, mode, reason, updated_at) VALUES (1, 'normal', '', ?)", (now,))
            return {"id": 1, "mode": "normal", "reason": "", "updated_at": now}
        return rows_to_dicts([row])[0]


def set_safety_state(mode: str, reason: str = "") -> dict[str, Any]:
    with connect() as conn:
        conn.execute(
            "INSERT INTO safety_state (id, mode, reason, updated_at) VALUES (1, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET mode = excluded.mode, reason = excluded.reason, "
            "updated_at = excluded.updated_at", (mode, reason, utc_iso()))
    return get_safety_state()


def add_interlock(name: str, device: str = "", status: str = "untested", notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(device); _refuse_sensitive(notes)
    return _reg_insert("safety_interlocks", _stamp_new({
        "name": name, "device": device, "status": status, "tested_at": None, "notes": notes}))


def list_interlocks(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("safety_interlocks", limit=limit)


def get_interlock(iid: str) -> dict[str, Any] | None: return _reg_get("safety_interlocks", iid)


def update_interlock(iid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("safety_interlocks", iid, fields)


def add_robot(name: str, kind: str = "mobile", connection: str = "none",
              safety_boundary: str = "", telemetry_summary: str = "") -> dict[str, Any]:
    _refuse_sensitive(name); _refuse_sensitive(safety_boundary); _refuse_sensitive(telemetry_summary)
    return _reg_insert("robots", _stamp_new({
        "name": name, "kind": kind, "connection": connection, "status": "registered",
        "battery_pct": None, "safety_boundary": safety_boundary,
        "telemetry_summary": telemetry_summary, "last_telemetry_at": None}))


def list_robots(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("robots", limit=limit)


def get_robot(rid: str) -> dict[str, Any] | None: return _reg_get("robots", rid)


def update_robot(rid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("robots", rid, fields)


def add_robot_mission(robot_id: str, objective: str, steps_json: str = "[]",
                      safe_stop_criteria: str = "", return_to_base: bool = False) -> dict[str, Any]:
    _refuse_sensitive(objective); _refuse_sensitive(safe_stop_criteria)
    return _reg_insert("robot_missions", _stamp_new({
        "robot_id": robot_id, "objective": objective, "status": "planned",
        "steps_json": steps_json, "safe_stop_criteria": safe_stop_criteria,
        "return_to_base": 1 if return_to_base else 0}))


def list_robot_missions(status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    where = "status=?" if status else ""
    return _reg_list("robot_missions", where=where, params=(status,) if status else (), limit=limit)


def get_robot_mission(mid: str) -> dict[str, Any] | None: return _reg_get("robot_missions", mid)


def update_robot_mission(mid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("robot_missions", mid, fields)


def add_agent_conflict(division_a: str, division_b: str, topic: str, positions_json: str = "[]",
                       escalated: bool = False) -> dict[str, Any]:
    _refuse_sensitive(topic); _refuse_sensitive(division_a); _refuse_sensitive(division_b)
    return _reg_insert("agent_conflicts", _stamp_new({
        "division_a": division_a, "division_b": division_b, "topic": topic,
        "positions_json": positions_json, "resolution": "",
        "escalated": 1 if escalated else 0, "status": "open"}))


def list_agent_conflicts(status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    where = "status=?" if status else ""
    return _reg_list("agent_conflicts", where=where, params=(status,) if status else (), limit=limit)


def get_agent_conflict(cid: str) -> dict[str, Any] | None: return _reg_get("agent_conflicts", cid)


def update_agent_conflict(cid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("agent_conflicts", cid, fields)


def add_improvement_proposal(limitation: str, proposal: str, division: str = "") -> dict[str, Any]:
    _refuse_sensitive(limitation); _refuse_sensitive(proposal); _refuse_sensitive(division)
    return _reg_insert("improvement_proposals", _stamp_new({
        "limitation": limitation, "proposal": proposal, "division": division,
        "status": "proposed", "approval_ref": ""}))


def list_improvement_proposals(status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    where = "status=?" if status else ""
    return _reg_list("improvement_proposals", where=where, params=(status,) if status else (), limit=limit)


def get_improvement_proposal(pid: str) -> dict[str, Any] | None: return _reg_get("improvement_proposals", pid)


def update_improvement_proposal(pid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("improvement_proposals", pid, fields)


def add_watch_topic(topic: str, bureau: str = "foresight", why_it_matters: str = "",
                    early_warning_indicators: str = "", review_due_at: str | None = None,
                    notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(topic); _refuse_sensitive(why_it_matters); _refuse_sensitive(notes)
    return _reg_insert("intel_watch_topics", _stamp_new({
        "topic": topic, "bureau": bureau, "why_it_matters": why_it_matters,
        "early_warning_indicators": early_warning_indicators, "status": "monitoring",
        "review_due_at": review_due_at, "last_reviewed_at": None, "notes": notes}))


def list_watch_topics(status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("intel_watch_topics", where="status=?" if status else "",
                     params=(status,) if status else (), limit=limit)


def get_watch_topic(wid: str) -> dict[str, Any] | None: return _reg_get("intel_watch_topics", wid)
def update_watch_topic(wid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("intel_watch_topics", wid, fields)
def delete_watch_topic(wid: str) -> bool: return _reg_delete("intel_watch_topics", wid)


def add_advantage_position(area: str, subject: str, viewpoint: str = "", evidence_refs: str = "",
                           status: str = "developing", review_due_at: str | None = None,
                           notes: str = "") -> dict[str, Any]:
    _refuse_sensitive(subject); _refuse_sensitive(viewpoint); _refuse_sensitive(notes)
    return _reg_insert("advantage_positions", _stamp_new({
        "area": area, "subject": subject, "viewpoint": viewpoint, "evidence_refs": evidence_refs,
        "status": status, "review_due_at": review_due_at, "notes": notes}))


def list_advantage_positions(area: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("advantage_positions", where="area=?" if area else "",
                     params=(area,) if area else (), limit=limit)


def get_advantage_position(aid: str) -> dict[str, Any] | None: return _reg_get("advantage_positions", aid)
def update_advantage_position(aid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("advantage_positions", aid, fields)
def delete_advantage_position(aid: str) -> bool: return _reg_delete("advantage_positions", aid)


# ---- Prompt Library v2 + Billionaire 2027 (agent framework, wealth, life ops) ----

def add_agent_definition(key: str, name: str, mission: str = "", target_user: str = "",
                         expected_outcome: str = "", scope: str = "", limitations: str = "",
                         inputs_json: str = "{}", permissions_json: str = "{}",
                         output_structure_json: str = "[]", qa_json: str = "[]") -> dict[str, Any]:
    _refuse_sensitive(mission)
    existing = _reg_list("agent_definitions", where="key=?", params=(key,), limit=1)
    if existing:
        return existing[0]
    return _reg_insert("agent_definitions", _stamp_new({
        "key": key, "name": name, "mission": mission, "target_user": target_user,
        "expected_outcome": expected_outcome, "scope": scope, "limitations": limitations,
        "inputs_json": inputs_json, "permissions_json": permissions_json,
        "output_structure_json": output_structure_json, "qa_json": qa_json}))


def get_agent_definition(key: str) -> dict[str, Any] | None:
    rows = _reg_list("agent_definitions", where="key=?", params=(key,), limit=1)
    return rows[0] if rows else None


def list_agent_definitions(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("agent_definitions", order="key ASC", limit=limit)


def add_agent_evaluation(agent_key: str, scores_json: str, total: float, band: str,
                         security_override: bool = False, notes: str = "",
                         evaluator: str = "") -> dict[str, Any]:
    return _reg_insert("agent_evaluations", _stamp_new({
        "agent_key": agent_key, "scores_json": scores_json, "total": total, "band": band,
        "security_override": 1 if security_override else 0, "notes": notes,
        "evaluator": evaluator}))


def list_agent_evaluations(agent_key: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("agent_evaluations", where="agent_key=?" if agent_key else "",
                     params=(agent_key,) if agent_key else (), limit=limit)


def add_tech_evaluation(repo_name: str, repo_url: str = "", responsibility: str = "",
                        criteria_json: str = "{}", verdict: str = "candidate",
                        assessment: str = "") -> dict[str, Any]:
    existing = _reg_list("tech_evaluations", where="repo_name=?", params=(repo_name,), limit=1)
    if existing:
        return existing[0]
    return _reg_insert("tech_evaluations", _stamp_new({
        "repo_name": repo_name, "repo_url": repo_url, "responsibility": responsibility,
        "criteria_json": criteria_json, "verdict": verdict, "assessment": assessment}))


def list_tech_evaluations(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("tech_evaluations", order="repo_name ASC", limit=limit)


def add_pricing_analysis(name: str, inputs_json: str, results_json: str) -> dict[str, Any]:
    return _reg_insert("pricing_analyses", _stamp_new({
        "name": name, "inputs_json": inputs_json, "results_json": results_json}))


def get_pricing_analysis(pid: str) -> dict[str, Any] | None: return _reg_get("pricing_analyses", pid)
def list_pricing_analyses(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("pricing_analyses", limit=limit)


def add_job_application(role_title: str, company: str = "", source_url: str = "",
                        deadline_at: str | None = None, requirements_json: str = "{}",
                        notes: str = "") -> dict[str, Any]:
    return _reg_insert("job_applications", _stamp_new({
        "role_title": role_title, "company": company, "source_url": source_url,
        "status": "researching", "deadline_at": deadline_at,
        "requirements_json": requirements_json, "cv_match_json": "{}",
        "gaps_json": "[]", "notes": notes}))


def get_job_application(jid: str) -> dict[str, Any] | None: return _reg_get("job_applications", jid)
def list_job_applications(status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("job_applications", where="status=?" if status else "",
                     params=(status,) if status else (), limit=limit)
def update_job_application(jid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("job_applications", jid, fields)
def delete_job_application(jid: str) -> bool: return _reg_delete("job_applications", jid)


def add_household_item(name: str, category: str = "pantry", quantity: float = 1,
                       unit: str = "", expiry_at: str | None = None,
                       location: str = "") -> dict[str, Any]:
    return _reg_insert("household_items", _stamp_new({
        "name": name, "category": category, "quantity": quantity, "unit": unit,
        "expiry_at": expiry_at, "location": location}))


def list_household_items(category: str = "", limit: int = 300) -> list[dict[str, Any]]:
    return _reg_list("household_items", where="category=?" if category else "",
                     params=(category,) if category else (), limit=limit)
def get_household_item(hid: str) -> dict[str, Any] | None: return _reg_get("household_items", hid)
def update_household_item(hid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("household_items", hid, fields)
def delete_household_item(hid: str) -> bool: return _reg_delete("household_items", hid)


def add_meal_plan(name: str, household_size: int, days: int, meals_json: str,
                  shopping_json: str, estimated_cost: float | None,
                  allergy_flags_json: str) -> dict[str, Any]:
    return _reg_insert("meal_plans", _stamp_new({
        "name": name, "household_size": household_size, "days": days, "meals_json": meals_json,
        "shopping_json": shopping_json, "estimated_cost": estimated_cost,
        "allergy_flags_json": allergy_flags_json}))


def get_meal_plan(mid: str) -> dict[str, Any] | None: return _reg_get("meal_plans", mid)
def list_meal_plans(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("meal_plans", limit=limit)
def delete_meal_plan(mid: str) -> bool: return _reg_delete("meal_plans", mid)


def add_itinerary(trip_name: str, legs_json: str = "[]", stays_json: str = "[]",
                  costs_json: str = "[]", buffers_json: str = "[]",
                  checklist_json: str = "[]") -> dict[str, Any]:
    return _reg_insert("itineraries", _stamp_new({
        "trip_name": trip_name, "legs_json": legs_json, "stays_json": stays_json,
        "costs_json": costs_json, "buffers_json": buffers_json, "checklist_json": checklist_json}))


def get_itinerary(iid: str) -> dict[str, Any] | None: return _reg_get("itineraries", iid)
def list_itineraries(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("itineraries", limit=limit)
def update_itinerary(iid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("itineraries", iid, fields)
def delete_itinerary(iid: str) -> bool: return _reg_delete("itineraries", iid)


def add_meeting(title: str, meeting_at: str | None = None,
                attendees_json: str = "[]", source_kind: str = "notes",
                summary: str = "", brief_json: str = "{}") -> dict[str, Any]:
    return _reg_insert("meetings", _stamp_new({
        "title": title, "meeting_at": meeting_at, "attendees_json": attendees_json,
        "source_kind": source_kind, "summary": summary, "brief_json": brief_json}))


def get_meeting(mid: str) -> dict[str, Any] | None: return _reg_get("meetings", mid)
def list_meetings(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("meetings", limit=limit)
def delete_meeting(mid: str) -> bool: return _reg_delete("meetings", mid)


def add_meeting_action(meeting_id: str, action: str, owner: str = "",
                       deadline_hint: str = "", due_at: str | None = None,
                       priority: str = "normal", classification: str = "action") -> dict[str, Any]:
    return _reg_insert("meeting_actions", _stamp_new({
        "meeting_id": meeting_id, "action": action, "owner": owner,
        "deadline_hint": deadline_hint, "due_at": due_at, "priority": priority,
        "status": "open", "classification": classification}))


def list_meeting_actions(meeting_id: str = "", status: str = "", limit: int = 300) -> list[dict[str, Any]]:
    if meeting_id and status:
        return _reg_list("meeting_actions", where="meeting_id=? AND status=?",
                         params=(meeting_id, status), limit=limit)
    if meeting_id:
        return _reg_list("meeting_actions", where="meeting_id=?", params=(meeting_id,), limit=limit)
    if status:
        return _reg_list("meeting_actions", where="status=?", params=(status,), limit=limit)
    return _reg_list("meeting_actions", limit=limit)


def get_meeting_action(aid: str) -> dict[str, Any] | None: return _reg_get("meeting_actions", aid)
def update_meeting_action(aid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("meeting_actions", aid, fields)
def delete_meeting_action(aid: str) -> bool: return _reg_delete("meeting_actions", aid)


def add_wealth_opportunity(name: str, organisation: str = "", source_url: str = "",
                           country: str = "", industry: str = "",
                           opp_type: str = "commercial", amount_estimate: float | None = None,
                           amount_label: str = "unknown", deadline_at: str | None = None,
                           eligibility: str = "", gaps: str = "", effort_hours: float | None = None,
                           notes: str = "") -> dict[str, Any]:
    return _reg_insert("wealth_opportunities", _stamp_new({
        "name": name, "organisation": organisation, "source_url": source_url,
        "country": country, "industry": industry, "opp_type": opp_type,
        "amount_estimate": amount_estimate, "amount_label": amount_label,
        "deadline_at": deadline_at, "eligibility": eligibility, "gaps": gaps,
        "effort_hours": effort_hours, "status": "discovered", "stage": "",
        "scores_json": "{}", "total_score": None, "gates_json": "{}",
        "commercial_value_est": None, "value_label": "estimate", "notes": notes}))


def get_wealth_opportunity(wid: str) -> dict[str, Any] | None: return _reg_get("wealth_opportunities", wid)
def list_wealth_opportunities(status: str = "", opp_type: str = "", limit: int = 300) -> list[dict[str, Any]]:
    if status and opp_type:
        return _reg_list("wealth_opportunities", where="status=? AND opp_type=?",
                         params=(status, opp_type), order="total_score DESC, created_at DESC", limit=limit)
    if status:
        return _reg_list("wealth_opportunities", where="status=?", params=(status,),
                         order="total_score DESC, created_at DESC", limit=limit)
    if opp_type:
        return _reg_list("wealth_opportunities", where="opp_type=?", params=(opp_type,),
                         order="total_score DESC, created_at DESC", limit=limit)
    return _reg_list("wealth_opportunities", order="total_score DESC, created_at DESC", limit=limit)
def update_wealth_opportunity(wid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("wealth_opportunities", wid, fields)
def delete_wealth_opportunity(wid: str) -> bool: return _reg_delete("wealth_opportunities", wid)


def add_wealth_position(label: str, kind: str = "asset", amount: float = 0,
                        currency: str = "", verified: bool = False,
                        source_note: str = "", as_of: str | None = None) -> dict[str, Any]:
    return _reg_insert("wealth_positions", _stamp_new({
        "label": label, "kind": kind, "amount": amount, "currency": currency,
        "verified": 1 if verified else 0, "source_note": source_note, "as_of": as_of}))


def list_wealth_positions(limit: int = 300) -> list[dict[str, Any]]:
    return _reg_list("wealth_positions", limit=limit)
def get_wealth_position(pid: str) -> dict[str, Any] | None: return _reg_get("wealth_positions", pid)
def update_wealth_position(pid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("wealth_positions", pid, fields)
def delete_wealth_position(pid: str) -> bool: return _reg_delete("wealth_positions", pid)


def get_wealth_target() -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM wealth_target WHERE id=1").fetchone()
    return dict(row) if row else None


def set_wealth_target(amount: float | None, currency: str, target_date: str | None,
                      confirmed: bool) -> dict[str, Any]:
    with connect() as conn:
        conn.execute(
            """INSERT INTO wealth_target(id, amount, currency, target_date, confirmed, updated_at)
               VALUES (1, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET amount=excluded.amount,
                   currency=excluded.currency, target_date=excluded.target_date,
                   confirmed=excluded.confirmed, updated_at=excluded.updated_at""",
            (amount, currency, target_date, 1 if confirmed else 0, utc_iso()))
    return get_wealth_target() or {}


def add_commercialisation_assessment(project_name: str, what_exists: str = "",
                                     sellable_now: str = "", buyer: str = "",
                                     price_hypothesis: str = "",
                                     price_label: str = "estimate",
                                     delivery_route: str = "", resources_needed: str = "",
                                     first_customer_step: str = "",
                                     classification: str = "unassessed",
                                     priority: int = 3, notes: str = "") -> dict[str, Any]:
    return _reg_insert("commercialisation_assessments", _stamp_new({
        "project_name": project_name, "what_exists": what_exists, "sellable_now": sellable_now,
        "buyer": buyer, "price_hypothesis": price_hypothesis, "price_label": price_label,
        "delivery_route": delivery_route, "resources_needed": resources_needed,
        "first_customer_step": first_customer_step, "classification": classification,
        "priority": priority, "notes": notes}))


def get_commercialisation_assessment(cid: str) -> dict[str, Any] | None:
    return _reg_get("commercialisation_assessments", cid)
def list_commercialisation_assessments(limit: int = 200) -> list[dict[str, Any]]:
    return _reg_list("commercialisation_assessments", order="priority ASC, created_at DESC", limit=limit)
def update_commercialisation_assessment(cid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso(); return _reg_update("commercialisation_assessments", cid, fields)
def delete_commercialisation_assessment(cid: str) -> bool:
    return _reg_delete("commercialisation_assessments", cid)


# ---- Per-business money measurement (ITECH GROUPS NIGERIA, etc.) ----

def add_business_transaction(business_name: str, kind: str, amount: float,
                             currency: str = "", category: str = "",
                             counterparty: str = "", description: str = "",
                             txn_date: str | None = None,
                             reference: str = "") -> dict[str, Any]:
    _refuse_sensitive(description); _refuse_sensitive(reference)
    if kind not in ("income", "expense"):
        raise ValueError("kind must be 'income' or 'expense'.")
    return _reg_insert("business_transactions", _stamp_new({
        "business_name": business_name, "kind": kind, "amount": float(amount),
        "currency": currency, "category": category, "counterparty": counterparty,
        "description": description, "txn_date": txn_date, "reference": reference}))


def list_business_transactions(business_name: str = "", kind: str = "",
                               limit: int = 500) -> list[dict[str, Any]]:
    if business_name and kind:
        return _reg_list("business_transactions",
                         where="business_name=? AND kind=?",
                         params=(business_name, kind), limit=limit)
    if business_name:
        return _reg_list("business_transactions", where="business_name=?",
                         params=(business_name,), limit=limit)
    if kind:
        return _reg_list("business_transactions", where="kind=?",
                         params=(kind,), limit=limit)
    return _reg_list("business_transactions", limit=limit)


def get_business_transaction(tid: str) -> dict[str, Any] | None:
    return _reg_get("business_transactions", tid)
def update_business_transaction(tid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso()
    return _reg_update("business_transactions", tid, fields)
def delete_business_transaction(tid: str) -> bool:
    return _reg_delete("business_transactions", tid)


# ---- Mk II cognition: autonomy policies, deliberations, plans ----

def set_autonomy_policy(domain: str, level: int, notes: str = "") -> dict[str, Any]:
    level = max(0, min(3, int(level)))
    existing = _reg_list("autonomy_policies", where="domain=?", params=(domain,), limit=1)
    if existing:
        return _reg_update("autonomy_policies", existing[0]["id"],
                           {"level": level, "notes": notes, "updated_at": utc_iso()}) or {}
    return _reg_insert("autonomy_policies", _stamp_new({
        "domain": domain, "level": level, "notes": notes}))


def get_autonomy_policy(domain: str, default_level: int = 1) -> dict[str, Any]:
    rows = _reg_list("autonomy_policies", where="domain=?", params=(domain,), limit=1)
    if rows:
        return rows[0]
    return {"domain": domain, "level": default_level, "notes": "default (no policy set)"}


def list_autonomy_policies() -> list[dict[str, Any]]:
    return _reg_list("autonomy_policies", order="domain ASC", limit=200)


def add_deliberation(topic: str, lenses_json: str, consensus: str,
                     recommendation: str, dissent_json: str) -> dict[str, Any]:
    return _reg_insert("deliberation_records", _stamp_new({
        "topic": topic, "lenses_json": lenses_json, "consensus": consensus,
        "recommendation": recommendation, "dissent_json": dissent_json}))


def list_deliberations(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("deliberation_records", limit=limit)


def add_plan_record(goal: str, steps_json: str) -> dict[str, Any]:
    return _reg_insert("plan_records", _stamp_new({
        "goal": goal, "steps_json": steps_json, "status": "compiled",
        "results_json": "[]"}))


def get_plan_record(pid: str) -> dict[str, Any] | None:
    return _reg_get("plan_records", pid)


def update_plan_record(pid: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    fields["updated_at"] = utc_iso()
    return _reg_update("plan_records", pid, fields)


def list_plan_records(limit: int = 100) -> list[dict[str, Any]]:
    return _reg_list("plan_records", limit=limit)
