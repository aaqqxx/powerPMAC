"""TMC4671 ABN encoder UART framing used by the host GUI.

Confirmed against a serial debug assistant (HEX, 5-byte frames). Values map
to the TMC4671 register map (Analog Devices / Trinamic datasheet):

  ABN_DECODER_COUNT   = 0x27  (s24 from bits 23:0)  raw decoder count
  ABN_DECODER_COUNT_N = 0x28  (s24)                 count latched on N
  ABN_DECODER_PPR     = 0x26  (u24)                 pulses per revolution

Primary framing (5-byte HEX / raw UART bytes)
---------------------------------------------
Host → device (read ABN_DECODER_COUNT)::

    27 00 00 00 00

Device → host::

    27 00 XX YY ZZ

Position is a **signed 24-bit** value from ``XX YY ZZ`` (big-endian):

    raw_u24 = (XX << 16) | (YY << 8) | ZZ
    if raw_u24 & 0x800000:   # bit 23 set
        position = raw_u24 - 0x1000000
    else:
        position = raw_u24

Same pattern for ``0x28`` (ABN_DECODER_COUNT_N) when exposed::

    SEND  28 00 00 00 00
    RECV  28 00 XX YY ZZ

This is **not** the earlier ASCII ``GET ABN`` / ``ABN <u24>`` contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# TMC4671 register addresses (datasheet)
TMC4671_ABN_DECODER_MODE = 0x25
TMC4671_ABN_DECODER_PPR = 0x26
TMC4671_ABN_DECODER_COUNT = 0x27
TMC4671_ABN_DECODER_COUNT_N = 0x28

FRAME_LEN = 5
ABN_COUNT_MASK = 0xFFFFFF
S24_MIN = -0x800000
S24_MAX = 0x7FFFFF


class ProtocolError(Exception):
    """Framing or value out of range."""


@dataclass(frozen=True)
class AbnSample:
    """One decoded ABN position sample from the device."""

    count: int
    """Signed 24-bit position (two's complement)."""

    raw_u24: int
    """Unsigned 24-bit payload before sign extension (0 .. 0xFFFFFF)."""

    source: str  # "ABN" or "ABN_N"
    raw: str
    register: int = TMC4671_ABN_DECODER_COUNT
    frame: bytes = b""

    def __post_init__(self) -> None:
        if not (0 <= self.raw_u24 <= ABN_COUNT_MASK):
            raise ProtocolError(
                f"ABN raw_u24 {self.raw_u24} outside u24 range 0..{ABN_COUNT_MASK}"
            )
        if not (S24_MIN <= self.count <= S24_MAX):
            raise ProtocolError(
                f"ABN count {self.count} outside s24 range {S24_MIN}..{S24_MAX}"
            )


def u24_to_s24(raw_u24: int) -> int:
    """Interpret bits 23:0 as signed 24-bit two's complement."""
    raw = raw_u24 & ABN_COUNT_MASK
    if raw & 0x800000:
        return raw - 0x1000000
    return raw


def s24_to_u24(count: int) -> int:
    """Pack a signed 24-bit value into bits 23:0."""
    if not (S24_MIN <= count <= S24_MAX):
        raise ProtocolError(f"s24 value {count} out of range")
    return count & ABN_COUNT_MASK


def encode_read_request(register: int = TMC4671_ABN_DECODER_COUNT) -> bytes:
    """Host → device: 5-byte register read request (``RR 00 00 00 00``)."""
    reg = register & 0xFF
    return bytes([reg, 0x00, 0x00, 0x00, 0x00])


def encode_get_abn() -> bytes:
    """Host poll for ABN_DECODER_COUNT (0x27)."""
    return encode_read_request(TMC4671_ABN_DECODER_COUNT)


def encode_get_abn_n() -> bytes:
    """Host poll for ABN_DECODER_COUNT_N (0x28)."""
    return encode_read_request(TMC4671_ABN_DECODER_COUNT_N)


def encode_response(
    count: int,
    register: int = TMC4671_ABN_DECODER_COUNT,
) -> bytes:
    """Device → host response frame ``RR 00 XX YY ZZ`` (signed count → XX YY ZZ)."""
    raw = s24_to_u24(count)
    xx = (raw >> 16) & 0xFF
    yy = (raw >> 8) & 0xFF
    zz = raw & 0xFF
    return bytes([register & 0xFF, 0x00, xx, yy, zz])


def parse_frame(frame: bytes) -> AbnSample:
    """Parse a complete 5-byte response ``RR 00 XX YY ZZ``."""
    if len(frame) != FRAME_LEN:
        raise ProtocolError(f"framing: length {len(frame)} != {FRAME_LEN}")

    register, flag, xx, yy, zz = frame[0], frame[1], frame[2], frame[3], frame[4]
    if flag != 0x00:
        raise ProtocolError(f"framing: expected byte1=0x00, got 0x{flag:02X}")

    if register == TMC4671_ABN_DECODER_COUNT:
        source = "ABN"
    elif register == TMC4671_ABN_DECODER_COUNT_N:
        source = "ABN_N"
    else:
        raise ProtocolError(f"framing: unexpected register 0x{register:02X}")

    raw_u24 = (xx << 16) | (yy << 8) | zz
    count = u24_to_s24(raw_u24)
    hex_bytes = " ".join(f"{b:02X}" for b in frame)
    raw = f"{source} s24={count} u24=0x{raw_u24:06X} [{hex_bytes}]"
    return AbnSample(
        count=count,
        raw_u24=raw_u24,
        source=source,
        raw=raw,
        register=register,
        frame=bytes(frame),
    )


class FrameAssembler:
    """Incremental assembler for fixed 5-byte HEX UART frames.

    Syncs on a known register address byte (0x27 / 0x28). Soft-resyncs by
    discarding the current byte if the next candidate looks like a register.
    """

    _SYNC = frozenset(
        {
            TMC4671_ABN_DECODER_COUNT,
            TMC4671_ABN_DECODER_COUNT_N,
        }
    )

    def __init__(self) -> None:
        self._buf = bytearray()

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> list[AbnSample]:
        samples: list[AbnSample] = []
        for byte in data:
            if not self._buf:
                if byte in self._SYNC:
                    self._buf.append(byte)
                continue
            self._buf.append(byte)
            if len(self._buf) < FRAME_LEN:
                continue
            try:
                samples.append(parse_frame(bytes(self._buf)))
                self._buf.clear()
            except ProtocolError:
                # Soft-resync: drop leading byte and re-scan for sync.
                leftover = bytes(self._buf[1:])
                self._buf.clear()
                samples.extend(self.feed(leftover))
        return samples


def format_frame_hex(frame: bytes) -> str:
    """Space-separated uppercase HEX, matching serial debug assistants."""
    return " ".join(f"{b:02X}" for b in frame)


def try_parse_hex_text(text: str) -> Optional[bytes]:
    """Parse a HEX dump line like ``27 00 AB CD EF`` into bytes (len 5)."""
    parts = text.replace(",", " ").split()
    if len(parts) != FRAME_LEN:
        return None
    try:
        return bytes(int(p, 16) for p in parts)
    except ValueError:
        return None
