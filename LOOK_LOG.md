# LOOK LOG — template

Per `EXPLORATORY.md` §4, every inspection of collected data beyond
automated `status.py` output must be logged here.

This file is the **template** shipped with the repository. The
**active** log lives on each deployment host alongside the collected
data and is appended to whenever the operator inspects raw snapshots,
runs ad-hoc queries against `data/telemetry.db`, plots time series,
or discusses specific data values with collaborators (including LLMs).

Format: `YYYY-MM-DD | scope of inspection | reason`

Examples of what counts as a "look":

- Opening a raw snapshot file in any editor or viewer
- Running ad-hoc SQL against `data/telemetry.db`
- Plotting any time series from the data
- Discussing specific values with collaborators
- Sharing extracts with another LLM or external service

---

| Date | Scope | Reason |
|------|-------|--------|
| 2026-06-21 | Deployment setup verification (status.py only — no raw inspection) | Confirming collector is running |
