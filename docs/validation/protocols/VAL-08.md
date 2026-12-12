# Validation Protocol VAL-08: Usability (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-08, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | NFR-09, UI-01 … UI-05 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that intended users can do the routine tasks in the GUI unaided and in
time.

## 2. Scope

3–5 users: the facility manager, a researcher, and an engineer at least.
Tasks of [GUI_TEST_SCRIPT.md](../GUI_TEST_SCRIPT.md) part B.

## 3. Materials

A computer with the release installed (napari extra) and PSFWidget; a set of
REF-MT files and a profile; a results database with ≥ 20 sessions; a timer;
the SUS questionnaire.

## 4. Method

1. Brief introduction (5 minutes, the manual's section 4); no help during the
   tasks other than the manual.
2. Each user does the tasks, thinking aloud; the observer records completion,
   time, errors, and comments.
3. The user fills in the SUS.

## 5. Acceptance criteria

- Task completion ≥ 90% across users and tasks.
- One field analysed, reviewed, recorded, and reported in ≤ 10 minutes; one
  pair in ≤ 15 minutes (NFR-09).
- Mean SUS ≥ 70.

## 6. Analysis

Completion and times per task; SUS per user and mean; usability issues
ranked by severity, each with a decision (fix, document, accept).

## 7. Records

Test record, observer sheets, SUS sheets, issue list, anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
