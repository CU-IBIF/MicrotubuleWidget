"""Tests for manual review (SEG-12) and the Qt-free sessions behind the widgets (UI-01, UI-02)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from microtubulewidget.analysis import ACCEPTED, EVALUATED, EXCLUDED_BY_REVIEWER, NOT_EVALUATED
from microtubulewidget.napari.session import (
    ACCEPTED_COLOUR,
    REJECTED_COLOUR,
    REVIEWED_COLOUR,
    FieldSession,
    PairSession,
)
from microtubulewidget.review import Decision, ReviewError, review
from microtubulewidget.tracking.store import ResultsStore, TrackingError
from test_cli import PAIR_METADATA, cells, one_file_pair, pair_files  # noqa: F401 - fixtures

CELL_SETS = {
    "numerical_aperture": "1.4",
    "immersion_ri": "1.518",
    "modality": "confocal",
    "channel.0.excitation_nm": "405",
    "channel.1.excitation_nm": "488",
    "channel.1.pinhole_airy": "1",
    "channel.2.excitation_nm": "561",
}


@pytest.fixture
def session(cells: dict[str, Path]) -> FieldSession:  # noqa: F811
    s = FieldSession()
    s.open(cells["cells"], profile=cells["mt"])
    for key, value in CELL_SETS.items():
        s.set_value(key, value)
    return s


@pytest.mark.req("SEG-12", "SEG-13", "UI-01", "UI-07")
def test_field_session_review_record_report(session: FieldSession, tmp_path: Path) -> None:
    assert not session.problems()
    rows = {r.key: r for r in session.metadata_rows()}
    assert rows["immersion_ri"].source == "user"
    assert rows["immersion_ri"].value == "1.518"
    assert rows["channel.1.emission_nm"].source == "profile"
    assert not any(k.startswith("bead_") for k in rows)
    layers = session.image_layers()
    assert [layer.colormap for layer in layers] == ["blue", "green", "gray"]
    assert "(tubulin)" in layers[1].name
    assert session.display_scale() == pytest.approx((0.13, 0.05, 0.05))

    done = session.analyze()
    assert done.result.status == EVALUATED
    assert "EVALUATED" in session.summary_text()
    accepted = [s for s in done.result.segments if s.accepted]
    rejected = [s for s in done.result.segments if not s.accepted]
    paths = session.segment_layer()
    assert paths is not None
    # Every segment is drawn, as one path per z plane it is seen on (UI-01).
    assert set(paths.features["segment"]) == {s.index for s in done.result.segments}
    assert len(paths.paths) == len(paths.colours) == len(paths.features["segment"])
    assert set(paths.colours) == {ACCEPTED_COLOUR, REJECTED_COLOUR}
    assert paths.scale == session.display_scale()
    for path in paths.paths:
        assert path.shape[1] == 3
        assert len(set(path[:, 0])) == 1  # each path lies in one plane
        assert float(path[0, 0]).is_integer()
    # Clicking near a centreline finds its segment.
    target = accepted[0]
    y, x = np.asarray(target.measurement.centreline.position(np.array([0.5])))[0]
    assert session.nearest_segment(float(y), float(x)) == target.index
    assert session.nearest_segment(-50.0, -50.0) is None
    assert session.segment_figure(target.index).startswith(b"\x89PNG")
    with pytest.raises(IndexError):
        session.segment(10_000)

    # Exclude an accepted segment, include a measurable rejected one.
    before = done.result.lateral.mean
    reviewed = session.decide(target.index, accept=False, reason="crosses", reviewer="ab")
    assert reviewed.result.lateral.mean != before
    assert session.segment(target.index).status == EXCLUDED_BY_REVIEWER
    assert reviewed.result.counts()[EXCLUDED_BY_REVIEWER] == 1
    assert any("excluded by ab: crosses" in w for w in reviewed.result.warnings)
    layer = session.segment_layer()
    assert layer is not None
    reviewed = {
        number
        for number, colour in zip(layer.features["segment"], layer.colours, strict=True)
        if colour == REVIEWED_COLOUR
    }
    assert len(reviewed) == 1
    row = next(r for r in session.segment_rows() if r[0] == target.index)
    assert row[1] == EXCLUDED_BY_REVIEWER
    assert "was accepted" in row[5]
    measurable = next(s for s in rejected if np.isfinite(s.measurement.lateral_fwhm_nm))
    session.decide(measurable.index, accept=True, reason="looks single", reviewer="ab")
    assert session.segment(measurable.index).status == ACCEPTED
    assert session.automatic.result.segments == done.result.segments  # original unchanged
    with pytest.raises(ReviewError, match="needs a reason"):
        session.decide(target.index, accept=True, reason=" ", reviewer="ab")
    with pytest.raises(ReviewError, match="unknown segment"):
        session.decide(10_000, accept=True, reason="x", reviewer="ab")

    # Record (a reviewed result is always recorded), report, approve.
    db = tmp_path / "mt.sqlite"
    session_id = session.record(db, "ab")
    with ResultsStore(db, create=False) as store:
        (configuration,) = store.configurations()
        (recorded,) = store.sessions_of(configuration)
        assert recorded["id"] == session_id
        assert "excluded by ab" in recorded["warnings_json"]
    written = session.write_report(tmp_path / "reports", {"html"}, xlsx=True, database=db)
    assert {p.suffix for p in written} == {".html", ".xlsx"}
    html = next(p for p in written if p.suffix == ".html")
    assert "excluded by ab" in html.read_text(encoding="utf-8")
    with pytest.raises(TrackingError, match="name"):
        session.approve(html, db, approved=True, meaning="ok", comment="", reviewer=" ")
    record = session.approve(
        html, db, approved=True, meaning="reviewed", comment="", reviewer="cd"
    )
    assert record["target"] == "session"
    assert record["target_id"] == session_id
    signature = json.loads(html.with_name(html.name + ".signature.json").read_text("utf-8"))
    assert signature["user"] == "cd"

    session.undo_decisions()
    assert session.done is session.automatic
    assert session.session_id is None


def test_field_session_errors(cells: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    s = FieldSession()
    assert s.problems() == ["no file is open"]
    assert s.metadata_rows() == []
    assert s.image_layers() == []
    assert s.segment_layer() is None
    assert s.segment_rows() == []
    assert s.summary_text() == ""
    assert s.nearest_segment(0, 0) is None
    assert s.display_scale() == (1.0, 1.0, 1.0)
    with pytest.raises(ValueError, match="no file"):
        s.args()
    with pytest.raises(ValueError, match="first"):
        s.decide(1, accept=True, reason="x", reviewer="y")
    with pytest.raises(ValueError, match="first"):
        s.record(tmp_path / "x.sqlite", "ab")
    s.open(cells["cells"], profile=cells["mt"], compute_hash=False)
    # Without excitation wavelengths the roles are unknown, but the metadata is shown.
    assert s.opened is None
    assert "tubulin role" in s.problems()[0]
    assert any(r.key == "channel.1.excitation_nm" and r.required for r in s.metadata_rows())
    assert len(s.image_layers()) == 3
    for key in ("channel.0.excitation_nm", "channel.1.excitation_nm", "channel.2.excitation_nm"):
        s.set_value(key, CELL_SETS[key])
    assert s.opened is not None
    assert s.problems()  # numerical aperture etc. missing
    with pytest.raises(ValueError, match="not ready"):
        s.analyze()
    from psfwidget.io import InvalidMetadataError

    with pytest.raises(InvalidMetadataError):
        s.set_value("numerical_aperture", "lots")
    s.set_value("numerical_aperture", "1.4")
    s.set_value("numerical_aperture", "")
    assert "numerical_aperture" not in s.source.assignments
    s.set_role("tubulin", 1)
    assert s.opened.roles.tubulin.index == 1
    with pytest.raises(ValueError, match="role"):
        s.set_role("actin", 2)
    s.set_profile(None)
    assert s.profile_path is None
    assert s.args().no_hash


@pytest.mark.req("UI-02", "CMP-01", "CMP-02")
def test_pair_session(pair_files: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    session = PairSession()
    assert session.rules() == []
    assert session.suggested_rule() == (None, ["open both images"])
    with pytest.raises(ValueError, match="both"):
        session.args()
    with pytest.raises(ValueError, match="compare"):
        session.record(tmp_path / "x.sqlite", "ab")
    assert session.summary_text() == ""
    assert session.registered_layers() == ([], [])
    assert session.ratio_figure() is None
    sides: dict[str, dict[str, str]] = {"--set": {}, "--reference-set": {}, "--enhanced-set": {}}
    for flag, assignment in zip(PAIR_METADATA[::2], PAIR_METADATA[1::2], strict=True):
        key, _, value = assignment.partition("=")
        sides[flag][key] = value
    session.reference.open(pair_files["conf"], profile=pair_files["mt"], compute_hash=False)
    session.enhanced.open(pair_files["sr"], profile=pair_files["mt"], compute_hash=False)
    for side, extra in (
        (session.reference, sides["--reference-set"]),
        (session.enhanced, sides["--enhanced-set"]),
    ):
        for key, value in {**sides["--set"], **extra}.items():
            side.set_value(key, value)
    assert session.rules() == ["confocal-vs-sr"]
    rule, _ = session.suggested_rule()
    assert rule == "confocal-vs-sr"
    run = session.compare()
    pair = run.pair
    assert pair.rule_id == "confocal-vs-sr"
    assert "lateral improvement: 1.4" in session.summary_text()
    images, paths = session.registered_layers()
    assert [i.colormap for i in images] == ["magenta", "green"]
    assert images[1].translate == pytest.approx((0.1, 0.27, -0.33), abs=0.02)
    assert paths[1].translate == images[1].translate
    assert "green" in paths[1].colours
    assert session.ratio_figure().startswith(b"\x89PNG")  # type: ignore[union-attr]

    db = tmp_path / "mt.sqlite"
    # Hashing was off, so the fields are recorded each time; the pair once.
    pair_id = session.record(db, "ab")
    assert pair_id == 1
    written = session.write_report(tmp_path, {"html"})
    assert written[0].name.endswith("_pair_report.html")
    # A review decision on one side changes the comparison.
    target = session.enhanced.done.result.accepted[0]
    session.enhanced.decide(target.index, accept=False, reason="out of focus", reviewer="ab")
    again = session.compare()
    assert len(again.pair.matches) <= len(pair.matches)
    session.unpaired = True
    session.rule = "confocal-vs-sr"
    args = session.args()
    assert args.unpaired
    assert args.rule == "confocal-vs-sr"


def test_review_rules() -> None:
    from microtubulewidget.analysis import analyze_volume
    from microtubulewidget.synthetic import make_microtubule_field

    field = make_microtubule_field(np.random.default_rng(3), n_single=6)
    result = analyze_volume(field.data, field.voxel_size_um, (0.6, 0.2))
    unmeasurable = [s for s in result.segments if not np.isfinite(s.measurement.lateral_fwhm_nm)]
    if unmeasurable:
        with pytest.raises(ReviewError, match="cannot be included"):
            review(result, {unmeasurable[0].index: Decision(True, "x", "y")})
    accepted = result.accepted
    # Excluding everything leaves the field not evaluated, with one SEG-14 warning.
    everything = {s.index: Decision(False, "test", "") for s in accepted}
    reviewed = review(result, everything)
    assert reviewed.status == NOT_EVALUATED
    assert reviewed.lateral is None
    assert sum(w.endswith("(SEG-14)") for w in reviewed.warnings) == 1
    assert "excluded by unknown reviewer" in reviewed.segments[accepted[0].index - 1].review
    # Deciding what the automatic result already says changes nothing.
    same = review(result, {accepted[0].index: Decision(True, "fine", "ab")})
    assert same.segments == result.segments


@pytest.mark.req("UI-01")
def test_segment_paths_follow_the_microtubule_through_z() -> None:
    from types import SimpleNamespace

    from microtubulewidget.napari.session import segment_paths

    class Line:
        length_um = 4.0

        def position(self, s: Any) -> Any:
            s = np.asarray(s, dtype=float)
            return np.column_stack([np.full_like(s, 1.0), s])

    # Rises 1 µm over its 4 µm length; axial FWHM 0.4 µm; planes 0.1 µm apart.
    stations = [SimpleNamespace(s_um=s, centre_um=(1.0 + s / 4.0, 1.0, s)) for s in (0.0, 4.0)]
    segment = SimpleNamespace(
        index=7,
        status="accepted",
        review="",
        measurement=SimpleNamespace(
            centreline=Line(),
            stations=stations,
            focus_um=1.5,
            lateral_fwhm_nm=250.0,
            axial_fwhm_nm=400.0,
        ),
    )
    spec = segment_paths([segment], "segments", scale=(0.1, 0.05, 0.05))  # type: ignore[list-item]
    planes = sorted(int(p[0, 0]) for p in spec.paths)
    # Seen to about half its axial width (2 planes) beyond its start (plane 10) and
    # end (plane 20); the outermost planes touch a single point and draw nothing.
    assert planes == list(range(9, 22))
    assert set(spec.features["segment"]) == {7}
    # Low planes show the start of the segment, high planes its end (x in pixels).
    low = next(p for p in spec.paths if p[0, 0] == 9)
    high = next(p for p in spec.paths if p[0, 0] == 21)
    assert low[:, 2].max() < 20 < high[:, 2].min()


@pytest.mark.req("CMP-01", "IMP-03")
def test_one_file_pair_splits_its_two_tubulin_channels(
    one_file_pair: Path,  # noqa: F811
) -> None:
    from microtubulewidget.napari.session import PairSession

    session = PairSession()
    for side in session.sides().values():
        side.compute_hash = False
        side.source.assignments.update(
            {"channel.0.emission_nm": "515", "channel.1.emission_nm": "515"}
        )
        side.open(one_file_pair)
    assert session.one_file()
    assert session.split_tubulin() == (0, 1)  # confocal first, Airyscan second
    assert session.reference.source.tubulin == 0
    assert session.enhanced.source.tubulin == 1
    assert session.split_tubulin() is None  # chosen already
