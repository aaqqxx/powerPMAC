#!/usr/bin/env python3
"""Loopback mock MCU for the ABN 5-byte HEX UART protocol (PTY pair).

Creates a pseudo-terminal. Point the GUI at the printed slave device path.

    python3 mock_device.py
    # then: python3 gui.py  → select /dev/pts/N @ 115200

Emulates serial-assistant traffic::

    SEND  27 00 00 00 00
    RECV  27 00 XX YY ZZ
"""

from __future__ import annotations

import argparse
import os
import pty
import select
import sys
import time

from protocol import (
    FRAME_LEN,
    TMC4671_ABN_DECODER_COUNT,
    TMC4671_ABN_DECODER_COUNT_N,
    encode_response,
    format_frame_hex,
    s24_to_u24,
    u24_to_s24,
)


def _wrap_s24(value: int) -> int:
    return u24_to_s24(s24_to_u24(value))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--start",
        type=lambda s: int(s, 0),
        default=0,
        help="initial signed ABN count (decimal or 0x hex; negatives allowed)",
    )
    parser.add_argument(
        "--step",
        type=lambda s: int(s, 0),
        default=1,
        help="signed increment per successful read",
    )
    parser.add_argument(
        "--also-n",
        action="store_true",
        help="also answer 0x28 ABN_DECODER_COUNT_N reads (same count)",
    )
    args = parser.parse_args()

    master, slave = pty.openpty()
    slave_name = os.ttyname(slave)
    count = _wrap_s24(int(args.start))

    print(f"Mock TMC4671 ABN device ready on {slave_name}", flush=True)
    print("Open that port in the GUI (baud ignored on PTY).", flush=True)
    print(
        f"Expect SEND {format_frame_hex(bytes([TMC4671_ABN_DECODER_COUNT, 0, 0, 0, 0]))}",
        flush=True,
    )

    buf = bytearray()
    try:
        while True:
            r, _, _ = select.select([master], [], [], 0.2)
            if master in r:
                data = os.read(master, 256)
                if not data:
                    break
                buf.extend(data)
                while len(buf) >= FRAME_LEN:
                    frame = bytes(buf[:FRAME_LEN])
                    del buf[:FRAME_LEN]
                    reg, flag = frame[0], frame[1]
                    if flag != 0x00 or frame[2:] != b"\x00\x00\x00":
                        # Not a clean read request — soft-resync one byte
                        buf[:0] = frame[1:]
                        continue
                    if reg == TMC4671_ABN_DECODER_COUNT or (
                        args.also_n and reg == TMC4671_ABN_DECODER_COUNT_N
                    ):
                        reply = encode_response(count, register=reg)
                        os.write(master, reply)
                        count = _wrap_s24(count + args.step)
            else:
                time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        os.close(master)
        os.close(slave)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
