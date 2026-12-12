# Validation Protocol VAL-02: Selection review (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-02, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | NFR-02, SEG-03 … SEG-12 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that the segments the tool accepts are single, isolated, in focus, and
unsaturated, and that its rejection reasons are right.

## 2. Scope

300 accepted and 300 rejected segments, drawn at random (seeded) across the
VAL-01 fields, all instruments and modes.

## 3. Materials

The VAL-01 analyses; the napari analysis widget (segment table, detail
figure, 3D view); two reviewers.

## 4. Method

1. Draw the sample: a script (seed recorded) lists 300 accepted and 300
   rejected segments from the `*_segments.csv` files (**TBD**: a small
   sampling script, or by hand from the table with random numbers).
2. Prepare a review sheet per segment (field, segment number) **without** the
   tool's status. Each reviewer opens the field in the analysis widget with
   the status column hidden (**TBD**: or from the detail figures exported
   without status) and classes the segment: single / bundle / crossing /
   saturated / out of focus / other.
3. Disagreements between reviewers are settled by discussion; the consensus
   class is recorded beside each reviewer's.

## 5. Acceptance criteria

- ≥ 95% of accepted segments judged single, isolated, in focus, and
  unsaturated (consensus).
- For rejected segments, the tool's reason agrees with the consensus class in
  ≥ 90%.

## 6. Analysis

Confusion table of tool status against consensus class; the two criteria
with 95% (Wilson) intervals. Inter-reviewer agreement (Cohen's κ) is reported.

## 7. Records

Test record, sampling list and seed, review sheets, consensus, confusion
table, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
