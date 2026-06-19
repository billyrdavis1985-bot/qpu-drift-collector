# QPU Drift Collector


https://github.com/user-attachments/assets/9e81906f-0162-4f6e-b3a4-da550cfa931d



A single-poll IBM Quantum calibration telemetry collector built for
multi-year observational research on hardware drift. Designed to run
hourly via systemd timer on a Linux host, producing append-only raw
snapshots of backend properties for later analysis.

This is observational infrastructure, not an analysis layer. The
operating principle is that **calendar-time observational data cannot
be backfilled** — if your collector isn't running today, today's
calibration state is gone forever. Everything in this repository is
designed around that one constraint.

**Hudson Forge Technologies / IRMB Program — Billy R. Davis Jr.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

---

## What this is

A 200-line Python script (`collector.py`), a 200-line SQLite replay
layer (`parser.py`), a small health-check (`status.py`), two systemd
unit files, and a governance document that prevents you from running
confirmatory statistics on data you've already inspected.

It runs once per hour, polls IBM's `backend.properties()` for a
configurable list of devices, writes the verbatim JSON payload to disk
*before* doing anything else, and POSTs to a healthchecks.io-compatible
URL on success or failure so silent collection failure is impossible.

## What this isn't

- **Not an analysis tool.** Collection and analysis are different
  jobs with opposite reliability requirements. The collector exists
  to produce trustworthy raw data. What you do with that data is up
  to you, downstream, under whatever pre-registration discipline
  fits your research program.
- **Not a notebook.** Notebooks are ephemeral; this is persistent
  infrastructure that must survive your hardware, your OS, your IDE,
  and your habits for years.
- **Not a one-off.** Multi-year data only exists if you start now and
  never stop. The dead-man's switch ensures you notice if you stop.

## Design principles

Four invariants. Each one maps to a specific failure mode that has
killed long-running observational projects.

| Invariant | Failure mode it prevents |
|-----------|-------------------------|
| **Raw-first storage.** Verbatim API payload written to disk before any parsing. | A schema change upstream silently corrupts your historical record. |
| **Append-only snapshots.** Stored payloads are never modified or deleted. | You "fix" old data and lose the ability to verify what the API actually returned. |
| **Dedup on calibration timestamp.** Identical calibrations log a heartbeat but don't re-store. | Hourly polling produces 24x redundant copies per calibration, wasting disk and confusing parsers. |
| **Dead-man's switch.** Status file + POST to external monitor every run. Failure POSTs to `<url>/fail`. | The collector dies and you don't notice for three months. |

A fifth principle, separate from the technical invariants:

**Governance firewall.** The repository ships with `EXPLORATORY.md`,
which declares that no confirmatory analysis may be performed on this
data without a pre-registration filed *before* the analysis is
designed against the data. `LOOK_LOG.md` records every inspection of
the data, so a future pre-registration can honestly answer "what have
I already looked at?" — a question post-hoc analyses notoriously
cannot answer.

This isn't paperwork. It's the difference between exploratory data
analysis and p-hacked confirmation dressed up as discovery.

## Repository layout

```
qpu-drift-collector/
├── collector.py             # Single-poll collector — run hourly
├── parser.py                # Idempotent SQLite replay from raw/
├── status.py                # Health check (exits nonzero if stale)
├── test_pipeline.py         # End-to-end test with synthetic payloads
├── config.example.yaml      # Copy to config.yaml and fill in
├── requirements.txt         # qiskit-ibm-runtime, pyyaml, requests
├── setup.sh                 # One-step bootstrap script
├── EXPLORATORY.md           # Governance firewall declaration
├── LOOK_LOG.md              # Inspection log template
├── CITATION.cff             # Academic citation metadata
├── CONTRIBUTING.md          # Scope of accepted contributions
├── LICENSE                  # MIT
├── README.md                # This file
└── deploy/
    ├── qpu-collector.service   # systemd service unit (Type=oneshot)
    └── qpu-collector.timer     # systemd timer (hourly + jitter)
```
## Prerequisites for reproduction

Before you start, you need:
- Python 3.10+ on PATH (Windows users: install from python.org, NOT
  Microsoft Store, and check "Add Python to PATH" during install)
- An IBM Quantum account at https://quantum.ibm.com (free signup)
- An IBM Cloud API key from https://cloud.ibm.com/iam/apikeys
  (44 characters; save when shown — IBM only displays it once)
- Linux/macOS shell (Windows users: use WSL2 or PowerShell with
  command adaptations noted inline)
- For production deployment: a Linux host with systemd and sudo
- For dead-man's switch: a healthchecks.io account (free, ~2 min)

Realistic time to working production deployment: 4-6 hours including
verification wait gates.

## Quickstart (local validation)

Requires Python 3.10+ and an IBM Quantum account with an IBM Cloud
API key.

```bash
git clone https://github.com/billyrdavis1985-bot/qpu-drift-collector.git
cd qpu-drift-collector
./setup.sh                              # creates .venv, installs deps, scaffolds config.yaml
source .venv/bin/activate
export IBM_QUANTUM_TOKEN="<your-44-char-IBM-Cloud-API-key>"

# 1. Validate the pipeline with synthetic payloads (no IBM credentials needed)
python test_pipeline.py                 # must end with: ALL TESTS PASSED

# 2. Verify your backend names against your real account
python -c "import os; from qiskit_ibm_runtime import QiskitRuntimeService; \
  print([b.name for b in QiskitRuntimeService( \
    channel='ibm_quantum_platform', \
    token=os.environ['IBM_QUANTUM_TOKEN']).backends()])"

# 3. Edit config.yaml — set the backends: list and (recommended) ping_url
$EDITOR config.yaml

# 4. Connectivity check (no writes to disk)
python collector.py --dry-run

# 5. First real poll
python collector.py
python parser.py
python status.py
```

If step 5's `status.py` shows both backends with `action=stored`, zero
errors, and matching raw / DB inventory counts, the collector works
on your machine. Move on to production deployment.

## Production deployment

Reference platform: Raspberry Pi 5 (8GB) with Raspberry Pi OS Trixie
(Debian 13). Should work on any systemd-based Linux with Python 3.10+
(Ubuntu 22.04+, Debian 12+, Fedora 38+, etc.).

```bash
# 1. Copy the package to /opt/ (root-owned, read-only for the service user)
sudo cp -r . /opt/qpu-drift-collector
cd /opt/qpu-drift-collector

# 2. Create a dedicated unprivileged system user
sudo useradd -r -s /usr/sbin/nologin -d /nonexistent \
    -c "QPU Drift Collector" qpucollector

# 3. Create the venv inside /opt/ and install dependencies
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt

# 4. Data directory owned by the service user (so it can write snapshots)
sudo mkdir -p data
sudo chown -R qpucollector:qpucollector data

# 5. Token in /etc/, root-owned, mode 600
sudo tee /etc/qpu-collector.env > /dev/null <<EOF
IBM_QUANTUM_TOKEN=<your-44-char-IBM-Cloud-API-key>
EOF
sudo chmod 600 /etc/qpu-collector.env

# 6. Point the systemd ExecStart at the venv Python
sudo sed -i 's|ExecStart=/usr/bin/python3|ExecStart=/opt/qpu-drift-collector/.venv/bin/python|' \
    /opt/qpu-drift-collector/deploy/qpu-collector.service

# 7. Install the systemd units and enable the timer
sudo cp deploy/qpu-collector.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now qpu-collector.timer

# 8. Trigger a one-shot run to verify the wiring
sudo systemctl start qpu-collector.service
sudo systemctl status qpu-collector.service --no-pager
sudo journalctl -u qpu-collector.service --no-pager | tail -20

# 9. Confirm the timer is armed
sudo systemctl list-timers qpu-collector.timer --no-pager
```

## Dead-man's switch (do not skip)

1. Create a free check at <https://healthchecks.io> (the free tier
   supports 20 checks; you'll use one). Set **Period: 1h** and
   **Grace time: 2h**. Add your email as a notification channel.
2. Copy the check's ping URL into `config.yaml` as `ping_url`.
3. Run `python collector.py` once and confirm the check shows a
   received ping on the healthchecks dashboard.

**Verify the alert path actually works** — this is the only test
that proves silent failure is impossible:

```bash
curl https://hc-ping.com/<your-uuid>/fail   # simulate failure
# Wait ~1 minute, confirm "DOWN" email arrived
curl https://hc-ping.com/<your-uuid>        # clear the alert
```

An untested alert is decoration.

## 48-hour verification checklist

The collector working *right now* doesn't mean the collector works
*in steady state*. Five gates over the first two days:

- [ ] After ~2 hours: `journalctl -u qpu-collector` shows at least
      one `dedup_skip` between calibrations (proves dedup logic works)
- [ ] Within ~24 hours: a second `stored` snapshot per backend
      appears when IBM recalibrates
- [ ] Schema hash stable across the first several snapshots per
      backend (`grep -h schema_hash data/raw/<backend>/*.json`)
- [ ] **Stop-test:** `sudo systemctl stop qpu-collector.timer`,
      wait ~3 hours, confirm the "DOWN" email arrives, then
      `sudo systemctl start qpu-collector.timer` to resume
- [ ] Weekly off-host backup of `data/raw/` scheduled and verified
      (rsync from another machine; raw snapshots are irreplaceable)

## Operations notes

**Schema drift.** If `schema_hash` changes for a backend between
snapshots, IBM changed the payload shape. Raw data is unaffected.
Update the extractors in `parser.py` and run `python parser.py
--rebuild`. The `_meta.schema_hash` field in every snapshot is
specifically designed to make this debuggable.

**Disk usage.** Roughly 0.5–2 MB per snapshot for ~150-qubit Heron-
family devices. At 1–2 calibrations per backend per day, expect
1–4 GB/year for two backends. Run `du -sh data/raw` monthly.

**Backups.** `data/raw/` is irreplaceable; `telemetry.db` and the
state file are reconstructible from raw at any time. rsync `data/raw/`
off-host weekly. On a Raspberry Pi with flash storage, this is
mandatory, not optional.

**Adding backends.** Append to `config.yaml`. The collector picks up
the new backend on the next firing. No restart needed.

**Look discipline.** Any inspection of the data beyond `status.py`
output gets a line in `LOOK_LOG.md` per `EXPLORATORY.md` §4.

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| `AccountNotFoundError` on `ibm_quantum_platform` | IBM migrated channels in 2024–25. Check your account's current channel name. |
| `Provided API key could not be found` (400) | Token rejected. Verify length is 44 characters and key is active at <https://cloud.ibm.com/iam/apikeys>. |
| `No backend matches the criteria` | Backend in `config.yaml` isn't in your account's accessible list. Re-run the verification command from quickstart. |
| systemd service won't start | `ExecStart` python path wrong. Run `which python3` on the host and adjust the service file accordingly. |
| `dedup_skip` on every run for >24h | Expected if backend hasn't recalibrated. IBM cadence varies by device. |
| `SCHEMA_DRIFT` warning in logs | IBM changed payload shape. Update parser extractors. Raw data is intact. |

## Citation

If you use this collector in published research, please cite via the
`CITATION.cff` metadata or:

> Davis, B. R. Jr. (2026). *QPU Drift Collector* (v1.0.0). Hudson
> Forge Technologies / IRMB Program.
> <https://github.com/billyrdavis1985-bot/qpu-drift-collector>

## License

MIT. See [LICENSE](LICENSE).

---

*Romans 8:28 — Full Force Eternal.*
