"""Exposure and laser power of each channel, read from the image file (IMP-12).

PSFWidget reads the camera exposure, pixel dwell time, and accumulation that
apply to the whole acquisition. It leaves out the laser power, which files
store per laser line, and exposures that differ between channels. This module
fills those in, and only where the file states them for the channel:

========  =====================================================================
ND2       ``Power`` of the laser line that is on, and ``Exposure``, in the
          channel's plane of the NIS-Elements description
OME-TIFF  the same text when NIS-Elements exported the file; else the channel's
          ``LightSourceSettings`` attenuation and its planes' exposure times
LIF       ``IntensityDev`` of the laser line in the channel's scan settings
CZI       ``Intensity`` of the channel's light source, where it is in percent
========  =====================================================================

With several lines on, the power is that of the line PSFWidget found to excite
the channel. Anything else (no such line, two values, a unit other than
percent) leaves the value blank. Values given by the profile or the user are
kept. Laser power is the instrument's setting (percent, as its software shows
it), not power at the sample.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree
from xml.etree.ElementTree import Element

if TYPE_CHECKING:
    from psfwidget.io import ChannelMetadata, ImageStack

LINE_TOLERANCE_NM = 2.0
"""Largest difference between a laser line and the channel's excitation."""

_PLANE = re.compile(r"^\s*Plane #\d+:\s*$", re.MULTILINE)
_NAME = re.compile(r"^\s*Name:\s*(.+?)\s*$", re.MULTILINE)
_LINE_ON = re.compile(
    r"Line:\s*\d+;\s*ExW:\s*([\d.]+);[^\n]*?\bPower:\s*([\d.]+)\s*;[^\n]*?(?<=;)\s*On\b"
)
_ANY_LINE_ON = re.compile(r"Line:\s*\d+;[^\n]*;\s*On\b")
_EXPOSURE = re.compile(r"Exposure:\s*([\d.]+)\s*(msec|ms|usec|us|µs|s)\b", re.IGNORECASE)
_PERCENT = re.compile(r"([\d.]+)\s*%")
_TEXT_MS = {"s": 1000.0, "ms": 1.0, "msec": 1.0, "us": 1e-3, "usec": 1e-3, "µs": 1e-3}
_OME_MS = {"s": 1000.0, "ms": 1.0, "µs": 1e-3, "us": 1e-3, "ns": 1e-6}


@dataclass(frozen=True)
class ChannelLight:
    """What a file says about one channel's light."""

    lines: tuple[tuple[float | None, float | None], ...] = ()
    """Light sources that are on: wavelength (nm) and power, ``None`` if not stated."""
    exposure_ms: float | None = None
    note: str = ""
    """Where the power was read."""


def _number(text: str | None) -> float | None:
    try:
        value = float(text) if text else None
    except ValueError:
        return None
    return value if value is not None and 0 <= value < float("inf") else None


def _single(values: Sequence[float]) -> float | None:
    """Return the value if all agree within 0.1%, else ``None``."""
    if values and all(abs(v - values[0]) <= 1e-3 * values[0] for v in values):
        return values[0]
    return None


def light_from_nikon_text(text: str) -> dict[str, ChannelLight]:
    """Return the light of each channel, by name, from a NIS-Elements description."""
    text = text.replace("\r\n", "\n")
    found: dict[str, ChannelLight] = {}
    for block in _PLANE.split(text)[1:]:
        name = _NAME.search(block)
        if name is None:
            continue
        lines = [(_number(w), _number(p)) for w, p in _LINE_ON.findall(block)]
        # A line that is on without a readable power still counts as a line.
        lines += [(None, None)] * (len(_ANY_LINE_ON.findall(block)) - len(lines))
        exposures = [float(v) * _TEXT_MS[u.lower()] for v, u in _EXPOSURE.findall(block)]
        light = ChannelLight(
            tuple(lines),
            _single(exposures) or None,
            "as written in the NIS-Elements description, which gives no unit",
        )
        # Two planes of one name that differ do not say which is the channel's.
        known = found.setdefault(name.group(1), light)
        if known != light:
            found[name.group(1)] = ChannelLight()
    return found


def light_from_czi(root: Element, n_channels: int) -> list[ChannelLight]:
    """Return the light of each channel from a CZI file's metadata."""
    base = root.find("./Metadata")
    channels = (root if base is None else base).findall(
        "./Information/Image/Dimensions/Channels/Channel"
    )
    if len(channels) != n_channels:
        return []
    found = []
    for channel in channels:
        lines = []
        for source in channel.iterfind("./LightSourcesSettings/LightSourceSettings"):
            # The unit is part of the text; it can also be volts.
            power = _PERCENT.fullmatch((source.findtext("./Intensity") or "").strip())
            lines.append(
                (_number(source.findtext("./Wavelength")), _number(power[1]) if power else None)
            )
        found.append(ChannelLight(tuple(lines), note="% intensity in ZEN"))
    return found


def light_from_lif(image: Element, n_channels: int) -> list[ChannelLight]:
    """Return the light of each channel from a LIF image's settings.

    As in PSFWidget, the channels are the active detectors of the sequential
    scans in order, or else of the main settings.
    """
    setting = "ATLConfocalSettingDefinition"
    hardware = image.find("./Data/Image/Attachment[@Name='HardwareSetting']")
    if hardware is None:
        return []
    sequence = hardware.findall(f"./LDM_Block_Sequential/LDM_Block_Sequential_List/{setting}")
    main = hardware.find(setting)
    for blocks in (sequence, [] if main is None else [main]):
        found = []
        for block in blocks:
            lines = {
                (_number(line.get("LaserLine")), power)
                for line in block.iter("LaserLineSetting")
                if (power := _number(line.get("IntensityDev")))
            }
            light = ChannelLight(tuple(sorted(lines, key=str)), note="% intensity in LAS X")
            active = [d for d in block.iter("Detector") if d.get("IsActive") == "1"]
            found += [light] * len(active)
        if len(found) == n_channels:
            return found
    return []


def light_from_ome(
    xml: str, series: int, n_channels: int
) -> tuple[list[ChannelLight], dict[str, ChannelLight]]:
    """Return the light of each channel from OME-XML, by index and by channel name."""
    root = ElementTree.fromstring(xml)
    for element in root.iter():
        element.tag = element.tag.rpartition("}")[2]
    notes = [
        annotation.findtext("./Value") or ""
        for annotation in root.iterfind("./StructuredAnnotations/CommentAnnotation")
        if annotation.get("Namespace") == "ND2"
    ]
    named = light_from_nikon_text("\n".join(notes))
    images = root.findall("./Image")
    pixels = images[series].find("./Pixels") if series < len(images) else None
    channels = [] if pixels is None else pixels.findall("./Channel")
    if pixels is None or len(channels) != n_channels:
        return [], named
    exposures: dict[str, list[float]] = {}
    for plane in pixels.iterfind("./Plane"):
        value = _number(plane.get("ExposureTime"))
        factor = _OME_MS.get(plane.get("ExposureTimeUnit", "s"))
        if value and factor:
            exposures.setdefault(plane.get("TheC", ""), []).append(value * factor)
    found = []
    for index, channel in enumerate(channels):
        lines: list[tuple[float | None, float | None]] = []
        for source in channel.iterfind("./LightSourceSettings"):
            blocked = _number(source.get("Attenuation"))
            power = (
                round(100.0 * (1.0 - blocked), 6) if blocked is not None and blocked <= 1 else None
            )
            lines.append((_number(source.get("Wavelength")), power))
        found.append(
            ChannelLight(
                tuple(lines),
                _single(exposures.get(str(index), [])),
                "% of full power, from the OME attenuation",
            )
        )
    return found, named


def read_light(
    path: Path, series: int, n_channels: int
) -> tuple[list[ChannelLight], dict[str, ChannelLight]]:
    """Return what a file says about each channel's light, by index and by channel name."""
    suffix = path.suffix.lower()
    if suffix == ".nd2":
        import nd2

        with nd2.ND2File(path) as nd2_file:
            info = nd2_file.text_info or {}
        return [], light_from_nikon_text(
            "\n".join(str(info.get(key) or "") for key in ("description", "capturing"))
        )
    if suffix == ".czi":
        import czifile

        with czifile.CziFile(path) as czi_file:
            root = czi_file.xml_element
        return ([] if root is None else light_from_czi(root, n_channels)), {}
    if suffix == ".lif":
        import liffile

        with liffile.LifFile(path) as lif_file:
            return light_from_lif(lif_file.images[series].xml_element, n_channels), {}
    import tifffile

    with tifffile.TiffFile(path) as tiff_file:
        xml = tiff_file.ome_metadata if tiff_file.is_ome else None
    return light_from_ome(xml, series, n_channels) if xml else ([], {})


def _power(light: ChannelLight, excitation_nm: float | None) -> tuple[float, str] | None:
    """Return the power of the line that excites the channel, and a note; ``None`` if unsure."""
    lines = light.lines
    if len(lines) > 1:
        if excitation_nm is None:
            return None
        lines = tuple(
            line
            for line in lines
            if line[0] is not None and abs(line[0] - excitation_nm) <= LINE_TOLERANCE_NM
        )
    if len(lines) != 1:
        return None
    ((wavelength, power),) = lines
    if power is None:
        return None
    line_text = "" if wavelength is None else f"{wavelength:g} nm line, "
    return power, line_text + light.note


def fill_channel(channel: ChannelMetadata, light: ChannelLight) -> ChannelMetadata:
    """Return a channel with the exposure and laser power it lacks, where the file has them."""
    from psfwidget.io import Sourced

    if channel.exposure_ms is None and light.exposure_ms is not None:
        channel = replace(
            channel, exposure_ms=Sourced(light.exposure_ms, "file", "exposure of this channel")
        )
    excitation = None if channel.excitation_nm is None else channel.excitation_nm.value
    power = _power(light, excitation)
    if channel.laser_power is None and power is not None:
        channel = replace(channel, laser_power=Sourced(power[0], "file", power[1]))
    return channel


def with_light(stack: ImageStack) -> tuple[ImageStack, list[str]]:
    """Return a stack with the exposure and laser power its file states (IMP-12).

    These values describe the image and are not needed to measure it, so a file
    whose settings cannot be read gives a warning, not an error.
    """
    source = stack.provenance
    try:
        by_index, by_name = read_light(source.path, source.series_index, stack.n_channels)
    except Exception as exc:
        return stack, [
            f"exposure and laser power could not be read: {type(exc).__name__}: {exc} (IMP-12)"
        ]
    channels = []
    for channel in stack.metadata.channels:
        # A name the user gave does not identify the channel in the file.
        if channel.name is not None and channel.name.source == "file":
            channel = fill_channel(channel, by_name.get(channel.name.value, ChannelLight()))
        if by_index:
            channel = fill_channel(channel, by_index[channel.index])
        channels.append(channel)
    return stack.with_metadata(replace(stack.metadata, channels=tuple(channels))), []


__all__ = [
    "LINE_TOLERANCE_NM",
    "ChannelLight",
    "fill_channel",
    "light_from_czi",
    "light_from_lif",
    "light_from_nikon_text",
    "light_from_ome",
    "read_light",
    "with_light",
]
