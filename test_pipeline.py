#!/usr/bin/env python3
"""
End-to-end pipeline test using synthetic IBM-shaped payloads.

Validates:
  - Raw-first write & atomic file semantics
  - Dedup on identical calibration timestamp (no duplicate snapshot)
  - Append-only invariant (existing snapshot not overwritten)
  - Drift recovery: parser surfaces a simulated T1 drop across snapshots
  - Parser idempotency: re-running on the same raw produces same DB
  - Status report and stale-detection

Requires no IBM credentials. Run before deployment to confirm the
host environment runs the pipeline correctly.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

ROOT = Path(__file__).parent
TEST_DATA = ROOT / "_test_data"


def make_payload(t1_us: float, t2_us: float, readout_err: float,
                 freq_ghz: float, ts: str, n_qubits: int = 4) -> dict:
    """Build a synthetic IBM-shaped backend properties payload."""
    qubits = []
    for _ in range(n_qubits):
        qubits.append([
            {"name": "T1", "unit": "us", "value": t1_us, "date": ts},
            {"name": "T2", "unit": "us", "value": t2_us, "date": ts},
            {"name": "readout_error", "unit": "", "value": readout_err, "date": ts},
            {"name": "frequency", "unit": "GHz", "value": freq_ghz, "date": ts},
        ])
    gates = [
        {"name": "sx", "qubits": [0], "parameters": [
            {"name": "gate_error", "unit": "", "value": 2.5e-4},
            {"name": "gate_length", "unit": "ns", "value": 35.5},
        ]},
        {"name": "cx", "qubits": [0, 1], "parameters": [
            {"name": "gate_error", "unit": "", "value": 7.8e-3},
            {"name": "gate_length", "unit": "ns", "value": 320.0},
        ]},
    ]
    return {
        "backend_name": "test_backend",
        "last_update_date": ts,
        "qubits": qubits,
        "gates": gates,
    }


def make_mock_service(payload: dict):
    """Build a MagicMock that quacks like QiskitRuntimeService for one backend."""
    backend = MagicMock()
    backend.properties.return_value = payload
    service = MagicMock()
    service.backend.return_value = backend
    return service


def fail(msg: str) -> None:
    print(f"\n[FAIL] {msg}")
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"  [OK] {msg}")


def setup_test_env() -> Path:
    if TEST_DATA.exists():
        shutil.rmtree(TEST_DATA)
    TEST_DATA.mkdir()

    cfg = {
        "backends": ["test_backend"],
        "data_dir": str(TEST_DATA / "data"),
        "state_file": str(TEST_DATA / "data" / "state.json"),
        "status_file": str(TEST_DATA / "data" / "status.json"),
        "ibm_channel": "ibm_quantum_platform",
        "ibm_instance": None,
        "ping_url": None,
    }
    cfg_path = TEST_DATA / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    return cfg_path


def run_collector_with_payload(cfg_path: Path, payload: dict) -> int:
    """Invoke collector.main() with a mocked QiskitRuntimeService."""
    sys.path.insert(0, str(ROOT))
    if "collector" in sys.modules:
        del sys.modules["collector"]
    import collector  # type: ignore

    service = make_mock_service(payload)
    fake_module = MagicMock()
    fake_module.QiskitRuntimeService = MagicMock(return_value=service)

    with patch.dict(sys.modules, {"qiskit_ibm_runtime": fake_module}):
        # Also patch the local import inside collector.main()
        with patch.object(collector, "QiskitRuntimeService",
                          fake_module.QiskitRuntimeService, create=True):
            rc = collector.main(["--config", str(cfg_path)])
    return rc


def main() -> int:
    print("=" * 60)
    print("QPU Drift Collector — pipeline test")
    print("=" * 60)

    cfg_path = setup_test_env()
    cfg = yaml.safe_load(cfg_path.read_text())
    data_dir = Path(cfg["data_dir"])
    raw_dir = data_dir / "raw" / "test_backend"

    # ---------- Test 1: first poll stores snapshot ------------------------
    print("\n[1] First poll — stores snapshot at T1=120us")
    ts1 = "2026-06-15T10:00:00+00:00"
    payload1 = make_payload(t1_us=120.0, t2_us=85.0, readout_err=0.012,
                             freq_ghz=5.123, ts=ts1)
    rc = run_collector_with_payload(cfg_path, payload1)
    if rc != 0:
        fail(f"collector exit code {rc} on first poll")

    snapshots = list(raw_dir.glob("*.json"))
    if len(snapshots) != 1:
        fail(f"expected 1 raw snapshot, got {len(snapshots)}")
    ok(f"snapshot written: {snapshots[0].name}")

    status = json.loads(Path(cfg["status_file"]).read_text())
    if status["backends"]["test_backend"]["action"] != "stored":
        fail(f"expected action=stored, got {status['backends']['test_backend']['action']}")
    ok("status reports action=stored")

    # ---------- Test 2: dedup on identical timestamp ----------------------
    print("\n[2] Re-poll same calibration — should dedup, not re-store")
    rc = run_collector_with_payload(cfg_path, payload1)
    if rc != 0:
        fail(f"collector exit code {rc} on dedup poll")

    snapshots_after = list(raw_dir.glob("*.json"))
    if len(snapshots_after) != 1:
        fail(f"dedup failed: now {len(snapshots_after)} snapshots")
    ok("dedup safe: still 1 snapshot")

    status = json.loads(Path(cfg["status_file"]).read_text())
    if status["backends"]["test_backend"]["action"] != "dedup_skip":
        fail(f"expected action=dedup_skip, got {status['backends']['test_backend']['action']}")
    ok("status reports action=dedup_skip")

    # ---------- Test 3: new calibration with T1 drift ---------------------
    print("\n[3] New calibration with T1 drop 120→95us — must store snapshot")
    ts2 = "2026-06-15T16:00:00+00:00"
    payload2 = make_payload(t1_us=95.0, t2_us=78.0, readout_err=0.014,
                             freq_ghz=5.123, ts=ts2)
    rc = run_collector_with_payload(cfg_path, payload2)
    if rc != 0:
        fail(f"collector exit code {rc} on drift poll")

    snapshots_after = list(raw_dir.glob("*.json"))
    if len(snapshots_after) != 2:
        fail(f"expected 2 snapshots after drift, got {len(snapshots_after)}")
    ok("2 snapshots on disk")

    # ---------- Test 4: parser builds DB ---------------------------------
    print("\n[4] Parser builds SQLite DB from raw")
    result = subprocess.run(
        [sys.executable, str(ROOT / "parser.py"), "--config", str(cfg_path)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        fail(f"parser failed: {result.stderr}")
    if "inserted=2" not in result.stdout:
        fail(f"expected inserted=2, got: {result.stdout}")
    ok("parser inserted 2 snapshots")

    # ---------- Test 5: drift recovery in DB -----------------------------
    print("\n[5] Verify drift recovered from DB")
    db_path = data_dir / "telemetry.db"
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT calibration_ts, AVG(t1_us) FROM qubit_properties "
        "GROUP BY calibration_ts ORDER BY calibration_ts"
    ).fetchall()
    conn.close()

    if len(rows) != 2:
        fail(f"expected 2 calibration groups, got {len(rows)}")
    t1_early, t1_late = rows[0][1], rows[1][1]
    if not (119 < t1_early < 121 and 94 < t1_late < 96):
        fail(f"drift not recovered correctly: early={t1_early} late={t1_late}")
    ok(f"drift recovered: T1 {t1_early:.1f}µs → {t1_late:.1f}µs")

    # ---------- Test 6: parser idempotency -------------------------------
    print("\n[6] Re-run parser — must be idempotent")
    result = subprocess.run(
        [sys.executable, str(ROOT / "parser.py"), "--config", str(cfg_path)],
        capture_output=True, text=True,
    )
    if "inserted=0" not in result.stdout or "skipped=2" not in result.stdout:
        fail(f"parser not idempotent: {result.stdout}")
    ok("parser idempotent (inserted=0 skipped=2)")

    # ---------- Test 7: status reports fresh -----------------------------
    print("\n[7] status.py reports fresh")
    result = subprocess.run(
        [sys.executable, str(ROOT / "status.py"),
         "--config", str(cfg_path), "--max-age-hours", "24"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        fail(f"status reported stale or broken: rc={result.returncode}\n{result.stdout}")
    ok("status fresh")

    # ---------- Test 8: stale detection ----------------------------------
    print("\n[8] Force stale by rewriting status timestamp — must exit 1")
    status_path = Path(cfg["status_file"])
    s = json.loads(status_path.read_text())
    s["run_finished_at"] = (
        dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=10)
    ).isoformat()
    status_path.write_text(json.dumps(s))

    result = subprocess.run(
        [sys.executable, str(ROOT / "status.py"),
         "--config", str(cfg_path), "--max-age-hours", "3"],
        capture_output=True, text=True,
    )
    if result.returncode != 1:
        fail(f"expected exit=1 on stale, got {result.returncode}\n{result.stdout}")
    ok("stale detected, exit=1")

    # ---------- Test 9: append-only invariant ----------------------------
    print("\n[9] Append-only invariant — re-poll first calibration, must not overwrite")
    original_content = snapshots[0].read_text()
    original_mtime = snapshots[0].stat().st_mtime
    rc = run_collector_with_payload(cfg_path, payload1)
    if rc != 0:
        fail(f"collector failed on re-poll: {rc}")
    if snapshots[0].read_text() != original_content:
        fail("snapshot content changed — append-only violated")
    ok("snapshot content unchanged")

    # ---------- cleanup --------------------------------------------------
    shutil.rmtree(TEST_DATA)
    print("\n" + "=" * 60)
    print("ALL TESTS PASSED")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
