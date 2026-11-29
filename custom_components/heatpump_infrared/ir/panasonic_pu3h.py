"""Panasonic S2403PU3H-1 (cool only, nanoe X) IR protocol.

Decoded from captures of the unit's own remote. The signal is two Panasonic
frames at 38 kHz, LSB first:

* a fixed 8-byte frame ``02 20 E0 04 00 00 00 06``
* a 19-byte state frame::

    [0..4]  02 20 E0 04 00
    [5]     mode << 4 | 0x08 | power     (cool 3, dry 2, fan 6)
    [6]     temperature * 2              (16.0-30.0 in 0.5 steps; fan mode 27)
    [7]     80
    [8]     fan << 4 | vane              (fan A=auto, 3..7=low..high;
                                          vane F=auto, 1..5=top..bottom)
    [9..16] 00 00 0E E0 00 00 89 00      (timer fields unset)
    [17]    0x04 when nanoe X is on
    [18]    sum of bytes 0..17, mod 256

The remote has no heat or auto mode, so this model exposes cool, dry and
fan only.
"""

from __future__ import annotations

from infrared_protocols.commands import Command

from .base import (
    FAN_1,
    FAN_2,
    FAN_3,
    FAN_4,
    FAN_5,
    FAN_AUTO,
    HDIR_AUTO,
    MODE_COOL,
    MODE_DRY,
    MODE_FAN,
    POWER_OFF,
    VDIR_AUTO,
    VDIR_DOWN,
    VDIR_MDOWN,
    VDIR_MIDDLE,
    VDIR_MUP,
    VDIR_SWING,
    VDIR_UP,
    HeatpumpIRBase,
    IRSenderCapture,
    RawIRCommand,
)

_HDR_MARK = 3500
_HDR_SPACE = 1750
_BIT_MARK = 435
_ZERO_SPACE = 435
_ONE_SPACE = 1300
_FRAME_GAP = 10000

_FRAME1 = bytes([0x02, 0x20, 0xE0, 0x04, 0x00, 0x00, 0x00, 0x06])

_MODES = {MODE_COOL: 0x3, MODE_DRY: 0x2, MODE_FAN: 0x6}

_FANS = {FAN_AUTO: 0xA, FAN_1: 0x3, FAN_2: 0x4, FAN_3: 0x5, FAN_4: 0x6, FAN_5: 0x7}

_VANES = {
    VDIR_AUTO: 0xF,
    VDIR_SWING: 0xF,
    VDIR_UP: 0x1,
    VDIR_MUP: 0x2,
    VDIR_MIDDLE: 0x3,
    VDIR_MDOWN: 0x4,
    VDIR_DOWN: 0x5,
}

PRESET_NANOE_X = "nanoe_x"

# Fan mode ignores the setpoint; the remote always sends 27 °C.
_FAN_MODE_TEMP = 27.0


class PanasonicPU3HHeatpumpIR(HeatpumpIRBase):
    """Panasonic S2403PU3H-1 cool-only air conditioner."""

    model_id = "panasonic_pu3h"
    display_name = "Panasonic S2403PU3H"
    min_temp = 16.0
    max_temp = 30.0
    temperature_step = 0.5
    hvac_modes = (MODE_COOL, MODE_DRY, MODE_FAN)
    fan_levels = (FAN_AUTO, FAN_1, FAN_2, FAN_3, FAN_4, FAN_5)
    vane_positions = (VDIR_UP, VDIR_MUP, VDIR_MIDDLE, VDIR_MDOWN, VDIR_DOWN)
    preset_modes = (PRESET_NANOE_X,)

    def get_command(
        self,
        power: int,
        mode: int,
        fan: int,
        temp: float,
        swing_v: int = VDIR_AUTO,
        swing_h: int = HDIR_AUTO,
        preset: str | None = None,
    ) -> Command:
        """Build the two-frame IR command for the given state."""
        return _send(self.state_bytes(power, mode, fan, temp, swing_v, preset))

    def state_bytes(
        self,
        power: int,
        mode: int,
        fan: int,
        temp: float,
        swing_v: int = VDIR_AUTO,
        preset: str | None = None,
    ) -> bytes:
        """Return the 19-byte state frame."""
        mode_code = _MODES.get(mode, _MODES[MODE_COOL])
        if mode == MODE_FAN:
            temperature = _FAN_MODE_TEMP
        else:
            temperature = max(self.min_temp, min(self.max_temp, float(temp)))

        frame = bytearray(
            [0x02, 0x20, 0xE0, 0x04, 0x00, 0x00, 0x00, 0x80, 0x00,
             0x00, 0x00, 0x0E, 0xE0, 0x00, 0x00, 0x89, 0x00, 0x00, 0x00]
        )
        frame[5] = (mode_code << 4) | 0x08 | (0 if power == POWER_OFF else 0x01)
        frame[6] = round(temperature * 2)
        frame[8] = (_FANS.get(fan, 0xA) << 4) | _VANES.get(swing_v, 0xF)
        if preset == PRESET_NANOE_X:
            frame[17] = 0x04
        frame[18] = sum(frame[:18]) & 0xFF
        return bytes(frame)


def _send_frame(ir: IRSenderCapture, frame: bytes) -> None:
    ir.mark(_HDR_MARK)
    ir.space(_HDR_SPACE)
    for byte in frame:
        ir.sendIRbyte(byte, _BIT_MARK, _ZERO_SPACE, _ONE_SPACE)
    ir.mark(_BIT_MARK)


def _send(state: bytes) -> RawIRCommand:
    ir = IRSenderCapture()
    ir.setFrequency(38)
    _send_frame(ir, _FRAME1)
    ir.space(_FRAME_GAP)
    _send_frame(ir, state)
    return RawIRCommand.from_sender(ir)
