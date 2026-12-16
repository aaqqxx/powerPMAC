"""TMC4671 ABN encoder UART framing used by the host GUI.

This repository has no MCU firmware that speaks this protocol yet. The framing
below is the assumed host/device contract so firmware can match it. Values map
to the TMC4671 register map (Analog Devices / Trinamic datasheet):

  ABN_DECODER_COUNT   = 0x27  (u24, bits 23:0)  raw decoder count
  ABN_DECODER_COUNT_N = 0x28  (u24)             count latched on N
  ABN_DECODER_PPR     = 0x26  (u24)             pulses per revolution

Primary framing is line-oriented ASCII (8N1 UART). Binary is optional.

ASCII (primary)
---------------
Host → device (poll)::

    GET ABN\\n

Device → host (response or unsolicited stream)::

    ABN <count>\\n

where ``<count>`` is an unsigned integer in decimal or ``0x``-prefixed hex,
representing ``ABN_DECODER_COUNT`` bits 23:0 (range 0 .. 0xFFFFFF).

Optional N-latch line::

    ABN_N <count>\\n

Device error line::

    ERR <message>\\n

Binary (optional)
-----------------
Little-endian payload, XOR checksum over type+payload::

    SOF(0xAA) | TYPE | COUNT_LO | COUNT_MID | COUNT_HI | XOR

  TYPE 0x01 = ABN_DECODER_COUNT
  TYPE 0x02 = ABN_DECODER_COUNT_N
  XOR  = TYPE ^ COUNT_LO ^ COUNT_MID ^ COUNT_HI
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum
from typing import Optional

# TMC4671 register addresses (datasheet)
TMC4671_ABN_DECODER_MODE = 0x25
TMC4671_ABN_DECODER_PPR = 0x26
TMC4671_ABN_DECODER_COUNT = 0x27
TMC4671_ABN_DECODER_COUNT_N = 0x28

ABN_COUNT_MASK = 0xFFFFFF
GET_ABN_CMD = b"GET ABN\n"

SOF = 0xAA


class BinaryMsgType(IntEnum):
    ABN_COUNT = 0x01
    ABN_COUNT_N = 0x02


class ProtocolError(Exception):
    """Framing, checksum, or value out of range."""


@dataclass(frozen=True)
class AbnSample:
    """One decoded ABN position sample from the device."""

    count: int
    source: str  # "ABN" or "ABN_N"
    raw: str
    register: int = TMC4671_ABN_DECODER_COUNT

    def __post_init__(self) -> None:
        if not (0 <= self.count <= ABN_COUNT_MASK):
            raise ProtocolError(
                f"ABN count {self.count} outside u24 range 0..{ABN_COUNT_MASK}"
            )


_ABN_LINE = re.compile(
    r"^(?P<source>ABN_N|ABN)\s+(?P<value>0[xX][0-9A-Fa-f]+|\d+)\s*$"
)
_ERR_LINE = re.compile(r"^ERR\s+(?P<msg>.+)$")


def parse_ascii_line(line: str) -> Optional[AbnSample]:
    """Parse one ASCII response line.

    Returns ``None`` for blank/ignored lines.
    Raises ``ProtocolError`` for ``ERR ...`` or malformed ABN lines.
    """
    text = line.strip()
    if not text:
        return None

    err = _ERR_LINE.match(text)
    if err:
        raise ProtocolError(f"device error: {err.group('msg').strip()}")

    match = _ABN_LINE.match(text)
    if not match:
        raise ProtocolError(f"framing: unexpected line {text!r}")

    source = match.group("source")
    value_s = match.group("value")
    count = int(value_s, 0) & ABN_COUNT_MASK
    register = (
        TMC4671_ABN_DECODER_COUNT_N
        if source == "ABN_N"
        else TMC4671_ABN_DECODER_COUNT
    )
    return AbnSample(count=count, source=source, raw=text, register=register)


def encode_get_abn() -> bytes:
    """Host poll command bytes."""
    return GET_ABN_CMD


def encode_binary_abn(count: int, msg_type: BinaryMsgType = BinaryMsgType.ABN_COUNT) -> bytes:
    """Encode an optional binary ABN frame (device → host)."""
    count &= ABN_COUNT_MASK
    lo = count & 0xFF
    mid = (count >> 8) & 0xFF
    hi = (count >> 16) & 0xFF
    t = int(msg_type) & 0xFF
    xor = t ^ lo ^ mid ^ hi
    return bytes([SOF, t, lo, mid, hi, xor])


def parse_binary_frame(frame: bytes) -> AbnSample:
    """Parse a complete 6-byte binary frame."""
    if len(frame) != 6:
        raise ProtocolError(f"framing: binary length {len(frame)} != 6")
    if frame[0] != SOF:
        raise ProtocolError(f"framing: bad SOF 0x{frame[0]:02X}")
    msg_type, lo, mid, hi, xor = frame[1], frame[2], frame[3], frame[4], frame[5]
    expect = msg_type ^ lo ^ mid ^ hi
    if xor != expect:
        raise ProtocolError(
            f"checksum: got 0x{xor:02X}, expected 0x{expect:02X}"
        )
    count = lo | (mid << 8) | (hi << 16)
    if msg_type == BinaryMsgType.ABN_COUNT:
        source = "ABN"
        register = TMC4671_ABN_DECODER_COUNT
    elif msg_type == BinaryMsgType.ABN_COUNT_N:
        source = "ABN_N"
        register = TMC4671_ABN_DECODER_COUNT_N
    else:
        raise ProtocolError(f"framing: unknown binary type 0x{msg_type:02X}")
    raw = f"BIN {source} 0x{count:06X}"
    return AbnSample(count=count, source=source, raw=raw, register=register)


class BinaryFrameAssembler:
    """Incremental assembler for SOF-framed binary packets."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> list[AbnSample]:
        samples: list[AbnSample] = []
        for byte in data:
            if not self._buf:
                if byte == SOF:
                    self._buf.append(byte)
                continue
            self._buf.append(byte)
            if len(self._buf) == 6:
                try:
                    samples.append(parse_binary_frame(bytes(self._buf)))
                finally:
                    self._buf.clear()
        return samples


class LineAssembler:
    """Split a UART byte stream into newline-terminated ASCII lines."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> list[str]:
        lines: list[str] = []
        for byte in data:
            if byte in (0x0A,):  # LF
                line = self._buf.decode("utf-8", errors="replace").rstrip("\r")
                self._buf.clear()
                lines.append(line)
            elif byte == 0x0D:  # CR — wait for LF or treat as end
                continue
            else:
                self._buf.append(byte)
                # Guard against runaway garbage without newlines
                if len(self._buf) > 256:
                    self._buf.clear()
                    raise ProtocolError("framing: line exceeded 256 bytes")
        return lines
