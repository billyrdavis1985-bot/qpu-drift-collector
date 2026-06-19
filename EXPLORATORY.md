# EXPLORATORY DATA DECLARATION

**Project:** QPU Drift Collector
**Status:** Exploratory infrastructure — NO hypotheses attached
**Declared:** _fill in deployment date_
**Operator:** Billy R. Davis Jr. — Hudson Forge Technologies / IRMB Program

---

## §1. Declaration

This collector gathers IBM Quantum backend calibration telemetry
(per-qubit T1, T2, readout error, frequency; per-gate error and length;
calibration timestamps) on an ongoing observational basis.

It is collected as exploratory infrastructure only, because
calendar-time observational data **cannot be backfilled**. The decision
to collect is justified by data-loss logic, not by an active hypothesis.

## §2. No hypotheses are registered against this data

No confirmatory analysis exists. No pre-registered endpoints exist.
No statistical tests have been declared.

## §3. Confirmatory analysis requires prior pre-registration

No confirmatory analysis may be performed on this data without a
pre-registration filed **BEFORE** the analysis is designed against the
data. Any pre-registration must:

1. Declare the date range of data already inspected (see §4 — LOOK_LOG).
2. Restrict confirmatory endpoints to data collected **after** the
   pre-registration timestamp, **or** declare an explicit
   exploratory/confirmatory data split methodology in advance.
3. State sample-size, primary endpoint, analysis plan, and stopping
   rule before any test statistic is computed.

Exploratory analysis on already-inspected data is permitted at any time
**provided it is labeled as exploratory** in any subsequent
communication, publication, or pre-registration.

## §4. Look discipline (LOOK_LOG.md)

Any time the operator inspects this data beyond automated
`status.py` health-check output, a line is added to `LOOK_LOG.md`
recording date, scope of inspection, and reason. This includes:

- Opening any raw snapshot file
- Running ad-hoc queries against `data/telemetry.db`
- Plotting any time series from the data
- Discussing specific values from the data with collaborators

This is the firewall. It exists so that if a confirmatory analysis is
later proposed, the operator can honestly answer "what have I already
looked at?" — a question post-hoc analyses notoriously cannot answer.

## §5. Data scope

- **Source:** IBM Quantum backends listed in `config.yaml`.
- **Frequency:** Single poll per hour (systemd timer).
- **Storage:** Raw snapshots are append-only and immutable. The SQLite
  DB is disposable and reconstructible from raw at any time.
- **Retention:** Indefinite. Raw snapshots are the irreplaceable asset.

## §6. Amendment

This declaration may be amended only by appending a dated note. The
original declaration text must remain unchanged. Any pre-registration
filed against this data must reference the most recent amendment.

---

*Romans 8:28 — Full Force Eternal.*
