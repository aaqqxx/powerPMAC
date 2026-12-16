#!/usr/bin/env python3
"""Unit tests for ABN 5-byte HEX UART framing (no hardware required)."""

from __future__ import annotations

import unittest

from protocol import (
    ABN_COUNT_MASK,
    FRAME_LEN,
    FrameAssembler,
    ProtocolError,
    S24_MIN,
    S24_MAX,
    TMC4671_ABN_DECODER_COUNT,
    TMC4671_ABN_DECODER_COUNT_N,
    encode_get_abn,
    encode_get_abn_n,
    encode_read_request,
    encode_response,
    format_frame_hex,
    parse_frame,
    s24_to_u24,
    try_parse_hex_text,
    u24_to_s24,
)


class Signed24Tests(unittest.TestCase):
    def test_positive(self) -> None:
        self.assertEqual(u24_to_s24(0x123456), 0x123456)

    def test_negative_bit23(self) -> None:
        # 0xFFFFFF → -1; 0x800000 → -8388608
        self.assertEqual(u24_to_s24(0xFFFFFF), -1)
        self.assertEqual(u24_to_s24(0x800000), S24_MIN)

    def test_roundtrip(self) -> None:
        for value in (0, 1, -1, 100, -100, S24_MAX, S24_MIN, 0x123456, -0x2000):
            self.assertEqual(u24_to_s24(s24_to_u24(value)), value)


class FrameEncodeDecodeTests(unittest.TestCase):
    def test_read_request_0x27(self) -> None:
        self.assertEqual(encode_get_abn(), bytes([0x27, 0x00, 0x00, 0x00, 0x00]))
        self.assertEqual(
            format_frame_hex(encode_get_abn()),
            "27 00 00 00 00",
        )

    def test_read_request_0x28(self) -> None:
        self.assertEqual(encode_get_abn_n(), bytes([0x28, 0x00, 0x00, 0x00, 0x00]))

    def test_response_positive(self) -> None:
        # XX YY ZZ = 12 34 56 → 0x123456
        frame = encode_response(0x123456, TMC4671_ABN_DECODER_COUNT)
        self.assertEqual(frame, bytes([0x27, 0x00, 0x12, 0x34, 0x56]))
        sample = parse_frame(frame)
        self.assertEqual(sample.count, 0x123456)
        self.assertEqual(sample.raw_u24, 0x123456)
        self.assertEqual(sample.register, TMC4671_ABN_DECODER_COUNT)
        self.assertEqual(sample.source, "ABN")

    def test_response_negative(self) -> None:
        # -1 → XX YY ZZ = FF FF FF
        frame = encode_response(-1, TMC4671_ABN_DECODER_COUNT)
        self.assertEqual(frame, bytes([0x27, 0x00, 0xFF, 0xFF, 0xFF]))
        sample = parse_frame(frame)
        self.assertEqual(sample.count, -1)
        self.assertEqual(sample.raw_u24, 0xFFFFFF)

    def test_response_n_latch(self) -> None:
        frame = encode_response(99, TMC4671_ABN_DECODER_COUNT_N)
        sample = parse_frame(frame)
        self.assertEqual(sample.source, "ABN_N")
        self.assertEqual(sample.register, TMC4671_ABN_DECODER_COUNT_N)
        self.assertEqual(sample.count, 99)

    def test_bad_length(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_frame(b"\x27\x00\x00")

    def test_bad_flag(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_frame(bytes([0x27, 0x01, 0x00, 0x00, 0x00]))

    def test_bad_register(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_frame(bytes([0x26, 0x00, 0x00, 0x00, 0x01]))

    def test_serial_assistant_hex_text(self) -> None:
        raw = try_parse_hex_text("27 00 AB CD EF")
        assert raw is not None
        self.assertEqual(len(raw), FRAME_LEN)
        sample = parse_frame(raw)
        self.assertEqual(sample.raw_u24, 0xABCDEF)
        # bit23 set → negative
        self.assertEqual(sample.count, 0xABCDEF - 0x1000000)


class FrameAssemblerTests(unittest.TestCase):
    def test_exact_frame(self) -> None:
        frame = encode_response(0x42, TMC4671_ABN_DECODER_COUNT)
        asm = FrameAssembler()
        out = asm.feed(frame)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].count, 0x42)

    def test_byte_by_byte(self) -> None:
        frame = encode_response(-2, TMC4671_ABN_DECODER_COUNT)
        asm = FrameAssembler()
        out: list = []
        for b in frame:
            out.extend(asm.feed(bytes([b])))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].count, -2)

    def test_noise_then_frame(self) -> None:
        frame = encode_response(ABN_COUNT_MASK & 0x7FFFFF, TMC4671_ABN_DECODER_COUNT)
        asm = FrameAssembler()
        out = asm.feed(b"\x00\xFF\x01" + frame)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].raw_u24, 0x7FFFFF)

    def test_two_frames(self) -> None:
        a = encode_response(1, TMC4671_ABN_DECODER_COUNT)
        b = encode_response(2, TMC4671_ABN_DECODER_COUNT_N)
        asm = FrameAssembler()
        out = asm.feed(a + b)
        self.assertEqual([s.count for s in out], [1, 2])
        self.assertEqual(out[1].source, "ABN_N")


class EncodeReadRequestTests(unittest.TestCase):
    def test_custom_register(self) -> None:
        self.assertEqual(
            encode_read_request(TMC4671_ABN_DECODER_COUNT_N),
            bytes([0x28, 0x00, 0x00, 0x00, 0x00]),
        )


if __name__ == "__main__":
    unittest.main()
