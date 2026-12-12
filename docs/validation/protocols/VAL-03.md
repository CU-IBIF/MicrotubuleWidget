# Validation Protocol VAL-03: Repeatability and reproducibility (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-03, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | MET-05, TRK-03, NFR-01 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Measure the precision of the field mean widths on each configuration, and set
the Levey-Jennings limits from it.

## 2. Scope

Each instrument pair, both modes. Repeatability: the same 5 fields re-imaged
10× in one day by one operator. Reproducibility: 3 operators over 5 days, new
fields each time (≥ 3 fields per operator and day).

## 3. Materials

The slide of VAL-01 (same lot); the microtubule profiles; one results
database for the study (`val03.sqlite`).

## 4. Method

1. Acquire per the SOP; record operator, slide, and field in the file name or
   a manifest.
2. Analyse and record each field (or pair):
   `mtwidget analyze FILE --profile PROFILE --db val03.sqlite --user OPERATOR --slide SLIDE`
   (or `mtwidget pair … --db val03.sqlite`).
3. Export: `mtwidget track export --db val03.sqlite --out val03.csv`.
4. Repeatability uses the one-day series; reproducibility the five-day series.
   Run `python tools/repeatability.py val03.csv --out val03/` on each export
   (**TBD**: one database per series, or filter the export by date).

## 5. Acceptance criteria

- Repeatability: CV of the field mean width ≤ 4% lateral, ≤ 6% axial.
- Reproducibility: CV ≤ 6% lateral, ≤ 8% axial.

## 6. Analysis

`tools/repeatability.py`: pooled within-day CV and the CV over all sessions,
per configuration. Pair improvement factors are summarised from the same
export (mean, SD). The means and SDs become each configuration's baseline
(`[tracking]` of the profile: baseline sessions) for the Levey-Jennings
charts; record the values.

## 7. Records

Test record, acquisition manifest, `val03.sqlite` (backed up with
`mtwidget track backup`), exports, `val03/summary.md`, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
