#!/usr/bin/env python3
"""Loopback mock MCU for the ABN UART protocol (PTY pair).

Creates a pseudo-terminal. Point the GUI at the printed slave device path.

    python3 mock_device.py
    # then: python3 gui.py  → select /dev/pts/N @ 115200
"""

from __future__ import annotations

import argparse
import os
import pty
import select
import sys
import time

from protocol import ABN_COUNT_MASK, encode_binary_abn, BinaryMsgType


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", action="store_true", help="reply with binary frames")
    parser.add_argument(
        "--start",
        type=lambda s: int(s, 0),
        default=0,
        help="initial ABN count (decimal or 0x hex)",
    )
    parser.add_argument(
        "--step",
        type=lambda s: int(s, 0),
        default=1,
        help="increment per GET ABN",
    )
    args = parser.parse_args()

    master, slave = pty.openpty()
    slave_name = os.ttyname(slave)
    count = args.start & ABN_COUNT_MASK
    print(f"Mock TMC4671 ABN device ready on {slave_name}", flush=True)
    print("Open that port in the GUI (baud ignored on PTY).", flush=True)

    buf = bytearray()
    try:
        while True:
            r, _, _ = select.select([master], [], [], 0.2)
            if master in r:
                data = os.read(master, 256)
                if not data:
                    break
                buf.extend(data)
                while b"\n" in buf:
                    line, _, rest = bytes(buf).partition(b"\n")
                    buf = bytearray(rest)
                    cmd = line.decode("utf-8", errors="replace").strip().upper()
                    if cmd == "GET ABN":
                        if args.binary:
                            frame = encode_binary_abn(count, BinaryMsgType.ABN_COUNT)
                            os.write(master, frame)
                        else:
                            os.write(master, f"ABN {count}\n".encode("ascii"))
                        count = (count + args.step) & ABN_COUNT_MASK
                    elif cmd:
                        os.write(master, f"ERR unknown command {cmd!r}\n".encode("ascii"))
            else:
                # Keep PTY alive; optional unsolicited stream not enabled by default
                time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        os.close(master)
        os.close(slave)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
