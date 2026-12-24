"""Channel roles, processing state, and raw-image links (IMP-03, IMP-05, IMP-07).

PSFWidget reads the file and its metadata; this module decides which channel
holds tubulin (and, optionally, the nucleus and actin), what processing the
image has had, and where saturation is judged.

Channel roles are found, in order, from the user's choice, the microtubule
profile's ``[roles]`` (by PSFWidget channel preset, index, or name), the
emission wavelength (tubulin 500–540 nm by default), or the channel name.
The profile's role emission (the cell dye) replaces the instrument profile's,
which describes the bead dye.

The processing state comes from the user, else the profile's
``[[processing]]`` rule that matches the image's resolution enhancement and
modality, else the metadata alone: no enhancement is taken for raw data; an
enhancement with no rule is *unknown processing*, which gives a warning.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from psfwidget.io import AcquisitionMetadata, ChannelMetadata

    from microtubulewidget.profiles import MicrotubuleProfile, Role

RoleSource = Literal["user", "profile", "emission", "name", "only channel"]
TUBULIN_BAND_NM = (500.0, 540.0)
"""Default emission window of the tubulin channel (BODIPY FL, Alexa 488, FITC)."""
NUCLEUS_BAND_NM = (420.0, 480.0)
ACTIN_BAND_NM = (590.0, 640.0)
_NAME_HINTS = {
    "tubulin": ("tubulin", "bodipy", "fitc", "488", "gfp", "egfp", "green"),
    "nucleus": ("dapi", "hoechst", "nucle", "405", "blue"),
    "actin": ("phalloidin", "actin", "texas", "568", "594", "red", "orange"),
}
_BANDS = {"tubulin": TUBULIN_BAND_NM, "nucleus": NUCLEUS_BAND_NM, "actin": ACTIN_BAND_NM}


class ChannelRoleError(ValueError):
    """The tubulin channel cannot be identified, or a role is contradictory."""


@dataclass(frozen=True)
class RoleAssignment:
    """The channel of one role and how it was found."""

    role: str
    index: int
    source: RoleSource
    note: str = ""


@dataclass(frozen=True)
class ChannelRoles:
    """Channels of the tubulin, nucleus, and actin roles (IMP-03)."""

    tubulin: RoleAssignment
    nucleus: RoleAssignment | None = None
    actin: RoleAssignment | None = None

    def as_dict(self) -> dict[str, dict[str, Any]]:
        """Plain data for the run record."""
        return {
            a.role: {"channel": a.index, "source": a.source, "note": a.note}
            for a in (self.tubulin, self.nucleus, self.actin)
            if a is not None
        }


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _value(item: Any) -> Any:
    return None if item is None else item.value


def _profile_match(channel: ChannelMetadata, role: Role, profile: MicrotubuleProfile) -> bool:
    if role.index is not None and channel.index != role.index:
        return False
    if role.channel is not None:
        preset_id = _value(channel.preset_id)
        if preset_id is None:
            # PSFWidget assigns presets from the file's own metadata; a channel
            # whose identifying values were entered by the user is matched here.
            preset = next((c for c in profile.instrument.channels if c.id == role.channel), None)
            if preset is None or not preset.matches(channel):
                return False
        elif preset_id != role.channel:
            return False
    if role.name is not None:
        name = _value(channel.name)
        if name is None or _squash(role.name) not in _squash(str(name)):
            return False
    return True


def _by_emission(channels: tuple[ChannelMetadata, ...], band: tuple[float, float]) -> list[int]:
    return [
        c.index
        for c in channels
        if _value(c.emission_nm) is not None and band[0] <= float(_value(c.emission_nm)) <= band[1]
    ]


def tubulin_candidates(metadata: AcquisitionMetadata) -> list[int]:
    """Return the channels that look like tubulin: by emission, else by name (IMP-03).

    An Airyscan file with confocal and Airyscan-processed channels has two.
    """
    return _by_emission(metadata.channels, TUBULIN_BAND_NM) or _by_name(
        metadata.channels, "tubulin"
    )


def _by_name(channels: tuple[ChannelMetadata, ...], role: str) -> list[int]:
    hints = _NAME_HINTS[role]
    found = []
    for c in channels:
        name = _value(c.name)
        if name is not None and any(h in _squash(str(name)) for h in hints):
            found.append(c.index)
    return found


def _find(
    role: str,
    metadata: AcquisitionMetadata,
    profile: MicrotubuleProfile | None,
    requested: int | None,
    band: tuple[float, float],
    taken: set[int],
) -> RoleAssignment | None:
    channels = metadata.channels
    count = len(channels)
    if requested is not None:
        if not 0 <= requested < count:
            raise ChannelRoleError(f"{role} channel {requested} does not exist ({count} channels)")
        return RoleAssignment(role, requested, "user")
    spec = profile.roles.get(role) if profile is not None else None
    if spec is not None and profile is not None:
        matches = [c.index for c in channels if _profile_match(c, spec, profile)]
        if len(matches) == 1:
            return RoleAssignment(role, matches[0], "profile", f"profile {profile.id}")
        if len(matches) > 1:
            raise ChannelRoleError(
                f"profile role {role} matches channels {matches}; choose one with --{role}"
            )
        if role == "tubulin":
            raise ChannelRoleError(
                f"no channel matches the profile's tubulin role ({spec}); "
                "choose one with --tubulin"
            )
        return None
    if role == "tubulin" and count == 1:
        return RoleAssignment(role, 0, "only channel")
    candidates = [i for i in _by_emission(channels, band) if i not in taken]
    if len(candidates) == 1:
        return RoleAssignment(role, candidates[0], "emission", f"{band[0]:g}–{band[1]:g} nm")
    names = [i for i in _by_name(channels, role) if i not in taken]
    if len(names) == 1:
        return RoleAssignment(role, names[0], "name")
    if role == "tubulin":
        raise ChannelRoleError(
            f"cannot tell the tubulin channel among {count} channels "
            f"(emission in {band[0]:g}–{band[1]:g} nm: {candidates or 'none'}); "
            "give --tubulin or a profile with [roles]"
        )
    return None


def assign_roles(
    metadata: AcquisitionMetadata,
    profile: MicrotubuleProfile | None = None,
    *,
    tubulin: int | None = None,
    nucleus: int | None = None,
    actin: int | None = None,
    tubulin_band_nm: tuple[float, float] = TUBULIN_BAND_NM,
) -> ChannelRoles:
    """Identify the role channels of a stack (IMP-03).

    Raises
    ------
    ChannelRoleError
        If the tubulin channel cannot be identified, or two roles share a channel.
    """
    found = _find("tubulin", metadata, profile, tubulin, tubulin_band_nm, set())
    assert found is not None  # _find raises for tubulin
    taken = {found.index}
    helpers: dict[str, RoleAssignment | None] = {}
    for role, requested in (("nucleus", nucleus), ("actin", actin)):
        helper = _find(role, metadata, profile, requested, _BANDS[role], taken)
        if helper is not None:
            if helper.index in taken:
                raise ChannelRoleError(f"{role} and another role share channel {helper.index}")
            taken.add(helper.index)
        helpers[role] = helper
    return ChannelRoles(found, helpers["nucleus"], helpers["actin"])


def apply_role_emission(
    metadata: AcquisitionMetadata, roles: ChannelRoles, profile: MicrotubuleProfile | None
) -> AcquisitionMetadata:
    """Set each role channel's emission to the profile's cell dye (IMP-03).

    The instrument profile's emission is that of the bead dye; values entered
    by the user are kept.
    """
    if profile is None:
        return metadata
    from psfwidget.io import Sourced

    channels = list(metadata.channels)
    for assignment in (roles.tubulin, roles.nucleus, roles.actin):
        if assignment is None:
            continue
        spec = profile.roles.get(assignment.role)
        if spec is None or spec.emission_nm is None:
            continue
        channel = channels[assignment.index]
        if channel.emission_nm is not None and channel.emission_nm.source == "user":
            continue
        channels[assignment.index] = replace(
            channel,
            emission_nm=Sourced(
                spec.emission_nm,
                "profile",
                f"{assignment.role} dye in microtubule profile {profile.id}",
            ),
        )
    return replace(metadata, channels=tuple(channels))


_CHANNEL_PROBLEM = re.compile(r"for channel (\d+)\b")


def analysis_problems(problems: list[str], channel: int) -> list[str]:
    """Keep the reasons a stack cannot be analysed that concern ``channel`` (IMP-06).

    PSFWidget's ``ImageStack.problems`` asks for the optics of every channel,
    as every channel holds beads; here only the measured channel needs them.
    """
    kept = []
    for problem in problems:
        found = _CHANNEL_PROBLEM.search(problem)
        if found is None or int(found.group(1)) == channel:
            kept.append(problem)
    return kept


# ---------------------------------------------------------------- processing

ProcessingSource = Literal["user", "profile", "file", "unknown"]


@dataclass(frozen=True)
class ProcessingState:
    """What has been done to an image's intensities (IMP-05)."""

    id: str
    """Profile processing id, ``"raw"``, or ``"unknown"``."""
    description: str
    enhancement: str | None
    """Resolution enhancement from the metadata, e.g. ``"Airyscan"``."""
    source: ProcessingSource
    raw_required: bool = False
    """Intensities are changed, so saturation should be judged on the raw image."""

    @property
    def is_raw(self) -> bool:
        """Whether the intensities are as recorded by the detector."""
        return self.id == "raw" or (self.enhancement is None and not self.raw_required)

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "id": self.id,
            "description": self.description,
            "enhancement": self.enhancement,
            "source": self.source,
            "raw_required": self.raw_required,
        }


def processing_state(
    metadata: AcquisitionMetadata,
    profile: MicrotubuleProfile | None = None,
    requested: str | None = None,
) -> tuple[ProcessingState, list[str]]:
    """Return the processing state of an image and any warnings (IMP-05).

    ``requested`` is a profile processing id, or free text describing the
    processing when there is no profile.
    """
    enhancement = _value(metadata.resolution_enhancement)
    enhancement = str(enhancement) if enhancement else None
    modality = _value(metadata.modality)
    modality = None if modality is None else str(getattr(modality, "value", modality))
    if requested is not None:
        if profile is not None and any(r.id == requested for r in profile.processing):
            rule = profile.processing_rule(requested)
            return ProcessingState(
                rule.id, rule.description, enhancement, "user", rule.raw_required
            ), []
        raw = requested.strip().lower() == "raw"
        return ProcessingState(
            "raw" if raw else requested,
            "unprocessed" if raw else requested,
            enhancement,
            "user",
            raw_required=not raw and enhancement is not None,
        ), []
    if profile is not None:
        matched = profile.match_processing(enhancement, modality)
        if matched is not None:
            return ProcessingState(
                matched.id, matched.description, enhancement, "profile", matched.raw_required
            ), []
    if enhancement is None:
        return ProcessingState("raw", "no resolution enhancement in metadata", None, "file"), []
    return ProcessingState(
        "unknown", f"{enhancement}, processing not recorded", enhancement, "unknown", True
    ), [
        f"processing of this {enhancement} image is unknown: give it with --processing or "
        "a [[processing]] rule in the profile (IMP-05)"
    ]


# ---------------------------------------------------------------- raw link


def raw_saturated_voxels(
    raw: NDArray[np.generic], shape: tuple[int, ...], level: float | None
) -> NDArray[np.bool_]:
    """Return the saturated voxels of a raw stack for a processed one (IMP-07).

    Raises
    ------
    ValueError
        If the raw stack has no saturation level (floating-point data) or a
        different shape from the processed one.
    """
    if level is None:
        raise ValueError("the raw image has floating-point data: no saturation level")
    if raw.shape != shape:
        raise ValueError(
            f"raw image {raw.shape} does not match the processed image {shape} (z, y, x); "
            "it must be the same field, sampling, and size"
        )
    return np.asarray(np.asarray(raw) >= level, dtype=np.bool_)


def saturation_note(state: ProcessingState, raw_linked: bool) -> str | None:
    """Return the report's note on where saturation was judged, if any (IMP-07)."""
    if raw_linked:
        return None
    if state.raw_required or not state.is_raw:
        return (
            "saturation was judged on processed data; link the raw acquisition "
            "(--raw) to check it on detector counts (IMP-07)"
        )
    return None


LIGHT_SETTINGS: dict[str, tuple[str, str]] = {
    "exposure_ms": ("Exposure", "ms"),
    "dwell_us": ("Pixel dwell time", "µs"),
    "accumulation": ("Accumulation", ""),
    "detector_gain": ("Detector gain", ""),
    "laser_power": ("Laser power", ""),
}
"""Settings that change the signal without the instrument changing (IMP-12): label and unit.

The names are PSFWidget's. Gain and laser power are in the instrument's own units."""


def light_settings(inputs: Mapping[str, Any]) -> dict[str, Mapping[str, Any] | None]:
    """Return the measured channel's :data:`LIGHT_SETTINGS` from a run or session's inputs.

    A setting that is not known is ``None``, as are all of them in results made
    before they were recorded.
    """
    channels = (inputs.get("metadata") or {}).get("channels") or []
    channel: Mapping[str, Any] = next(
        (c for c in channels if c.get("index") == inputs.get("channel")), {}
    )
    return {key: channel.get(key) for key in LIGHT_SETTINGS}


def light_values(inputs: Mapping[str, Any]) -> tuple[Any, ...]:
    """Return the values of :func:`light_settings`, ``None`` where not known."""
    return tuple(None if v is None else v["value"] for v in light_settings(inputs).values())


def metadata_summary(metadata: AcquisitionMetadata) -> Mapping[str, Any]:
    """Values and sources of the metadata the analysis uses (IMP-04, IMP-06)."""

    def item(value: Any) -> Any:
        if value is None:
            return None
        v = getattr(value.value, "value", value.value)
        return {"value": v, "source": value.source, "note": value.note}

    return {
        "voxel_um": [
            item(metadata.voxel_z_um),
            item(metadata.voxel_y_um),
            item(metadata.voxel_x_um),
        ],
        "numerical_aperture": item(metadata.numerical_aperture),
        "immersion_ri": item(metadata.immersion_ri),
        "modality": item(metadata.modality),
        "resolution_enhancement": item(metadata.resolution_enhancement),
        "objective": item(metadata.objective_name),
        "channels": [
            {
                "index": c.index,
                "name": item(c.name),
                "preset": item(c.preset_id),
                "excitation_nm": item(c.excitation_nm),
                "emission_nm": item(c.emission_nm),
                "pinhole_airy": item(c.pinhole_airy),
                **{key: item(getattr(c, key)) for key in LIGHT_SETTINGS},
            }
            for c in metadata.channels
        ],
    }


__all__ = [
    "LIGHT_SETTINGS",
    "TUBULIN_BAND_NM",
    "ChannelRoleError",
    "ChannelRoles",
    "ProcessingState",
    "RoleAssignment",
    "analysis_problems",
    "apply_role_emission",
    "assign_roles",
    "light_settings",
    "light_values",
    "metadata_summary",
    "processing_state",
    "raw_saturated_voxels",
    "saturation_note",
    "tubulin_candidates",
]
