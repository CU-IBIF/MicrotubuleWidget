# Validation Protocol VAL-04: Theory and improvement sanity (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-04, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | THE-01, THE-02, CMP-04, MET-11 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that the measured widths and improvement factors are physically
plausible against the predictions.

## 2. Scope

All sessions and pairs of VAL-03.

## 3. Materials

`val03.sqlite` and its export; the profiles (optics, pinhole, SR mode,
processing).

## 4. Method

1. From the export, take `ratio_lateral_predicted` of each confocal session
   and `improvement_lateral` (with its CI) of each pair.
2. `mtwidget compare --db val03.sqlite` summarises them per configuration.

## 5. Acceptance criteria

- Measured / predicted lateral width 1.0–1.3 for every confocal session.
- Lateral improvement factor 1.2–2.0 for every SR mode, with a 95% CI that
  excludes 1.0.
- Values outside are investigated (metadata, processing, alignment) and the
  outcome recorded; a value outside with a found cause is not a failure of
  the software if the cause is outside it.

## 6. Analysis

Per configuration: range and distribution of the ratios; list of sessions and
pairs outside, with the investigation.

## 7. Records

Test record, comparison output, investigations, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
