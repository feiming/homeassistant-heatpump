# Heatpump Infrared — Home Assistant Custom Component

Control split-system heat pumps and air conditioners via IR blaster from Home Assistant. Most protocols are ported from the [arduino-heatpumpir](https://github.com/ToniA/arduino-heatpumpir) library; the Panasonic S2403PU3H protocol was decoded from captures of its own remote.

## Supported models (48)

| Brand | Models |
|---|---|
| AUX | AUX |
| Airway | AIRWAY |
| Ballu | Ballu |
| BGH | AUD |
| Carrier | NQV, MCA |
| Daikin | ARC433B50, ARC417, ARC480 |
| Electrolux | YAL |
| Fuego | Fuego |
| Fujitsu | AWYZ (AR-PZ2) |
| Gree | Generic, YAN, YAA, YAC, YT |
| Hisense | AUD |
| Hitachi | — |
| Hyundai | — |
| IVT | AY-XP12FR-N |
| Midea | Ultimate Pro Plus |
| Mitsubishi Electric | FD, FE, MSY, FA, KJ, MSC, SEZ |
| Mitsubishi Heavy | ZJ, ZEA, ZM, FDTC |
| Nibe | — |
| Olimpia Splendid | Maestro |
| Panasonic | DKE, EKE, JKE, NKE, LKE, CKP, S2403PU3H (cool only, nanoe X) |
| Philco | PHS32 |
| Samsung | AQV, FJM |
| Sharp | AY-ZP40KR |
| Toshiba | Standard, Daiseikai |

## Requirements

- Home Assistant 2026.11 or later
- The `infrared` integration enabled in Home Assistant (provides the IR blaster entity)
- An IR blaster device supported by HA (e.g. Broadlink RM, ESPHome with IR transmitter)

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=feiming&repository=homeassistant-heatpump&category=integration)

1. In HACS, go to **Integrations** → click the three-dot menu → **Custom repositories**
2. Add `https://github.com/feiming/homeassistant-heatpump` and select category **Integration**
3. Click **Download** on the **Heatpump Infrared** card
4. Restart Home Assistant

### Manual

1. Copy the `custom_components/heatpump_infrared` directory into your HA config folder:

```
<config>/
└── custom_components/
    └── heatpump_infrared/
        ├── __init__.py
        ├── climate.py
        ├── config_flow.py
        ├── const.py
        ├── fan.py
        ├── manifest.json
        ├── strings.json
        ├── translations/
        ├── brand/
        └── ir/
```

2. Restart Home Assistant.

## Setup

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for **Heatpump Infrared**
3. Select your heat pump brand and model from the dropdown
4. Select the IR blaster entity that will send the commands
5. Click **Submit** — a climate entity appears immediately

## Feedback temperature sensor (optional)

IR blasters are one-way — there's no confirmation the unit actually received or acted on a command. To get some visual feedback, you can point the climate entity at an external temperature sensor near the unit:

1. Go to **Settings → Devices & Services**, find the Heatpump Infrared entry, and click **Configure**
2. Select a temperature sensor entity (e.g. from a smart plug, thermostat, or standalone sensor)
3. Its reading is shown as the climate entity's current temperature, so you can watch the room respond after sending a command

With a sensor configured, the entity also derives an `hvac_action` (`heating`/`cooling`/`idle`) by comparing that reading to the target temperature — this is a heuristic, not a real measurement, but it drives the thermostat card's active/idle indicator. Without a sensor, `hvac_action` is left unset.

Leave the field blank to disable this (the default).

### Regulating against the feedback sensor

By default the sensor is display-only: the unit still regulates the room against its *own* internal sensor, which is often in a bad spot (behind the unit, up near the ceiling), so the room never quite lands on your target. With a feedback sensor configured you can pick a **Control strategy** in the same **Configure** dialog to close the loop against the sensor you actually care about:

| Strategy | Behaviour |
| --- | --- |
| **Display only** (default) | Never overrides the unit. |
| **Offset compensation** | Keeps the unit running but gradually biases the setpoint it's given. If the room stays short of your target, the integration nudges the setpoint by 1 °C every *adjustment interval* (up to *max offset*) so the unit works harder; when the room overshoots, it winds the bias back. Best for everyday use — smooth, no on/off cycling. |
| **Switch the unit off** | When the sensor passes the target, sends a power-off command; when the room drifts back past the deadband, powers it on again on the same mode. |
| **Change the setpoint** | When the sensor passes the target, parks the unit's setpoint at its minimum (heating) or maximum (cooling); restores the real setpoint when the room drifts back. In `heat_cool` mode this falls back to power-off, since a single setpoint has no "off" direction. |

Settings:

- **Deadband** (default 0.5 °C) — how far past the target the room must move before the integration reacts. For the stop/setpoint strategies this is the hysteresis that prevents short-cycling.
- **Max offset** (default 3 °C) — the largest bias *Offset compensation* will apply, in either direction.
- **Adjustment interval** (default 10 min) — how long *Offset compensation* waits between nudges, so the room has time to respond. The learned bias is shown as the `control_offset` attribute and survives restarts.

An outdoor temperature sensor does **not** help here — the gap being corrected is between the room and the unit's internal sensor, which outdoor temperature tells you nothing about.

## Usage

The integration creates a standard `climate` entity. Use it from the UI, automations, or scripts exactly like any other climate entity:

```yaml
service: climate.set_temperature
target:
  entity_id: climate.living_room_heatpump
data:
  temperature: 22
  hvac_mode: heat
```

Supported HVAC modes depend on the model but generally include: `off`, `heat`, `cool`, `dry`, `fan_only`.

Some models expose more of their remote:

- **Panasonic S2403PU3H** — cool, dry and fan only; 0.5 °C steps; all five fan speeds; swing modes `auto` (air swing) plus the five vane positions `highest` to `lowest`; and a `nanoe_x` preset. Fan mode always sends 27 °C, as the remote does. The protocol was decoded from captures of the unit's own remote.

## Troubleshooting

**Commands have no effect**
- Confirm the IR blaster entity is working (test it from Developer Tools → Services with `remote.send_command`)
- Point the blaster directly at the unit's IR receiver
- Make sure you selected the correct model — some brands have multiple protocol variants (e.g. Daikin ARC433 vs ARC417 vs ARC480)

**My model is not listed**
- Open an issue with the brand/model name and, if possible, a link to the remote control part number
- The protocols are ported from [arduino-heatpumpir](https://github.com/ToniA/arduino-heatpumpir); if your model is there but missing here, PRs are welcome
- Otherwise the protocol can be decoded from your own remote: capture its codes with an IR receiver (e.g. ESPHome `remote_receiver` with `dump: pronto`), pressing one button at a time so each change is isolated, and attach them to the issue. That is how the Panasonic S2403PU3H was added. On an ESP32-C3, set `idle: 5ms` so two-frame codes are split into their frames instead of being cut short

## Development

Requires Python 3.14 (`infrared-protocols` 6.x is not published for older versions).

```bash
# Install test dependencies
pip install -r requirements-test.txt

# Run the test suite (no Home Assistant install required)
pytest
```

Tests cover all 48 models: correct command generation, timing alternation, 38 kHz modulation, and protocol-specific frame structure.

The Panasonic S2403PU3H is also checked against every code captured from its remote — all 4,248 mode/fan/vane/temperature/nanoe X combinations plus the off code — stored in `tests/fixtures/panasonic_pu3h_captured.json.gz`. If you re-capture the remote, rebuild the fixture from the wig:

```bash
python scripts/build_pu3h_fixture.py hair_wigs/panasonic-captured.wig.json
```

### Model capabilities

A model is a `HeatpumpIRBase` subclass in `custom_components/heatpump_infrared/ir/`, registered in `ir/__init__.py`. By default the climate entity offers every HVAC mode, whole-degree steps and off/vertical/horizontal/both swing. A model can narrow or extend that with these optional class attributes:

| Attribute | Effect |
|---|---|
| `hvac_modes` | IR modes the unit supports (`MODE_*`); off is always added |
| `temperature_step` | Setpoint resolution; below 1 the model receives float temperatures |
| `fan_levels` | Exact fan constants to offer, instead of deriving them from `fan_speeds` |
| `vane_positions` | Fixed vertical vane positions (`VDIR_*`); swing modes become `auto` plus these positions |
| `preset_modes` | Preset names; `get_command()` then receives a `preset=` keyword (`None` for none) |

New swing or preset names need a label under `entity.climate.heatpump.state_attributes` in `strings.json` and `translations/en.json`.

## Credits

IR protocols ported from [ToniA/arduino-heatpumpir](https://github.com/ToniA/arduino-heatpumpir) (GPL-2.0). The Panasonic S2403PU3H protocol was decoded from captures of the unit's remote.

## License

GPL-2.0, inherited from the upstream arduino-heatpumpir project. See [LICENSE](LICENSE).
