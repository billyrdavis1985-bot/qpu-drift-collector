#!/usr/bin/env python3
"""
QPU Drift Collector — single-poll calibration telemetry collector.

Design principles (see EXPLORATORY.md):
  1. Raw-first: the verbatim API payload is written to disk BEFORE any
     parsing. Schema changes break the parser, never the data.
  2. Append-only: raw snapshots are never modified or deleted.
  3. Dedup on calibration timestamp: we sample IBM's refresh rate, so
     identical calibrations are logged (heartbeat) but not re-stored.
  4. Dead-man's switch: every run updates a status file; optional POST
     to a healthchecks.io-style URL on success and /fail on error, so
     silent failure is loud.

Run via cron/systemd timer (hourly). One poll per invocation, no loop.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import sys
import traceback
from pathlib import Path
from typing import Any

import yaml

try:
    import requests  # only used for the optional dead-man's switch ping
except ImportError:
    requests = None  # type: ignore


COLLECTOR_VERSION = "1.0.0"


# ---------- I/O helpers ----------------------------------------------------

def setup_logging(data_dir: Path) -> logging.Logger:
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / "collector.log"
    logger = logging.getLogger("qpu_collector")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fh = logging.FileHandler(log_path)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(sh)
    return logger


def load_config(path: Path) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def _atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2, default=str)
    tmp.replace(path)  # atomic on POSIX


def load_state(state_path: Path) -> dict:
    if not state_path.exists():
        return {}
    with open(state_path) as f:
        return json.load(f)


# ---------- Schema hash ---------------------------------------------------

def schema_hash(payload: dict) -> str:
    """Hash the *structure* of the payload (keys at every level), not values.

    If this hash changes across snapshots for the same backend, IBM's
    payload shape changed. Raw data is unaffected — parser may need an
    update. The hash is short (16 hex chars) for human comparison.
    """
    def structure(obj):
        if isinstance(obj, dict):
            return {k: structure(v) for k, v in sorted(obj.items())}
        if isinstance(obj, list):
            return [structure(obj[0])] if obj else []
        return type(obj).__name__

    s = json.dumps(structure(payload), sort_keys=True)
    return hashlib.sha256(s.encode()).hexdigest()[:16]


# ---------- Backend properties handling -----------------------------------

def extract_calibration_ts(properties: dict) -> str:
    """Return calibration timestamp as ISO 8601 string.

    IBM exposes this as `last_update_date` on backend properties; field
    has been stable for years. If it ever moves, `schema_hash` will flag
    the change before dedup logic can silently corrupt.
    """
    ts = properties.get("last_update_date")
    if ts is None:
        raise KeyError("last_update_date missing from properties payload")
    if hasattr(ts, "isoformat"):
        return ts.isoformat()
    return str(ts)


def serialize_properties(props: Any) -> dict:
    """qiskit BackendProperties → JSON-serializable dict."""
    if isinstance(props, dict):
        return props
    if hasattr(props, "to_dict"):
        return props.to_dict()
    raise TypeError(f"Cannot serialize backend properties: {type(props)!r}")


def write_raw_snapshot(raw_dir: Path, backend_name: str, calibration_ts: str,
                       payload: dict, fetched_at: str, schema: str) -> Path:
    """Write verbatim API payload to disk. Append-only — never overwrites.

    Path layout: data/raw/<backend>/<sanitized_calibration_ts>.json
    """
    backend_dir = raw_dir / backend_name
    backend_dir.mkdir(parents=True, exist_ok=True)

    safe_ts = calibration_ts.replace(":", "").replace("/", "-").replace(" ", "_")
    path = backend_dir / f"{safe_ts}.json"

    if path.exists():
        return path  # append-only invariant

    envelope = {
        "_meta": {
            "backend": backend_name,
            "calibration_ts": calibration_ts,
            "fetched_at": fetched_at,
            "schema_hash": schema,
            "collector_version": COLLECTOR_VERSION,
        },
        "properties": payload,
    }
    _atomic_write_json(path, envelope)
    return path


# ---------- Backend polling -----------------------------------------------

def poll_backend(service: Any, backend_name: str, logger: logging.Logger,
                 dry_run: bool) -> tuple[dict | None, str | None]:
    """Fetch properties for one backend. Returns (payload, ts) or raises."""
    backend = service.backend(backend_name)
    if dry_run:
        logger.info(f"{backend_name}: dry_run_ok (backend handle acquired)")
        return None, None
    props = backend.properties()
    if props is None:
        raise RuntimeError(f"{backend_name}: properties() returned None")
    payload = serialize_properties(props)
    ts = extract_calibration_ts(payload)
    return payload, ts


def ping(url: str | None, suffix: str = "") -> None:
    """POST to a healthchecks.io-style URL. Best-effort; never raises."""
    if not url or requests is None:
        return
    try:
        requests.post(url + suffix, timeout=10)
    except Exception:
        pass  # ping failure must not become a collector failure


# ---------- Main ----------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--dry-run", action="store_true",
                    help="Connectivity check only; do not write snapshots")
    args = ap.parse_args(argv)

    cfg = load_config(Path(args.config))
    data_dir = Path(cfg["data_dir"])
    logger = setup_logging(data_dir)

    state_path = Path(cfg["state_file"])
    status_path = Path(cfg["status_file"])
    raw_dir = data_dir / "raw"
    ping_url = cfg.get("ping_url")

    fetched_at = dt.datetime.now(dt.timezone.utc).isoformat()
    state = load_state(state_path)

    status: dict[str, Any] = {
        "run_started_at": fetched_at,
        "dry_run": args.dry_run,
        "collector_version": COLLECTOR_VERSION,
        "backends": {},
        "errors": [],
    }

    try:
        from qiskit_ibm_runtime import QiskitRuntimeService
    except ImportError as e:
        logger.error(f"qiskit-ibm-runtime not installed: {e}")
        status["errors"].append(f"import: {e}")
        status["run_finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        _atomic_write_json(status_path, status)
        ping(ping_url, "/fail")
        return 2

    try:
        kwargs: dict[str, Any] = {
            "channel": cfg.get("ibm_channel", "ibm_quantum_platform")
        }
        token = os.environ.get("IBM_QUANTUM_TOKEN")
        if token:
            kwargs["token"] = token
        if cfg.get("ibm_instance"):
            kwargs["instance"] = cfg["ibm_instance"]
        service = QiskitRuntimeService(**kwargs)
    except Exception as e:
        logger.error(f"auth failed: {e}")
        status["errors"].append(f"auth: {e}")
        status["run_finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        _atomic_write_json(status_path, status)
        ping(ping_url, "/fail")
        return 3

    had_error = False
    for backend_name in cfg["backends"]:
        b: dict[str, Any] = {
            "polled": False, "action": None, "calibration_ts": None,
            "schema_hash": None, "error": None,
        }
        try:
            payload, ts = poll_backend(service, backend_name, logger, args.dry_run)
            b["polled"] = True

            if args.dry_run:
                b["action"] = "dry_run_ok"
                status["backends"][backend_name] = b
                continue

            schema = schema_hash(payload)  # type: ignore[arg-type]
            b["calibration_ts"] = ts
            b["schema_hash"] = schema

            last = state.get(backend_name, {})
            if last.get("last_calibration_ts") == ts:
                logger.info(f"{backend_name}: dedup_skip ts={ts}")
                b["action"] = "dedup_skip"
            else:
                path = write_raw_snapshot(raw_dir, backend_name, ts,  # type: ignore[arg-type]
                                          payload, fetched_at, schema)  # type: ignore[arg-type]
                logger.info(f"{backend_name}: stored ts={ts} path={path}")
                b["action"] = "stored"
                b["path"] = str(path)
                state.setdefault(backend_name, {})
                state[backend_name]["last_calibration_ts"] = ts
                state[backend_name]["last_stored_at"] = fetched_at

            # Schema drift surfaced regardless of dedup outcome
            last_schema = last.get("last_schema_hash")
            if last_schema and last_schema != schema:
                logger.warning(
                    f"{backend_name}: SCHEMA_DRIFT old={last_schema} new={schema}"
                )
                b["schema_drift"] = True
            state.setdefault(backend_name, {})["last_schema_hash"] = schema

        except Exception as e:
            had_error = True
            logger.error(f"{backend_name}: {e}\n{traceback.format_exc()}")
            b["error"] = str(e)
            status["errors"].append(f"{backend_name}: {e}")

        status["backends"][backend_name] = b

    _atomic_write_json(state_path, state)
    status["run_finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    _atomic_write_json(status_path, status)

    if had_error:
        ping(ping_url, "/fail")
        return 1
    ping(ping_url, "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
