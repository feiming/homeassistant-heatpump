"""Panasonic S2403PU3H-1: encoder output against frames from the real remote.

The expected state frames come from hair_wigs/panasonic-captured.wig.json,
which was built from ESPHome captures of the unit's own remote.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from custom_components.heatpump_infrared import climate as climate_mod
from custom_components.heatpump_infrared.climate import HeatpumpIRClimate
from custom_components.heatpump_infrared.ir import create_model
from custom_components.heatpump_infrared.ir.base import (
    FAN_1, FAN_2, FAN_3, FAN_4, FAN_5, FAN_AUTO,
    MODE_COOL, MODE_DRY, MODE_FAN, MODE_HEAT,
    POWER_OFF, POWER_ON,
    VDIR_DOWN, VDIR_MDOWN, VDIR_MIDDLE, VDIR_MUP, VDIR_SWING, VDIR_UP,
)

HVACMode = climate_mod.HVACMode

_MODE = {"cool": MODE_COOL, "dry": MODE_DRY, "fan_only": MODE_FAN}
_FAN = {
    "auto": FAN_AUTO, "low": FAN_1, "medium_low": FAN_2,
    "medium": FAN_3, "medium_high": FAN_4, "high": FAN_5,
}
_VANE = {
    "auto": VDIR_SWING, "highest": VDIR_UP, "high": VDIR_MUP,
    "middle": VDIR_MIDDLE, "low": VDIR_MDOWN, "lowest": VDIR_DOWN,
}

# (mode, fan, vane, temp, preset, captured state frame)
CAPTURED = [
    ("cool", "auto", "auto", 16, None, "02 20 E0 04 00 39 20 80 AF 00 00 0E E0 00 00 89 00 00 05"),
    ("cool", "auto", "auto", 16.5, None, "02 20 E0 04 00 39 21 80 AF 00 00 0E E0 00 00 89 00 00 06"),
    ("cool", "auto", "auto", 30, None, "02 20 E0 04 00 39 3C 80 AF 00 00 0E E0 00 00 89 00 00 21"),
    ("cool", "low", "auto", 24, None, "02 20 E0 04 00 39 30 80 3F 00 00 0E E0 00 00 89 00 00 A5"),
    ("cool", "medium_low", "highest", 24, None, "02 20 E0 04 00 39 30 80 41 00 00 0E E0 00 00 89 00 00 A7"),
    ("cool", "medium", "high", 24, None, "02 20 E0 04 00 39 30 80 52 00 00 0E E0 00 00 89 00 00 B8"),
    ("cool", "medium_high", "middle", 24, None, "02 20 E0 04 00 39 30 80 63 00 00 0E E0 00 00 89 00 00 C9"),
    ("cool", "high", "low", 24, None, "02 20 E0 04 00 39 30 80 74 00 00 0E E0 00 00 89 00 00 DA"),
    ("cool", "auto", "lowest", 24, None, "02 20 E0 04 00 39 30 80 A5 00 00 0E E0 00 00 89 00 00 0B"),
    ("cool", "auto", "auto", 22.5, None, "02 20 E0 04 00 39 2D 80 AF 00 00 0E E0 00 00 89 00 00 12"),
    ("dry", "auto", "auto", 24, None, "02 20 E0 04 00 29 30 80 AF 00 00 0E E0 00 00 89 00 00 05"),
    ("dry", "low", "middle", 18.5, None, "02 20 E0 04 00 29 25 80 33 00 00 0E E0 00 00 89 00 00 7E"),
    ("fan_only", "high", "lowest", 22, None, "02 20 E0 04 00 69 36 80 75 00 00 0E E0 00 00 89 00 00 11"),
    ("fan_only", "auto", "auto", 18, None, "02 20 E0 04 00 69 36 80 AF 00 00 0E E0 00 00 89 00 00 4B"),
    ("cool", "auto", "auto", 24, "nanoe_x", "02 20 E0 04 00 39 30 80 AF 00 00 0E E0 00 00 89 00 04 19"),
    ("dry", "medium", "high", 20, "nanoe_x", "02 20 E0 04 00 29 28 80 52 00 00 0E E0 00 00 89 00 04 A4"),
]

# The remote's off press: cool 24 °C, fan auto, vane 2, nanoe X on.
CAPTURED_OFF = "02 20 E0 04 00 38 30 80 A2 00 00 0E E0 00 00 89 00 04 0B"


def _decode(timings):
    """Split raw timings into frames of LSB-first bytes."""
    frames, bits = [], []
    for i in range(0, len(timings) - 1, 2):
        mark, space = timings[i], -timings[i + 1]
        if mark > 2500:
            bits = []
            continue
        if space > 5000:
            frames.append(bits)
            bits = []
            continue
        bits.append(1 if space > 800 else 0)
    if len(timings) % 2:
        frames.append(bits)
    return [
        bytes(sum(b[k * 8 + j] << j for j in range(8)) for k in range(len(b) // 8))
        for b in frames
    ]


@pytest.fixture
def model():
    return create_model("panasonic_pu3h")


@pytest.mark.parametrize("mode,fan,vane,temp,preset,expected", CAPTURED)
def test_matches_captured_frame(model, mode, fan, vane, temp, preset, expected):
    cmd = model.get_command(
        power=POWER_ON, mode=_MODE[mode], fan=_FAN[fan], temp=temp,
        swing_v=_VANE[vane], preset=preset,
    )
    frames = _decode(cmd.get_raw_timings())
    assert frames[0].hex(" ").upper() == "02 20 E0 04 00 00 00 06"
    assert frames[1].hex(" ").upper() == expected


def test_matches_captured_off(model):
    cmd = model.get_command(
        power=POWER_OFF, mode=MODE_COOL, fan=FAN_AUTO, temp=24,
        swing_v=VDIR_MUP, preset="nanoe_x",
    )
    assert _decode(cmd.get_raw_timings())[1].hex(" ").upper() == CAPTURED_OFF


def test_unsupported_mode_falls_back_to_cool(model):
    heat = model.state_bytes(POWER_ON, MODE_HEAT, FAN_AUTO, 24)
    cool = model.state_bytes(POWER_ON, MODE_COOL, FAN_AUTO, 24)
    assert heat == cool


def test_temperature_clamped(model):
    assert model.state_bytes(POWER_ON, MODE_COOL, FAN_AUTO, 10)[6] == 0x20
    assert model.state_bytes(POWER_ON, MODE_COOL, FAN_AUTO, 35)[6] == 0x3C


# ── climate entity ──────────────────────────────────────────────────────────


class _Entry:
    entry_id = "pu3h"
    data = {}
    options = {}


class _RecordingModel:
    """Wraps the real model and records the keyword arguments it is sent."""

    def __init__(self):
        self._model = create_model("panasonic_pu3h")
        self.calls = []

    def __getattr__(self, name):
        return getattr(self._model, name)

    def get_command(self, **kwargs):
        self.calls.append(kwargs)
        return self._model.get_command(**kwargs)


def _entity():
    model = _RecordingModel()
    entity = HeatpumpIRClimate(_Entry(), model, "infrared.test")
    entity.async_write_ha_state = lambda: None
    return entity, model


def test_entity_exposes_model_capabilities():
    entity, _ = _entity()
    assert entity._attr_hvac_modes == [
        HVACMode.OFF, HVACMode.COOL, HVACMode.DRY, HVACMode.FAN_ONLY
    ]
    assert entity._attr_target_temperature_step == 0.5
    assert entity._attr_fan_modes == [
        "auto", "low", "medium_low", "medium", "medium_high", "high"
    ]
    assert entity._attr_swing_modes == [
        "auto", "highest", "high", "middle", "low", "lowest"
    ]
    assert entity._attr_swing_mode == "auto"
    assert entity._attr_preset_modes == ["none", "nanoe_x"]


def test_entity_sends_half_degrees_vane_and_preset():
    entity, model = _entity()
    asyncio.run(entity.async_set_hvac_mode(HVACMode.COOL))
    asyncio.run(entity.async_set_temperature(temperature=22.5))
    asyncio.run(entity.async_set_swing_mode("lowest"))
    asyncio.run(entity.async_set_preset_mode("nanoe_x"))
    last = model.calls[-1]
    assert last["temp"] == 22.5
    assert last["swing_v"] == VDIR_DOWN
    assert last["preset"] == "nanoe_x"

    asyncio.run(entity.async_set_preset_mode("none"))
    assert model.calls[-1]["preset"] is None


def test_turn_on_picks_cool():
    entity, model = _entity()
    asyncio.run(entity.async_turn_on())
    assert entity._attr_hvac_mode == HVACMode.COOL
    assert model.calls[-1]["mode"] == MODE_COOL


# ── full regression against every captured code ────────────────────────────
#
# tests/fixtures/panasonic_pu3h_captured.json.gz holds the decoded frames of
# every code in the captured wig (rebuild with scripts/build_pu3h_fixture.py).

import gzip
import json

_FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "panasonic_pu3h_captured.json.gz"
)


@pytest.fixture(scope="module")
def captured():
    with gzip.open(_FIXTURE, "rt") as fh:
        return json.load(fh)


def test_fixture_covers_full_lattice(captured):
    """Every mode/fan/vane/temperature/preset combination is present once."""
    keys = {tuple(cell[:5]) for cell in captured["cells"]}
    assert len(keys) == len(captured["cells"])
    temps = [16 + 0.5 * i for i in range(29)]
    expected = {
        (mode, fan, vane, temp, preset)
        for preset in (None, "nanoe_x")
        for fan in _FAN
        for vane in _VANE
        for mode, mode_temps in (
            ("cool", temps), ("dry", temps), ("fan_only", [None])
        )
        for temp in mode_temps
    }
    assert keys == expected


def test_every_captured_code_matches(model, captured):
    mismatches = []
    for mode, fan, vane, temp, preset, frames in captured["cells"]:
        cmd = model.get_command(
            power=POWER_ON, mode=_MODE[mode], fan=_FAN[fan],
            temp=22 if temp is None else temp, swing_v=_VANE[vane], preset=preset,
        )
        got = [f.hex() for f in _decode(cmd.get_raw_timings())]
        if got != frames:
            mismatches.append((mode, fan, vane, temp, preset, got, frames))
    assert not mismatches, f"{len(mismatches)} mismatches, first: {mismatches[0]}"


def test_off_code_timings_match_capture(model, captured):
    """Same pulse train as the captured off code, each duration within 5%."""
    cmd = model.get_command(
        power=POWER_OFF, mode=MODE_COOL, fan=FAN_AUTO, temp=24,
        swing_v=VDIR_MUP, preset="nanoe_x",
    )
    got = [abs(t) for t in cmd.get_raw_timings()]
    ref = [d for d in captured["off"]["durations"] if d]  # drop trailing 0
    assert [f.hex() for f in _decode(cmd.get_raw_timings())] == captured["off"]["frames"]
    assert len(got) == len(ref)
    for i, (g, r) in enumerate(zip(got, ref)):
        assert abs(g - r) <= 0.05 * r, f"duration {i}: sent {g} µs, captured {r} µs"
