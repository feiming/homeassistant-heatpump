#!/usr/bin/env python3
"""Export this repo's IR protocol encoders as HAIR wig files.

HAIR (https://github.com/DAB-LABS/HAIR) drives an air conditioner from a
"wig": a JSON file holding one complete Pronto code per mode / fan / swing /
temperature state. This integration instead computes each code on demand from
a protocol encoder. This script bridges the two by running every encoder over
every state the climate entity can reach and writing the results in HAIR's
``hair-wig/3`` format (docs/wig-format.md in the HAIR repo).

Usage::

    python scripts/export_hair_wigs.py                  # all models -> hair_wigs/
    python scripts/export_hair_wigs.py -o out daikin    # selected model ids
    python scripts/export_hair_wigs.py --list

Only ``infrared-protocols`` is needed, not Home Assistant. Drop the resulting
``*.wig.json`` files onto HAIR's Closet tab, or copy them to
``/config/hair/wigs/``.

The vocabularies deliberately mirror ``climate.py`` so a HAIR device made from
a wig sends exactly what this integration's climate entity would send.
"""

from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
import sys
import types

REPO_ROOT = Path(__file__).resolve().parent.parent
_PACKAGE = "custom_components.heatpump_infrared"

WIG_FORMAT = "hair-wig/3"
WIG_ORIGIN = "converted:heatpump_infrared"

# Pronto timing words count carrier periods; the carrier word itself is in
# units of this many microseconds.
_PRONTO_CLOCK_US = 0.241246
_PRONTO_LEARNED = 0x0000
_PRONTO_WORD_MAX = 0xFFFF

# Temperature sent with the power-off frame, matching the climate entity's
# default target (clamped to the model's range).
_OFF_TEMP = 22


def _load_ir():
    """Import the ``ir`` subpackage without importing Home Assistant.

    ``custom_components/heatpump_infrared/__init__.py`` imports homeassistant,
    so the parent packages are registered as empty shells first and only the
    HA-free ``ir`` subpackage is actually executed.
    """
    root = REPO_ROOT / "custom_components"
    for name, path in (
        ("custom_components", root),
        (_PACKAGE, root / "heatpump_infrared"),
    ):
        if name not in sys.modules:
            shell = types.ModuleType(name)
            shell.__path__ = [str(path)]
            sys.modules[name] = shell
    return importlib.import_module(f"{_PACKAGE}.ir")


ir = _load_ir()
base = importlib.import_module(f"{_PACKAGE}.ir.base")
panasonic_fan = importlib.import_module(f"{_PACKAGE}.ir.panasonic_fan")

# HA HVAC mode -> IR mode constant, in the order the entity lists them.
_MODES: list[tuple[str, int]] = [
    ("heat_cool", base.MODE_AUTO),
    ("heat", base.MODE_HEAT),
    ("cool", base.MODE_COOL),
    ("dry", base.MODE_DRY),
    ("fan_only", base.MODE_FAN),
]

# HA swing mode -> (vertical, horizontal) IR constants.
_SWINGS: list[tuple[str, tuple[int, int]]] = [
    ("off", (base.VDIR_AUTO, base.HDIR_AUTO)),
    ("vertical", (base.VDIR_SWING, base.HDIR_AUTO)),
    ("horizontal", (base.VDIR_AUTO, base.HDIR_SWING)),
    ("both", (base.VDIR_SWING, base.HDIR_SWING)),
]


def fan_modes_for(fan_speeds: int) -> list[tuple[str, int]]:
    """HA fan mode -> IR fan constant, as ``climate._fan_modes_for_model``."""
    if fan_speeds == 0:
        return [("auto", base.FAN_AUTO)]
    fans = [("auto", base.FAN_AUTO), ("low", base.FAN_1)]
    if fan_speeds >= 3:
        fans.append(("medium", base.FAN_3))
    if fan_speeds >= 4:
        fans.append(("medium_high", base.FAN_4))
    if fan_speeds >= 5:
        fans.append(("high", base.FAN_5))
    if fan_speeds >= 6:
        fans.append(("diffuse", base.FAN_SILENT))
    return fans


def timings_to_pronto(timings: list[int], frequency: int = 38000) -> str:
    """Convert signed microsecond timings to a learned-format Pronto code.

    Positive values are marks, negative values are spaces. Adjacent values of
    the same sign are merged and a leading space is dropped, so the result is
    always whole mark/space pairs. A code ending on a mark gets HAIR's
    conventional zero-length trailing space.
    """
    if frequency <= 0:
        raise ValueError(f"invalid carrier frequency: {frequency}")

    merged: list[int] = []
    for value in timings:
        if value == 0:
            continue
        if merged and (merged[-1] > 0) == (value > 0):
            merged[-1] += value
        else:
            merged.append(value)
    if merged and merged[0] < 0:
        merged.pop(0)
    if not merged:
        raise ValueError("cannot encode empty timings")
    if merged[-1] > 0:
        merged.append(0)

    freq_word = round(1_000_000 / (frequency * _PRONTO_CLOCK_US))
    period_us = freq_word * _PRONTO_CLOCK_US

    words = [_PRONTO_LEARNED, freq_word, len(merged) // 2, 0]
    for value in merged:
        periods = round(abs(value) / period_us)
        if periods > _PRONTO_WORD_MAX:
            raise ValueError(f"timing of {abs(value)} us does not fit a Pronto word")
        if value and not periods:
            raise ValueError(f"timing of {abs(value)} us rounds to zero periods")
        words.append(periods)
    return " ".join(f"{word:04X}" for word in words)


def command_to_pronto(command) -> str:
    """Render an ``infrared_protocols`` command as a Pronto code."""
    if command.repeat_count:
        raise ValueError("commands with a repeat count cannot be exported")
    return timings_to_pronto(command.get_raw_timings(), command.modulation)


def _drop_redundant(
    values: list[str], codes_for: dict[str, tuple[str, ...]]
) -> list[str]:
    """Keep the first of any axis values that produce identical codes.

    A unit without, say, horizontal vanes ignores that setting, so
    "horizontal" would duplicate "off" cell for cell. Such values are left
    out rather than offered as states the unit cannot tell apart.
    """
    kept: list[str] = []
    seen: set[tuple[str, ...]] = set()
    for value in values:
        if codes_for[value] in seen:
            continue
        seen.add(codes_for[value])
        kept.append(value)
    return kept


def _trim_unsupported_temps(
    temps: list[int], rows: list[dict[int, str]]
) -> list[int]:
    """Drop temperatures at the range edges that the encoder does not encode.

    A few encoders accept a narrower range than the model declares and
    silently substitute a default for anything outside it, so the edge
    temperature sends the same code as some other temperature in every row.
    Offering it would be a state that sets the wrong temperature, so it is
    left out and the wig's range is narrowed to what is really encoded.

    Rows where every temperature sends one code are ignored: the unit simply
    disregards temperature there (fan-only, typically).
    """
    responsive = [row for row in rows if len(set(row.values())) > 1]

    def substituted(temp: int, kept: list[int]) -> bool:
        return bool(responsive) and all(
            any(row[temp] == row[other] for other in kept if other != temp)
            for row in responsive
        )

    kept = list(temps)
    while len(kept) > 2 and substituted(kept[0], kept):
        kept.pop(0)
    while len(kept) > 2 and substituted(kept[-1], kept):
        kept.pop()

    for row in responsive:
        if len({row[temp] for temp in kept}) != len(kept):
            raise ValueError("two temperatures inside the range share a code")
    return kept


def build_climate_wig(brand: str, model_id: str, display_name: str) -> dict:
    """Build the wig for one heat pump model."""
    model = ir.create_model(model_id)
    min_temp = int(model.min_temp)
    max_temp = int(model.max_temp)
    temps = list(range(min_temp, max_temp + 1))
    fans = fan_modes_for(model.fan_speeds)

    codes: dict[tuple[str, str, str, int], str] = {}
    for mode, ir_mode in _MODES:
        for fan, ir_fan in fans:
            for swing, (swing_v, swing_h) in _SWINGS:
                for temp in temps:
                    codes[mode, fan, swing, temp] = command_to_pronto(
                        model.get_command(
                            power=base.POWER_ON,
                            mode=ir_mode,
                            fan=ir_fan,
                            temp=temp,
                            swing_v=swing_v,
                            swing_h=swing_h,
                        )
                    )

    mode_names = [mode for mode, _ in _MODES]
    fan_names = [fan for fan, _ in fans]
    swing_names = [swing for swing, _ in _SWINGS]

    temps = _trim_unsupported_temps(
        temps,
        [
            {temp: codes[m, f, s, temp] for temp in temps}
            for m in mode_names
            for f in fan_names
            for s in swing_names
        ],
    )
    min_temp, max_temp = temps[0], temps[-1]

    swing_names = _drop_redundant(
        swing_names,
        {
            swing: tuple(
                codes[m, f, swing, t]
                for m in mode_names
                for f in fan_names
                for t in temps
            )
            for swing in swing_names
        },
    )
    fan_names = _drop_redundant(
        fan_names,
        {
            fan: tuple(
                codes[m, fan, s, t]
                for m in mode_names
                for s in swing_names
                for t in temps
            )
            for fan in fan_names
        },
    )

    off = command_to_pronto(
        model.get_command(
            power=base.POWER_OFF,
            mode=base.MODE_AUTO,
            fan=base.FAN_AUTO,
            temp=max(min_temp, min(max_temp, _OFF_TEMP)),
            swing_v=base.VDIR_AUTO,
            swing_h=base.HDIR_AUTO,
        )
    )

    return {
        "format": WIG_FORMAT,
        "name": display_name,
        "brand": brand,
        "model": model_id,
        "notes": (
            "Generated from the heatpump_infrared protocol encoders "
            "(ported from arduino-heatpumpir). Every code is computed, "
            "not captured from a remote."
        ),
        "kind": "ac",
        "origin": WIG_ORIGIN,
        "signals": [],
        "climate": {
            "min_temp": min_temp,
            "max_temp": max_temp,
            "precision": 1,
            "modes": mode_names,
            "fan_modes": fan_names,
            "swing_modes": swing_names,
            "off": off,
            "cells": [
                {
                    "mode": mode,
                    "fan": fan,
                    "swing": swing,
                    "temp": temp,
                    "pronto": codes[mode, fan, swing, temp],
                }
                for mode in mode_names
                for fan in fan_names
                for swing in swing_names
                for temp in temps
            ],
        },
    }


def build_fan_wig(brand: str, model_id: str, display_name: str) -> dict:
    """Build the wig for the ceiling fan: one flat signal per speed, plus off.

    The aliases are the names HAIR's fan device maps onto ``turn_off`` and
    ``speed_1`` .. ``speed_9``.
    """
    model = ir.create_fan_model(model_id)

    def signal(alias: str, speed: int) -> dict:
        return {
            "alias": alias,
            "pronto": command_to_pronto(model.get_command(speed)),
            "ditto_count": 0,
            "bypass_protocol": False,
            "send_count": 1,
        }

    signals = [signal("Power Off", panasonic_fan.SPEED_OFF)]
    signals += [
        signal(f"Speed {speed}", speed)
        for speed in range(panasonic_fan.MIN_SPEED, panasonic_fan.MAX_SPEED + 1)
    ]
    return {
        "format": WIG_FORMAT,
        "name": display_name,
        "brand": brand,
        "model": model_id,
        "notes": (
            "Generated from the heatpump_infrared protocol encoder. Every "
            "speed code also turns the fan on; there is no separate power-on "
            "code."
        ),
        "kind": "ceilingfan",
        "origin": WIG_ORIGIN,
        "signals": signals,
    }


def wig_filename(model_id: str) -> str:
    """HAIR only scans lowercase, hyphen-separated ``*.wig.json`` names."""
    return f"{model_id.replace('_', '-')}.wig.json"


def build_all(model_ids: list[str] | None = None) -> dict[str, dict]:
    """Return ``{filename: wig}`` for the selected models (all by default)."""
    builders = [(entry, build_climate_wig) for entry in ir.MODELS]
    builders += [(entry, build_fan_wig) for entry in ir.FAN_MODELS]

    known = {entry[1] for entry, _ in builders}
    if model_ids:
        unknown = sorted(set(model_ids) - known)
        if unknown:
            raise KeyError(f"unknown model id(s): {', '.join(unknown)}")

    return {
        wig_filename(model_id): build(brand, model_id, display_name)
        for (brand, model_id, display_name), build in builders
        if not model_ids or model_id in model_ids
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("models", nargs="*", help="model ids (default: all)")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=REPO_ROOT / "hair_wigs",
        help="output directory (default: hair_wigs/)",
    )
    parser.add_argument("--list", action="store_true", help="list model ids and exit")
    args = parser.parse_args(argv)

    if args.list:
        for brand, model_id, display_name in [*ir.MODELS, *ir.FAN_MODELS]:
            print(f"{model_id:26} {brand} - {display_name}")
        return 0

    try:
        wigs = build_all(args.models)
    except KeyError as err:
        parser.error(err.args[0])

    args.output.mkdir(parents=True, exist_ok=True)
    for filename, wig in wigs.items():
        path = args.output / filename
        path.write_text(json.dumps(wig, indent=4) + "\n", encoding="utf-8")
        cells = len(wig.get("climate", {}).get("cells", [])) or len(wig["signals"])
        print(f"{filename:36} {cells:5} codes  {path.stat().st_size / 1024:8.0f} KB")
    print(f"Wrote {len(wigs)} wig(s) to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
