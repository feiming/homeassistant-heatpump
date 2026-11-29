"""Tests for scripts/export_hair_wigs.py.

The generated files are checked against the rules of HAIR's ``hair-wig/3``
format (docs/wig-format.md in https://github.com/DAB-LABS/HAIR), and every
code is decoded back to timings and compared with what the encoder produced.
"""

import importlib.util
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Import the real package first so the exporter reuses it instead of
# registering its own Home-Assistant-free shell packages.
import custom_components.heatpump_infrared  # noqa: E402,F401
from custom_components.heatpump_infrared.ir import (  # noqa: E402
    FAN_MODELS,
    MODELS,
    create_fan_model,
    create_model,
)
from custom_components.heatpump_infrared.ir import base  # noqa: E402

_SCRIPT = os.path.join(
    os.path.dirname(__file__), "..", "scripts", "export_hair_wigs.py"
)
_spec = importlib.util.spec_from_file_location("export_hair_wigs", _SCRIPT)
export = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(export)

_PRONTO_CLOCK_US = 0.241246
_HA_MODES = {"heat_cool", "heat", "cool", "dry", "fan_only"}
_IR_MODE = dict(export._MODES)
_IR_SWING = dict(export._SWINGS)
_IR_FAN = dict(export.fan_modes_for(6))


def _decode(pronto):
    """Return ``(frequency_hz, signed timings)`` for a learned Pronto code.

    Asserts the structural rules HAIR's validator applies: 4-digit hex
    words, the ``0000`` learned header, and burst-pair length math.
    """
    tokens = pronto.split(" ")
    assert all(re.fullmatch(r"[0-9A-Fa-f]{4}", tok) for tok in tokens)
    words = [int(tok, 16) for tok in tokens]
    assert words[0] == 0x0000
    assert words[1] > 0
    assert len(words) == 4 + 2 * (words[2] + words[3])

    period_us = words[1] * _PRONTO_CLOCK_US
    timings = []
    for i in range(4, len(words), 2):
        timings.append(round(words[i] * period_us))
        timings.append(-round(words[i + 1] * period_us))
    # Stored codes end in a zero-length trailing space.
    assert timings[-1] == 0
    timings.pop()
    assert 0 not in timings
    return round(1_000_000 / period_us), timings


def _assert_matches(pronto, command):
    """The Pronto code must replay the encoder's timings and carrier."""
    frequency, timings = _decode(pronto)
    source = command.get_raw_timings()
    period_us = 1_000_000 / frequency
    assert abs(frequency - command.modulation) <= 0.02 * command.modulation
    assert len(timings) == len(source)
    for got, want in zip(timings, source):
        assert (got > 0) == (want > 0)
        # Pronto counts whole carrier periods, so each timing may be off by
        # up to half a period (plus rounding).
        assert abs(abs(got) - abs(want)) <= period_us / 2 + 1


@pytest.fixture(scope="module")
def wigs():
    return export.build_all()


class TestTimingsToPronto:
    def test_header_and_carrier_word(self):
        pronto = export.timings_to_pronto([9000, -4500, 560])
        assert pronto.split(" ")[:4] == ["0000", "006D", "0002", "0000"]

    def test_trailing_mark_gets_zero_space(self):
        assert export.timings_to_pronto([9000, -4500, 560]).endswith(" 0000")

    def test_trailing_space_is_kept(self):
        words = export.timings_to_pronto([560, -560, 560, -30000]).split(" ")
        assert words[2] == "0002"
        assert int(words[-1], 16) == round(30000 / (0x6D * _PRONTO_CLOCK_US))

    def test_adjacent_same_sign_timings_are_merged(self):
        merged = export.timings_to_pronto([500, 500, -1000, 560])
        assert merged == export.timings_to_pronto([1000, -1000, 560])

    def test_leading_space_is_dropped(self):
        assert export.timings_to_pronto(
            [-5000, 560, -560, 560]
        ) == export.timings_to_pronto([560, -560, 560])

    def test_carrier_changes_the_frequency_word(self):
        assert export.timings_to_pronto([560, -560], 36000).split(" ")[1] == "0073"

    def test_rejects_empty_and_oversized(self):
        with pytest.raises(ValueError):
            export.timings_to_pronto([])
        with pytest.raises(ValueError):
            export.timings_to_pronto([560, -3_000_000, 560])


class TestTrimUnsupportedTemps:
    def test_drops_edge_that_repeats_an_interior_code(self):
        row = {16: "c", 17: "a", 18: "b", 19: "c", 20: "d"}
        assert export._trim_unsupported_temps(list(row), [row]) == [17, 18, 19, 20]

    def test_keeps_rows_that_ignore_temperature(self):
        flat = {16: "x", 17: "x", 18: "x"}
        real = {16: "a", 17: "b", 18: "c"}
        assert export._trim_unsupported_temps([16, 17, 18], [flat, real]) == [
            16,
            17,
            18,
        ]

    def test_collision_inside_the_range_is_an_error(self):
        row = {16: "a", 17: "b", 18: "b", 19: "c", 20: "d"}
        with pytest.raises(ValueError):
            export._trim_unsupported_temps(list(row), [row])


class TestExport:
    def test_one_wig_per_model(self, wigs):
        assert len(wigs) == len(MODELS) + len(FAN_MODELS)
        for name in wigs:
            assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*\.wig\.json", name)

    def test_unknown_model_is_rejected(self):
        with pytest.raises(KeyError):
            export.build_all(["no_such_model"])

    @pytest.mark.parametrize("model_id", [m[1] for m in MODELS])
    def test_climate_wig(self, wigs, model_id):
        wig = wigs[export.wig_filename(model_id)]
        assert wig["format"] == "hair-wig/3"
        assert wig["name"] and wig["kind"] == "ac"
        assert wig["origin"].startswith("converted:")

        climate = wig["climate"]
        model = create_model(model_id)
        assert climate["min_temp"] < climate["max_temp"]
        assert model.min_temp <= climate["min_temp"]
        assert climate["max_temp"] <= model.max_temp
        assert set(climate["modes"]) == _HA_MODES
        assert climate["fan_modes"][0] == "auto"
        assert climate["swing_modes"][0] == "off"

        cells = climate["cells"]
        expected = (
            len(climate["modes"])
            * len(climate["fan_modes"])
            * len(climate["swing_modes"])
            * (climate["max_temp"] - climate["min_temp"] + 1)
        )
        assert len(cells) == expected
        keys = {(c["mode"], c["fan"], c["swing"], c["temp"]) for c in cells}
        assert len(keys) == expected

        rows = {}
        for cell in cells:
            assert cell["mode"] in climate["modes"]
            assert cell["fan"] in climate["fan_modes"]
            assert cell["swing"] in climate["swing_modes"]
            assert climate["min_temp"] <= cell["temp"] <= climate["max_temp"]
            swing_v, swing_h = _IR_SWING[cell["swing"]]
            _assert_matches(
                cell["pronto"],
                model.get_command(
                    power=base.POWER_ON,
                    mode=_IR_MODE[cell["mode"]],
                    fan=_IR_FAN[cell["fan"]],
                    temp=cell["temp"],
                    swing_v=swing_v,
                    swing_h=swing_h,
                ),
            )
            rows.setdefault(
                (cell["mode"], cell["fan"], cell["swing"]), []
            ).append(cell["pronto"])

        # A row either ignores temperature entirely or gives every
        # temperature its own code; a partial collapse would mean a cell
        # that sets the wrong temperature.
        for codes in rows.values():
            assert len(set(codes)) in (1, len(codes))

        # Power-off must be its own code, not one of the running states.
        _decode(climate["off"])
        assert climate["off"] not in {c["pronto"] for c in cells}

    @pytest.mark.parametrize("model_id", [m[1] for m in FAN_MODELS])
    def test_fan_wig(self, wigs, model_id):
        wig = wigs[export.wig_filename(model_id)]
        assert wig["format"] == "hair-wig/3"
        assert wig["kind"] == "ceilingfan"
        assert "climate" not in wig

        model = create_fan_model(model_id)
        aliases = [s["alias"] for s in wig["signals"]]
        assert aliases == ["Power Off"] + [f"Speed {n}" for n in range(1, 10)]
        assert len({s["pronto"] for s in wig["signals"]}) == len(aliases)
        for speed, signal in enumerate(wig["signals"]):
            assert signal["ditto_count"] == 0
            assert signal["bypass_protocol"] is False
            assert signal["send_count"] == 1
            _assert_matches(signal["pronto"], model.get_command(speed))
