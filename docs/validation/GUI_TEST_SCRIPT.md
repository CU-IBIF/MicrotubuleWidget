# GUI Test Script (VV_PLAN §2.3, VAL-08)

**Purpose:** verify the napari GUI by hand on each supported platform
(UI-01 … UI-06, SEG-11, SEG-12, QA-02, NFR-06), and give the scripted tasks of
the usability study (VAL-08, part B). CI, when started by hand, runs automated GUI tests on Linux
only; this script covers Windows 10/11 and macOS, coexistence with PSFWidget,
and the look and feel that automated tests cannot judge.

**Record:** copy the table of part A for each platform and fill in every row;
attach screenshots where asked; log every failure as a GitHub issue labelled
`anomaly` with its severity (VV_PLAN §6). The tester and a reviewer sign at
the end.

---

## 1. Set-up

| Item | Value (fill in) |
|---|---|
| Tester | |
| Date | |
| Computer, OS, and version | |
| Display (resolution, scaling) | |
| MicrotubuleWidget version (`mtwidget --version`) | |
| PSFWidget version (`psfwidget --version`) | |
| `mtwidget selftest` and `psfwidget selftest` results and record files | |

Test data:

- the synthetic sample (*File → Open Sample → MicrotubuleWidget*);
- one REF-MT field per format available on the platform (`.czi`, `.nd2`,
  OME-TIFF) with its microtubule profile, and one confocal/SR pair;
- a processed SR field and its raw acquisition;
- a plain TIFF without optics metadata (for missing-metadata steps);
- an empty folder for outputs, and a new results database path in it.

---

## 2. Part A: verification steps

"Message" means the line at the bottom of the widget.

| # | Do | Expected | Pass/Fail, notes |
|---|---|---|---|
| A1 | Start napari; open *Plugins*. | MicrotubuleWidget's four widgets are listed, and PSFWidget's widgets too (coexistence). | |
| A2 | *File → Open Sample → MicrotubuleWidget*. | A synthetic field opens as an image layer at its voxel size. | |
| A3 | Open *Microtubule analysis*; drop a REF-MT file on napari. | The file opens in the widget; channels as layers (tubulin green, nucleus blue); an empty `exclusion regions` layer on top. | |
| A4 | Open a multi-series file. | The series dialog appears; *Change…* picks another series. | |
| A5 | Open the plain TIFF without a profile. | Missing values in *italic red*; the problems line names them; *Analyse* disabled. | |
| A6 | Type the missing values in the table. | Overrides in **bold orange**, origin "user"; the problems line clears; *Analyse* enabled. Clearing a cell removes the override. | |
| A7 | Choose a profile; change the tubulin and nucleus roles. | Layer colours and names follow the roles. | |
| A8 | Draw a rectangle on `exclusion regions` over a few filaments; *Analyse*. | A progress bar; napari stays responsive (pan, zoom) during the analysis (UI-05). No accepted segment inside the region. | |
| A9 | Inspect the results. | Summary with status, counts by reason, widths with CIs, expected widths; segments drawn in 3D: accepted green, rejected red. Screenshot. | |
| A10 | Click a segment; select rows in the table. | The detail figure shows its cross-section with the fit and its widths along the segment. | |
| A11 | Exclude a segment without a reason, then with a reason. | First refused with a message; then the segment turns orange, its status is `excluded_by_reviewer`, and the summary changes. *Undo review* restores it. | |
| A12 | *3D view*. | napari switches to 3D; the segments lie on the filaments. | |
| A13 | Set the database and *Record in database*; record again. | Recorded once: the second time the message gives the same session number. (A reviewed field is recorded again, as a new session.) | |
| A14 | *Write report* with HTML, PDF, and XLSX. | Three files in the report folder, named by the template; the HTML opens and shows the same widths. | |
| A15 | *Approve*, then *Check signature*; edit the report file, *Check signature* again. | Approved; verified; after the edit, the signature no longer matches. | |
| A16 | Set the processed SR field with its raw file. | Saturation is judged on the raw image (report provenance names it). | |
| A17 | Open *Modality comparison*; open a confocal/SR pair. | Both shown (magenta, green); the fitting pair rule is named. | |
| A18 | *Compare*; toggle *side by side*. | Registered overlay; matched segments coloured, unmatched grey; summary with improvement factors and CIs; ratio plot. Side by side places the SR image to the right. Screenshot. | |
| A19 | Record the pair; write its report. | Pair recorded; pair report written. | |
| A20 | Open *Microtubule tracking*; load the database. | Configurations and the pair listed with counts and state; a Levey-Jennings chart. | |
| A21 | Hover and click a point; exclude it with a reason; include it again. | Details on hover; the point marked excluded, then restored. | |
| A22 | Add a service event with new control limits; *Save chart…* as PDF. | The event is on the chart; the PDF opens. | |
| A23 | Open *Microtubule profile editor*; *New*, break a value, *Save*. | *Check* reports the error; *Save* refuses. Fix it, *Save as…* writes the file. | |
| A24 | Close and reopen napari with both plugins' widgets docked. | No errors; PSFWidget's widgets still work on a bead stack. | |

---

## 3. Part B: tasks for the usability study (VAL-08)

Give the user the manual and these tasks, one at a time; record completion,
time, and errors.

| # | Task | Time limit |
|---|---|---|
| B1 | Analyse the field `fieldA.czi` with the profile of its instrument, exclude one segment that crosses another, record it, and write its report. | 10 min (NFR-09) |
| B2 | Compare the confocal and Airyscan images `pairB_*.czi`; record the pair and write its report. | 15 min (NFR-09) |
| B3 | Find in the tracking widget which configuration is out of control, and why. | 5 min |
| B4 | Approve the report of B1 and check its signature. | 3 min |

---

## 4. Sign-off

| | Name | Date | Signature |
|---|---|---|---|
| Tester | | | |
| Reviewer | | | |
