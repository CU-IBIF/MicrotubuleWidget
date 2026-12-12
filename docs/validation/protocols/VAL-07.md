# Validation Protocol VAL-07: Parallel run (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-07, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | AUT-02, AUT-03, TRK-03 … TRK-05, NFR-08 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show, in routine use, that instrument problems found by bead QC that affect
resolution are also seen in the microtubule metrics, without false alarms.

## 2. Scope

≥ 4 weeks of scheduled sessions on the three instrument pairs, alongside
PSFWidget bead QC on the same schedule.

## 3. Materials

The automation configuration (`mtwidget check-config` passed; its SHA-256
recorded); the facility's PSFWidget QC; the production results database.

## 4. Method

1. Acquire microtubule fields (and pairs) on the bead QC schedule per the SOP
   into the watch folders; `mtwidget watch CONFIG` (or the scheduled task)
   analyses, records, and reports.
2. Weekly: `mtwidget track status`, the trend reports, and PSFWidget's bead
   status are compared and any discrepancy recorded.
3. Events (service, slide change, processing change) are recorded in both
   tools.
4. At the end: `mtwidget report audit` and the run logs.

## 5. Acceptance criteria

- Every bead-QC finding that affects resolution is visible in the microtubule
  metrics, or the difference is explained.
- ≤ 1 unexplained Westgard rejection per configuration per month.
- No lost or duplicated session (run log against files; audit log intact).

## 6. Analysis

Timeline per configuration of both tools' Westgard states and events; table
of discrepancies with their explanation.

## 7. Records

Test record, configuration and its hash, run summaries and logs, trend and
audit reports, database backups, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
