#!/usr/bin/env python3
"""Unit tests for ABN UART framing (no hardware required)."""

from __future__ import annotations

import unittest

from protocol import (
    ABN_COUNT_MASK,
    BinaryFrameAssembler,
    BinaryMsgType,
    LineAssembler,
    ProtocolError,
    TMC4671_ABN_DECODER_COUNT,
    TMC4671_ABN_DECODER_COUNT_N,
    encode_binary_abn,
    encode_get_abn,
    parse_ascii_line,
    parse_binary_frame,
)


class AsciiTests(unittest.TestCase):
    def test_decimal(self) -> None:
        s = parse_ascii_line("ABN 12345")
        assert s is not None
        self.assertEqual(s.count, 12345)
        self.assertEqual(s.register, TMC4671_ABN_DECODER_COUNT)

    def test_hex(self) -> None:
        s = parse_ascii_line("ABN 0xABCDEF")
        assert s is not None
        self.assertEqual(s.count, 0xABCDEF)

    def test_n_latch(self) -> None:
        s = parse_ascii_line("ABN_N 99")
        assert s is not None
        self.assertEqual(s.source, "ABN_N")
        self.assertEqual(s.register, TMC4671_ABN_DECODER_COUNT_N)

    def test_err_line(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_ascii_line("ERR timeout reading SPI")

    def test_bad_framing(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_ascii_line("HELLO")

    def test_blank(self) -> None:
        self.assertIsNone(parse_ascii_line("  "))

    def test_get_cmd(self) -> None:
        self.assertEqual(encode_get_abn(), b"GET ABN\n")


class BinaryTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        frame = encode_binary_abn(0x123456, BinaryMsgType.ABN_COUNT)
        sample = parse_binary_frame(frame)
        self.assertEqual(sample.count, 0x123456)
        self.assertEqual(sample.source, "ABN")

    def test_bad_checksum(self) -> None:
        frame = bytearray(encode_binary_abn(1))
        frame[-1] ^= 0xFF
        with self.assertRaises(ProtocolError):
            parse_binary_frame(bytes(frame))

    def test_assembler(self) -> None:
        frame = encode_binary_abn(0xFFFFFF)
        asm = BinaryFrameAssembler()
        out = asm.feed(b"noise" + frame + b"x")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].count, ABN_COUNT_MASK)


class LineAssemblerTests(unittest.TestCase):
    def test_crlf(self) -> None:
        asm = LineAssembler()
        lines = asm.feed(b"ABN 1\r\nABN 2\n")
        self.assertEqual(lines, ["ABN 1", "ABN 2"])


if __name__ == "__main__":
    unittest.main()
