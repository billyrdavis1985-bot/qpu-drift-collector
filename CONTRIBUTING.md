# Contributing

This is a single-author research artifact in active use within the
Hudson Forge IRMB program. Pull requests are welcome but scope is
deliberately narrow — see below.

## In scope

- **Portability:** macOS launchd units, Windows Task Scheduler XML,
  alternative cron syntax for non-systemd hosts
- **Additional backend providers:** Quantinuum, IonQ, Rigetti, AWS Braket,
  Azure Quantum — same raw-first architecture, different API client
- **Parser robustness:** handling new IBM payload shapes when
  `schema_hash` changes (the `_meta.schema_hash` exists precisely to
  flag these upstream)
- **Documentation:** fixes to README, EXPLORATORY.md clarifications,
  troubleshooting entries
- **Test coverage:** additional synthetic-payload edge cases in
  `test_pipeline.py`

## Out of scope

- **Analysis layers, dashboards, ML pipelines.** See `EXPLORATORY.md`
  §3 for why the governance firewall keeps these intentionally outside
  this repo. Build them downstream as separate projects that consume
  this collector's output.
- **GUI installers, web UIs, or "easy mode" wrappers.** This is
  infrastructure. The systemd / CLI surface is the surface.
- **Removing the firewall declaration or LOOK_LOG requirement.**
  These are load-bearing, not boilerplate.

## Before opening a PR

1. Run `python test_pipeline.py` on your platform — must end
   with `ALL TESTS PASSED`
2. Confirm your change does not break the four design invariants:
   raw-first, append-only, dedup-on-calibration-timestamp,
   dead-man's-switch alerting
3. Open an issue first for non-trivial changes so we can scope
   the work together

## Security

If you discover a vulnerability (e.g. credential exposure path,
write-amplification attack on raw storage, dead-man's-switch bypass),
please email rather than filing a public issue. Contact info is on
the repository owner's GitHub profile.
