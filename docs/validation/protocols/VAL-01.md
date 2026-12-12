# Validation Protocol VAL-01: Agreement with manual measurement (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-01, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | NFR-03, MET-01, MET-05, SEG-03 … SEG-10 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that the tool's lateral widths agree with an expert's manual
measurements of the same microtubules, and that its own selection of segments
gives the same field mean as the expert's.

## 2. Scope

≥ 30 fields across the three instrument pairs (LSM 980 confocal/Airyscan, AX R
confocal/NSPARC, CSU-X1 spinning disk/Live-SR), in both modes. ≥ 20 isolated
microtubules per field measured by hand. Axial widths are out of scope for
manual comparison (too few reliable manual axial profiles); they are covered
by VAL-03 and VAL-04.

## 3. Materials

BPAE slide (FluoCells #2 or the facility's, lot **TBD**) imaged per the
[acquisition SOP](../../manual/ACQUISITION_SOP.md) (REF-MT); Fiji
(version **TBD**) with a line-profile Gaussian fit macro (**TBD**, recorded
with its hash); the microtubule profiles of each configuration.

## 4. Method

1. Acquire the fields per the SOP; write a SHA-256 manifest (REF-MT).
2. The expert, **blind to the tool's result**, draws a line (width 1 pixel,
   length ≈ 1 µm) across ≥ 20 single, isolated, in-focus microtubules per
   field on the plane of best focus, fits a Gaussian to each profile, and
   saves a CSV with the line centre (`x_um`, `y_um`) and `fwhm_nm` (or µm,
   converted with `--fwhm-scale 1000`).
3. Analyse each field: `mtwidget analyze FILE --profile PROFILE --out results/`
   (settings from the profile, unchanged during the study).
4. Write the manifest (`field,stations,segments,field_csv,manual`) and run
   `python tools/manual_comparison.py manifest.csv --out val01/`.

## 5. Acceptance criteria

- Mean relative bias (tool − manual, per microtubule) ≤ ±5%.
- 95% limits of agreement within ±10%, or within the inter-segment SD.
- The tool's field mean (its own selection) within 5% of the expert's field
  mean in every field.

## 6. Analysis

`tools/manual_comparison.py` pairs each manual line with the nearest tool
station within 0.5 µm; the manual widths on one tool segment are averaged and
compared with the segment's width (Bland–Altman on relative differences).
Manual lines on segments the tool rejected are counted as unmatched and
reviewed: a pattern (e.g. the tool rejects what the expert accepts) is an
input to VAL-02. Outliers are not removed; an explained outlier is recorded.

## 7. Records

Test record, REF-MT manifest, manual CSVs, Fiji macro and version, `val01/`
(`pairs.csv`, `summary.md`, `bland_altman.png`), anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
