# JARVIS documentation — uploaded blueprint documents

Source blueprints Sir provided, filed here so they are part of the repo
documentation. Each entry notes where the blueprint is implemented.

| Document | Introduces | Implemented in |
| --- | --- | --- |
| [JARVIS_Strategic_Investigative_Intelligence.pdf](JARVIS_Strategic_Investigative_Intelligence.pdf) | The **Strategic Intelligence Institute (JSII)** — a permanent, first-class JARVIS division: six bureaus (Investigative; Policy & Governance; Economic & Financial; Corporate & Market; Geopolitical & Strategic Foresight; Strategic Advisory & Decision Science), an OSINT/investigations practice within lawful-access boundaries, a seven-class evidence protocol with source-independence counting and contradiction investigation, calibrated confidence, independent verification before publication, correction history, a 15-product intelligence catalogue, an early-warning watchlist, and the Personal Strategic Advantage Engine (§13) that converts intelligence into professional authority and legitimate commercial opportunities. | `intel.py` (engine), registers in `db.py` (`investigations`, `evidence_items`, `intel_sources`, `intel_products`, `intel_watch_topics`, `advantage_positions`), 23 tools in `tools.py`, `/api/intel/*` endpoints in `main.py`, Chief Intelligence Editor specialist, briefing + proactive integration, Mission Control Institute card. Tests: `tests/test_intel.py`. |

To make a filed document searchable inside JARVIS itself, copy it into an
approved folder (`JARVIS_APPROVED_DIRS`) and run the document indexer
(`index_documents` tool / Mission Control) — it then joins the FTS5 document
index like any other approved document. Sensitive-looking files are refused
by the indexer, as everywhere else.
