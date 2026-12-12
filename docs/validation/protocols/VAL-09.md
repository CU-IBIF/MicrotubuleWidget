# Validation Protocol VAL-09: Report fitness (DRAFT)

| | |
|---|---|
| Protocol ID and version | VAL-09, draft 0.1 (2026-12-12) |
| Software version under test | MicrotubuleWidget release candidate and its pinned PSFWidget (to fill in: `mtwidget --version`, commit), with `mtwidget selftest` passed on each computer |
| Requirements | REP-01 … REP-07, CMP-06, QA-02 |
| Author / date | |
| Approved before execution by (facility manager) / date | |

> Draft prepared from docs/VV_PLAN.md §2.4. Items marked **TBD** need the
> facility's input before approval. Acceptance criteria are fixed here before
> the study starts.

## 1. Objective

Show that the reports are understandable without the tool and carry their
status, comparison, and provenance clearly.

## 2. Scope

One field report, one pair report, one trend report, and one comparison
report per instrument pair, from VAL-03 and VAL-07 data.

## 3. Materials

The reports (HTML and PDF), their signature files; the facility manager and
one external reader (**TBD**: who).

## 4. Method

1. Each reader reviews the reports with a checklist: status visible on the
   first page; widths with CIs and the expected values; comparison clear
   (pair and cross-instrument); figures readable in print; provenance
   (file, hash, software versions, profile, user, settings) complete.
2. The facility manager approves one report of each kind:
   `mtwidget approve REPORT --db DB --meaning "reviewed and approved"`,
   then `mtwidget verify REPORT --db DB` exits 0.

## 5. Acceptance criteria

Every checklist item judged met by both readers, or fixed; sign-offs
recorded; `verify` passes on each approved report.

## 6. Analysis

Checklist results per report and reader; requested changes with decisions.

## 7. Records

Test record, checklists, approved reports with their signature files,
anomalies.

## 8. Deviations

Any deviation from this protocol is recorded in the test record with its
reason and impact, and approved by the facility manager. Records use
PSFWidget's templates ([test record, anomaly log, V&V summary](https://github.com/CU-IBIF/PSFWidget/tree/main/docs/validation/templates)).
