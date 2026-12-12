# Validation Protocol VAL-05: Known-perturbation sensitivity (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-05, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | NFR-04, MET-10, MET-13, SEG-07, IMP-07, TRK-03 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that deliberate degradations move the metrics in the expected direction
by more than the VAL-03 noise, and are flagged.

## 2. Scope

On one instrument pair at least (**TBD**: which), each perturbation against a
same-day unperturbed control of the same fields (PERT-MT).

## 3. Materials

| Perturbation | Expected effect | Expected flag |
|---|---|---|
| Confocal pinhole 1 → 3 AU | Wider lateral and axial | Spec or Westgard; measured/predicted unchanged (prediction follows the pinhole) |
| SR processing off vs on | Wider; improvement factor near 1 | Spec on the improvement factor |
| Correction collar off by 0.02 mm, or wrong immersion | Wider axial | Spec or Westgard (axial) |
| 2× undersampling | Biased widths | Sampling warning |
| Saturated acquisition | Segments rejected as saturated | Saturation warning; NOT EVALUATED if too few remain |
| Airyscan detector misaligned (**TBD**, if the service engineer can provide it) | Wider after processing | Spec or Westgard |

## 4. Method

1. Acquire control and perturbed fields per the SOP; manifest (PERT-MT).
2. Record all in a study database (`mtwidget analyze/pair … --db val05.sqlite`)
   with a baseline from VAL-03 (**TBD**: copy the VAL-03 baseline sessions).
3. Write reports (`--report html`) and `mtwidget track status`.

## 5. Acceptance criteria

Each perturbation changes its expected metric in the expected direction by
more than 2 SD of VAL-03 reproducibility, and is flagged as listed.

## 6. Analysis

Per perturbation: control and perturbed metric with CIs, the change in SDs,
and the flags raised.

## 7. Records

Test record, PERT-MT manifest, database, reports, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
