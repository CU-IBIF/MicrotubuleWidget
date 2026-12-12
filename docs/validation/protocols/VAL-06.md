# Validation Protocol VAL-06: Consistency with beads (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-06, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | THE-03, THE-05 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that microtubule widths agree with what PSFWidget's bead measurements of
the same configuration predict.

## 2. Scope

Each configuration: a PSFWidget bead session and a MicrotubuleWidget session
on the same day, same objective, channel, pinhole, and processing.

## 3. Materials

The facility's PSFWidget results database; the bead slide (per PSFWidget's
SOP); the microtubule slide.

## 4. Method

1. Run the PSFWidget bead session as usual (`psfwidget analyze … --db psf.sqlite`).
2. The same day, analyse microtubule fields with the bead link:
   `mtwidget analyze FILE --profile PROFILE --psf-db psf.sqlite --db val06.sqlite`
   (the PSFWidget database is read from a snapshot and never changed).
3. Export `val06.sqlite`; the `ratio_lateral_bead` metric is the measured
   width over the bead-predicted width.

## 5. Acceptance criteria

Measured / bead-predicted lateral width within 0.95–1.20 for every
configuration; deviations explained (labelling, mountant, depth below the
coverslip).

## 6. Analysis

Per configuration: the ratio with its CI; checks that the bead session found
is the intended one (session id and date in the report's provenance).

## 7. Records

Test record, both databases (backups), reports, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
