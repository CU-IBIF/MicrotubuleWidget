"""Figures of the field and pair reports (REP-01, REP-02), as PNG bytes.

* Overview: maximum projection of the tubulin channel with every segment's
  centreline, accepted in green and rejected by reason.
* Width histograms of the accepted segments, with the predicted and
  bead-predicted widths.
* Example cross-sections with their fits.
* Aligned average profiles against the predicted and bead-predicted ones.
* Field dependence: width against focus depth and against distance from the
  centre of the field.
* Pair: both projections with the matched segments, and the per-segment
  ratio plot.
* Montage: one tile per segment, cropped from the projection, with its
  centreline, number, width or reason (REP-01, SEG-13).

Needs matplotlib (``pip install "microtubulewidget[charts]"``). The style
(colours, surface) is PSFWidget's (REP-07).
"""

from __future__ import annotations

import io
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray
from psfwidget.tracking.chart import CRITICAL, GRID, INK, INK_MUTED, SERIES, SURFACE, WARNING

from microtubulewidget.analysis import ACCEPTED, EXCLUDED_BY_REVIEWER, REASONS

if TYPE_CHECKING:
    from microtubulewidget.analysis import FieldResult, SegmentResult
    from microtubulewidget.compare.pair import PairResult
    from microtubulewidget.expectations import Expectations

GOOD = "#0ca30c"
REASON_COLOURS = (
    CRITICAL,
    "#e8710a",
    "#9334e6",
    "#b8860b",
    "#c2185b",
    "#00838f",
    "#5d4037",
    "#7b1fa2",
    "#ad1457",
    "#455a64",
    "#827717",
    "#bf360c",
    "#283593",
    "#6d4c41",
)
EXAMPLE_CROSS_SECTIONS = 3
MIN_TREND_RANGE_UM = (0.3, 5.0)
"""Least range of focus depth and of distance from the centre for a trend line."""


class FigureError(RuntimeError):
    """A figure cannot be drawn (matplotlib is missing)."""


def _figure(width: float, height: float, columns: int = 1) -> tuple[Any, list[Any]]:
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise FigureError(
            'report figures need matplotlib: pip install "microtubulewidget[charts]"'
        ) from exc
    figure = Figure(figsize=(width, height), facecolor=SURFACE, layout="constrained")
    FigureCanvasAgg(figure)
    axes = [figure.add_subplot(1, columns, i + 1) for i in range(columns)]
    for ax in axes:
        ax.set_facecolor(SURFACE)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(INK_MUTED)
        ax.tick_params(colors=INK, labelsize=8)
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
    return figure, axes


def _png(figure: Any, dpi: int = 130) -> bytes:
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=dpi, facecolor=SURFACE)
    return buffer.getvalue()


def reason_colours() -> dict[str, str]:
    """Colour of each status: accepted green, each rejection reason its own colour."""
    return {ACCEPTED: GOOD} | {
        r: REASON_COLOURS[i % len(REASON_COLOURS)]
        for i, r in enumerate((*REASONS, EXCLUDED_BY_REVIEWER))
    }


def _projection(volume: NDArray[Any]) -> tuple[NDArray[np.float64], float, float]:
    image = np.asarray(volume, dtype=np.float64)
    if image.ndim == 3:
        image = image.max(axis=0)
    low, high = (float(v) for v in np.percentile(image, (1.0, 99.7)))
    return image, low, high if high > low else low + 1.0


def _centre_px(segment: SegmentResult, voxel_um: tuple[float, float, float]) -> NDArray[Any]:
    curve = segment.measurement.centreline
    s = np.linspace(0.0, curve.length_um, max(2, math.ceil(curve.length_um / 0.05) + 1))
    yx = np.asarray(curve.position(s), dtype=np.float64)
    return yx / np.asarray(voxel_um[1:], dtype=np.float64)


def _draw_segments(
    ax: Any,
    segments: Sequence[SegmentResult],
    voxel_um: tuple[float, float, float],
    colour_of: Mapping[int, str],
    width_of: Mapping[int, float] | None = None,
) -> None:
    for segment in segments:
        yx = _centre_px(segment, voxel_um)
        width = (width_of or {}).get(segment.index, 1.0)
        ax.plot(yx[:, 1], yx[:, 0], color=colour_of[segment.index], linewidth=width)


def overview_png(volume: NDArray[Any], result: FieldResult) -> bytes:
    """Maximum projection with the segments: accepted green, rejected by reason."""
    image, low, high = _projection(volume)
    height, width = image.shape
    figure, (ax,) = _figure(7.0, 7.0 * height / width + 0.6)
    ax.grid(False)
    ax.imshow(image, cmap="gray", vmin=low, vmax=high, interpolation="nearest")
    colours = reason_colours()
    _draw_segments(
        ax,
        result.segments,
        result.voxel_size_um,
        {s.index: colours[s.status] for s in result.segments},
        {s.index: 1.6 if s.accepted else 1.0 for s in result.segments},
    )
    counts = result.counts()
    handles = [
        ax.plot([], [], color=colours[k], linewidth=2, label=f"{k.replace('_', ' ')} ({n})")[0]
        for k, n in counts.items()
        if n
    ]
    if handles:
        figure.legend(
            handles=handles, loc="outside lower center", ncol=4, fontsize=7, frameon=False
        )
    ax.set_xlabel("x (pixels)", fontsize=8)
    ax.set_ylabel("y (pixels)", fontsize=8)
    return _png(figure)


MONTAGE_COLUMNS = 8
MONTAGE_PAD_UM = 1.0
"""Margin around each segment in its montage tile."""
MONTAGE_REPORT_TILES = 64
"""Most tiles in the report's montage; the montage files hold every segment."""


def montage_order(result: FieldResult) -> list[SegmentResult]:
    """Segments in montage order: accepted first, then rejected, each by number."""
    return sorted(result.segments, key=lambda s: (not s.accepted, s.index))


def _montage_figure(
    volume: NDArray[Any], result: FieldResult, max_tiles: int | None
) -> tuple[Any, int]:
    """Return the montage figure and the number of segments it leaves out."""
    image, low, high = _projection(volume)
    segments = montage_order(result)
    left_out = 0
    if max_tiles is not None and len(segments) > max_tiles:
        left_out = len(segments) - max_tiles
        segments = segments[:max_tiles]
    columns = max(1, min(MONTAGE_COLUMNS, len(segments)))
    rows = max(1, math.ceil(len(segments) / columns))
    tile = 1.3
    figure, _ = _figure(tile * columns, tile * rows + 0.3, 1)
    figure.clear()
    colours = reason_colours()
    pad = MONTAGE_PAD_UM / result.voxel_size_um[1]
    if not segments:
        ax = figure.add_subplot(1, 1, 1)
        ax.axis("off")
        ax.text(0.5, 0.5, "No segments", ha="center", va="center", color=INK_MUTED)
        return figure, 0
    for number, segment in enumerate(segments):
        ax = figure.add_subplot(rows, columns, number + 1)
        yx = _centre_px(segment, result.voxel_size_um)
        y0, x0 = yx.min(axis=0)
        y1, x1 = yx.max(axis=0)
        side = max(y1 - y0, x1 - x0) + 2 * pad
        cy, cx = (y0 + y1) / 2, (x0 + x1) / 2
        top = int(max(0, math.floor(cy - side / 2)))
        left = int(max(0, math.floor(cx - side / 2)))
        bottom = int(min(image.shape[0], math.ceil(cy + side / 2)))
        right = int(min(image.shape[1], math.ceil(cx + side / 2)))
        crop = image[top:bottom, left:right]
        ax.imshow(crop, cmap="gray", vmin=low, vmax=high, interpolation="nearest")
        colour = colours[segment.status]
        ax.plot(yx[:, 1] - left, yx[:, 0] - top, color=colour, linewidth=0.8, alpha=0.8)
        width = segment.measurement.lateral_fwhm_nm
        detail = (
            f"{width:.0f} nm"
            if segment.accepted and math.isfinite(width)
            else segment.status.replace("_", " ")
        )
        mark = " (drawn)" if segment.manual else ""
        ax.set_title(f"{segment.index}{mark}: {detail}", fontsize=6, color=colour, pad=2)
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color(colour)
            spine.set_linewidth(1.2 if segment.accepted else 0.6)
    return figure, left_out


def montage_png(
    volume: NDArray[Any], result: FieldResult, *, max_tiles: int | None = None, dpi: int = 130
) -> bytes:
    """Montage of the segmented microtubules: one tile per segment (accepted first).

    Each tile is a square crop of the maximum projection around the segment, on
    the field's common grey scale, with the centreline coloured by status (green
    accepted, rejected by reason) and the segment's number and width or reason;
    drawn segments say so. ``max_tiles`` limits the tiles (accepted first).
    """
    figure, _ = _montage_figure(volume, result, max_tiles)
    return _png(figure, dpi)


def montage_image(
    volume: NDArray[Any], result: FieldResult, *, max_tiles: int | None = None, dpi: int = 200
) -> NDArray[np.uint8]:
    """Return the montage of :func:`montage_png` as an RGB image ``(y, x, 3)``, for a TIFF."""
    figure, _ = _montage_figure(volume, result, max_tiles)
    figure.set_dpi(dpi)
    canvas = figure.canvas
    canvas.draw()
    rgba = np.asarray(canvas.buffer_rgba())
    return np.ascontiguousarray(rgba[..., :3], dtype=np.uint8)


def montage_left_out(result: FieldResult, max_tiles: int | None) -> int:
    """Return how many segments a montage of at most ``max_tiles`` leaves out."""
    if max_tiles is None:
        return 0
    return max(0, len(result.segments) - max_tiles)


def _reference_lines(
    ax: Any, expectations: Expectations | None, quantity: str, vertical: bool = True
) -> None:
    if expectations is None:
        return
    lines = []
    if expectations.prediction is not None:
        lines.append(
            ("predicted", getattr(expectations.prediction, f"{quantity}_nm"), SERIES, "--")
        )
    if expectations.bead is not None:
        lines.append(
            (
                "bead predicted",
                getattr(expectations.bead.prediction, f"{quantity}_nm"),
                WARNING,
                ":",
            )
        )
    for label, value, colour, style in lines:
        if value is None or not math.isfinite(value):
            continue
        draw = ax.axvline if vertical else ax.axhline
        draw(value, color=colour, linestyle=style, linewidth=1.4, label=f"{label} {value:.0f} nm")


def histogram_png(result: FieldResult, expectations: Expectations | None = None) -> bytes | None:
    """Lateral and axial width histograms of the accepted segments."""
    accepted = result.accepted
    if not accepted:
        return None
    figure, axes = _figure(7.0, 2.8, columns=2)
    for ax, quantity in zip(axes, ("lateral", "axial"), strict=True):
        values = np.array(
            [getattr(s.measurement, f"{quantity}_fwhm_nm") for s in accepted], dtype=np.float64
        )
        values = values[np.isfinite(values)]
        if values.size:
            ax.hist(values, bins=max(5, min(25, values.size // 2)), color=GOOD, alpha=0.8)
            ax.axvline(
                float(values.mean()),
                color=INK,
                linewidth=1.2,
                label=f"mean {values.mean():.0f} nm",
            )
        _reference_lines(ax, expectations, quantity)
        ax.set_xlabel(f"{quantity} width (nm)", fontsize=8)
        ax.set_ylabel("segments", fontsize=8)
        ax.legend(fontsize=7, frameon=False)
    return _png(figure)


def _example_segments(result: FieldResult) -> list[SegmentResult]:
    accepted = sorted(
        (s for s in result.accepted if math.isfinite(s.measurement.lateral_fwhm_nm)),
        key=lambda s: s.measurement.lateral_fwhm_nm,
    )
    if not accepted:
        return []
    picks = np.linspace(0, len(accepted) - 1, min(EXAMPLE_CROSS_SECTIONS, len(accepted)))
    return [accepted[round(i)] for i in dict.fromkeys(picks)]


def cross_sections_png(result: FieldResult) -> bytes | None:
    """Draw example lateral cross-sections (low, median, and high width) with their fits."""
    examples = []
    for segment in _example_segments(result):
        stations = [
            st
            for st in segment.measurement.good
            if st.lateral is not None and st.lateral_x_um is not None and st.lateral_y is not None
        ]
        if stations:
            examples.append((segment, stations[len(stations) // 2]))
    if not examples:
        return None
    figure, axes = _figure(7.0, 2.4, columns=len(examples))
    for ax, (segment, station) in zip(axes, examples, strict=True):
        fit = station.lateral
        assert fit is not None
        assert station.lateral_x_um is not None
        x = np.asarray(station.lateral_x_um, dtype=np.float64)
        y = np.asarray(station.lateral_y, dtype=np.float64)
        ax.plot(x, y, "o", color=INK_MUTED, markersize=3, label="pixels")
        fine = np.linspace(float(x.min()), float(x.max()), 200)
        sigma = fit.fwhm / (2.0 * math.sqrt(2.0 * math.log(2.0)))
        model = (
            fit.amplitude * np.exp(-0.5 * ((fine - fit.centre) / sigma) ** 2)
            + fit.offset
            + fit.slope * (fine - fit.centre)
        )
        ax.plot(fine, model, color=GOOD, linewidth=1.5, label=f"fit {1000 * fit.fwhm:.0f} nm")
        ax.set_title(f"segment {segment.index}, s = {station.s_um:.1f} µm", fontsize=8)
        ax.set_xlabel("distance (µm)", fontsize=8)
        ax.legend(fontsize=7, frameon=False)
    axes[0].set_ylabel("counts", fontsize=8)
    return _png(figure)


def segment_detail_png(segment: SegmentResult) -> bytes:
    """One segment: a lateral cross-section with its fit, and widths along the segment (UI-01)."""
    m = segment.measurement
    figure, (left, right) = _figure(7.0, 2.6, columns=2)
    fitted = [
        st
        for st in m.stations
        if st.lateral is not None and st.lateral_x_um is not None and st.lateral_y is not None
    ]
    if fitted:
        station = fitted[len(fitted) // 2]
        fit = station.lateral
        assert fit is not None
        assert station.lateral_x_um is not None
        x = np.asarray(station.lateral_x_um, dtype=np.float64)
        y = np.asarray(station.lateral_y, dtype=np.float64)
        left.plot(x, y, "o", color=INK_MUTED, markersize=3, label="pixels")
        fine = np.linspace(float(x.min()), float(x.max()), 200)
        sigma = fit.fwhm / (2.0 * math.sqrt(2.0 * math.log(2.0)))
        model = (
            fit.amplitude * np.exp(-0.5 * ((fine - fit.centre) / sigma) ** 2)
            + fit.offset
            + fit.slope * (fine - fit.centre)
        )
        left.plot(fine, model, color=GOOD, linewidth=1.5, label=f"fit {1000 * fit.fwhm:.0f} nm")
        left.set_title(f"s = {station.s_um:.1f} µm ({station.status})", fontsize=8)
        left.legend(fontsize=7, frameon=False)
    else:
        left.text(0.5, 0.5, "no fitted station", ha="center", va="center", fontsize=8)
    left.set_xlabel("distance (µm)", fontsize=8)
    left.set_ylabel("counts", fontsize=8)
    for quantity, colour in (("lateral", GOOD), ("axial", SERIES)):
        points = [
            (st.s_um, 1000 * getattr(st, quantity).fwhm)
            for st in m.stations
            if getattr(st, quantity) is not None
        ]
        if points:
            xs, ys = np.array(points).T
            good = np.array([st.ok for st in m.stations if getattr(st, quantity) is not None])
            right.plot(xs[good], ys[good], "o", color=colour, markersize=3, label=quantity)
            right.plot(xs[~good], ys[~good], "x", color=colour, markersize=3)
    right.set_xlabel("position along segment (µm)", fontsize=8)
    right.set_ylabel("FWHM (nm; x: station not used)", fontsize=8)
    if right.lines:
        right.legend(fontsize=7, frameon=False)
    figure.suptitle(f"segment {segment.index}: {segment.status}", fontsize=9)
    return _png(figure, dpi=100)


SOURCE_STYLE = {
    "measured average": (INK_MUTED, "o", "none"),
    "measured fit": (GOOD, "", "-"),
    "predicted": (SERIES, "", "--"),
    "bead predicted": (WARNING, "", ":"),
}


def profiles_png(rows: Sequence[Mapping[str, Any]]) -> bytes | None:
    """Aligned average profiles against predicted and bead-predicted ones (THE-05)."""
    grouped: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for row in rows:
        grouped[(row["quantity"], row["source"])].append((row["position_um"], row["value"]))
    if not grouped:
        return None
    figure, axes = _figure(7.0, 2.8, columns=2)
    for ax, quantity in zip(axes, ("lateral", "axial"), strict=True):
        for source, (colour, marker, line) in SOURCE_STYLE.items():
            points = grouped.get((quantity, source))
            if not points:
                continue
            x, y = np.array(points).T
            ax.plot(
                x,
                y,
                color=colour,
                marker=marker or None,
                markersize=3,
                linestyle=line,
                linewidth=1.4,
                label=source,
            )
        ax.set_xlabel(f"{quantity} position (µm)", fontsize=8)
        ax.set_ylabel("value (peak 1)", fontsize=8)
        if ax.lines:
            ax.legend(fontsize=7, frameon=False)
    return _png(figure)


def field_dependence_png(result: FieldResult, field_size_um: tuple[float, float]) -> bytes | None:
    """Lateral width against focus depth and against distance from the field centre."""
    rows = []
    centre = np.array(field_size_um, dtype=np.float64) / 2.0
    for s in result.accepted:
        m = s.measurement
        curve = m.centreline
        middle = np.asarray(curve.position(np.array([curve.length_um / 2.0])))[0]
        rows.append((m.focus_um, float(np.hypot(*(middle - centre))), m.lateral_fwhm_nm))
    data = np.array([r for r in rows if all(math.isfinite(v) for v in r)], dtype=np.float64)
    if data.shape[0] < 2:
        return None
    figure, axes = _figure(7.0, 2.6, columns=2)
    for ax, column, label in zip(
        axes, (0, 1), ("focus depth (µm)", "distance from field centre (µm)"), strict=True
    ):
        x, y = data[:, column], data[:, 2]
        ax.plot(x, y, "o", color=GOOD, markersize=3)
        if np.ptp(x) >= MIN_TREND_RANGE_UM[column]:
            slope, intercept = np.polyfit(x, y, 1)
            line = np.array([x.min(), x.max()])
            ax.plot(
                line,
                slope * line + intercept,
                color=INK,
                linewidth=1.0,
                label=f"slope {slope:+.1f} nm/µm",
            )
            ax.legend(fontsize=7, frameon=False)
        ax.set_xlabel(label, fontsize=8)
        ax.set_ylabel("lateral width (nm)", fontsize=8)
    return _png(figure)


def pair_overview_png(
    reference_volume: NDArray[Any],
    reference: FieldResult,
    enhanced_volume: NDArray[Any],
    enhanced: FieldResult,
    pair: PairResult,
) -> bytes:
    """Both projections side by side; matched segments in colour, others grey."""
    figure, axes = _figure(7.0, 3.8, columns=2)
    matched = {
        "reference": {m.reference_index for m in pair.matches},
        "enhanced": {m.enhanced_index for m in pair.matches},
    }
    for ax, (side, volume, result) in zip(
        axes,
        (("reference", reference_volume, reference), ("enhanced", enhanced_volume, enhanced)),
        strict=True,
    ):
        image, low, high = _projection(volume)
        ax.grid(False)
        ax.imshow(image, cmap="gray", vmin=low, vmax=high, interpolation="nearest")
        shown = [s for s in result.segments if s.accepted]
        colours = {s.index: GOOD if s.index in matched[side] else INK_MUTED for s in shown}
        _draw_segments(ax, shown, result.voxel_size_um, colours)
        ax.set_title(
            f"{side}: {getattr(pair, side).name} ({len(matched[side])} matched)", fontsize=8
        )
        ax.set_xticks([])
        ax.set_yticks([])
    return _png(figure)


def ratio_png(pair: PairResult) -> bytes | None:
    """Plot reference width against enhanced width of each matched segment (REP-02)."""
    if not pair.matches:
        return None
    figure, axes = _figure(7.0, 3.0, columns=2)
    for ax, quantity, improvement, predicted in zip(
        axes,
        ("lateral", "axial"),
        (pair.lateral, pair.axial),
        (pair.predicted_lateral, pair.predicted_axial),
        strict=True,
    ):
        ref = np.array([getattr(m, f"reference_{quantity}_nm") for m in pair.matches])
        enh = np.array([getattr(m, f"enhanced_{quantity}_nm") for m in pair.matches])
        ok = np.isfinite(ref) & np.isfinite(enh)
        if not ok.any():
            continue
        ax.plot(enh[ok], ref[ok], "o", color=GOOD, markersize=4, label="matched segments")
        top = float(max(ref[ok].max(), enh[ok].max())) * 1.1
        line = np.array([0.0, top])
        ax.plot(line, line, color=INK_MUTED, linewidth=1.0, label="no improvement")
        if improvement is not None:
            ax.plot(
                line,
                improvement.factor * line,
                color=INK,
                linewidth=1.2,
                label=f"measured ×{improvement.factor:.2f}",
            )
        if predicted is not None and math.isfinite(predicted):
            ax.plot(
                line,
                predicted * line,
                color=SERIES,
                linestyle="--",
                linewidth=1.2,
                label=f"predicted ×{predicted:.2f}",
            )
        ax.set_xlim(0, top / max(1.0, improvement.factor if improvement else 1.0) * 1.05)
        ax.set_ylim(0, top)
        ax.set_xlabel(f"enhanced {quantity} width (nm)", fontsize=8)
        ax.set_ylabel(f"reference {quantity} width (nm)", fontsize=8)
        ax.legend(fontsize=7, frameon=False)
    return _png(figure)


def bar_png(
    labels: Sequence[str],
    values: Sequence[Sequence[float | None]],
    names: Sequence[str],
    ylabel: str,
) -> bytes | None:
    """Draw grouped bars, e.g. measured, predicted, and bead-predicted width per configuration."""
    if not labels:
        return None
    figure, (ax,) = _figure(7.0, 3.2)
    x = np.arange(len(labels), dtype=np.float64)
    width = 0.8 / max(1, len(names))
    for i, (name, colour) in enumerate(
        zip(names, (GOOD, SERIES, WARNING, INK_MUTED), strict=False)
    ):
        heights = [np.nan if v[i] is None else float(v[i]) for v in values]  # type: ignore[arg-type]
        ax.bar(x + (i - (len(names) - 1) / 2) * width, heights, width, color=colour, label=name)
    ax.set_xticks(x, [_wrap(label) for label in labels], fontsize=6)
    ax.set_ylabel(ylabel, fontsize=8)
    ax.legend(fontsize=7, frameon=False)
    return _png(figure)


def _wrap(label: str) -> str:
    return label.replace(" / ", "\n")


__all__ = [
    "FigureError",
    "bar_png",
    "cross_sections_png",
    "field_dependence_png",
    "histogram_png",
    "overview_png",
    "pair_overview_png",
    "profiles_png",
    "ratio_png",
    "reason_colours",
    "segment_detail_png",
]
