"""Serial port reader for TMC4671 ABN 5-byte HEX UART frames."""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import serial
from serial.tools import list_ports

from protocol import (
    FrameAssembler,
    ProtocolError,
    AbnSample,
    TMC4671_ABN_DECODER_COUNT,
    TMC4671_ABN_DECODER_COUNT_N,
    encode_read_request,
)

StatusCallback = Callable[[str], None]
SampleCallback = Callable[[AbnSample], None]
ErrorCallback = Callable[[str], None]


def list_serial_ports() -> list[str]:
    return [p.device for p in list_ports.comports()]


class AbnSerialClient:
    """Connects to a UART and polls 5-byte ABN register frames."""

    def __init__(
        self,
        on_sample: SampleCallback,
        on_status: StatusCallback,
        on_error: ErrorCallback,
    ) -> None:
        self._on_sample = on_sample
        self._on_status = on_status
        self._on_error = on_error
        self._ser: Optional[serial.Serial] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._poll_interval_s = 0.1
        self._continuous = True
        self._lock = threading.Lock()
        self._frames = FrameAssembler()
        self._register = TMC4671_ABN_DECODER_COUNT

    @property
    def connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    @property
    def register(self) -> int:
        return self._register

    def set_continuous(self, enabled: bool) -> None:
        self._continuous = enabled

    def set_poll_interval(self, seconds: float) -> None:
        self._poll_interval_s = max(0.02, float(seconds))

    def set_register(self, register: int) -> None:
        if register not in (
            TMC4671_ABN_DECODER_COUNT,
            TMC4671_ABN_DECODER_COUNT_N,
        ):
            raise ValueError(f"unsupported register 0x{register:02X}")
        self._register = register

    def connect(self, port: str, baudrate: int, timeout: float = 0.2) -> None:
        self.disconnect()
        try:
            self._ser = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=timeout,
                write_timeout=timeout,
            )
        except serial.SerialException as exc:
            self._ser = None
            raise ConnectionError(f"port open failed: {exc}") from exc

        self._frames.reset()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="abn-serial", daemon=True)
        self._thread.start()
        self._on_status(f"connected {port} @ {baudrate}")

    def disconnect(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        with self._lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except serial.SerialException:
                    pass
                self._ser = None
        self._on_status("disconnected")

    def request_once(self) -> bytes:
        """Send one 5-byte register read (``RR 00 00 00 00``). Returns the TX frame."""
        frame = encode_read_request(self._register)
        with self._lock:
            if self._ser is None or not self._ser.is_open:
                raise ConnectionError("not connected")
            try:
                self._ser.write(frame)
                self._ser.flush()
            except serial.SerialException as exc:
                raise ConnectionError(f"write failed: {exc}") from exc
        return frame

    def _write_poll(self) -> None:
        assert self._ser is not None
        frame = encode_read_request(self._register)
        self._ser.write(frame)
        self._ser.flush()

    def _run(self) -> None:
        last_poll = 0.0
        idle_since = time.monotonic()
        while not self._stop.is_set():
            ser = self._ser
            if ser is None or not ser.is_open:
                break

            now = time.monotonic()
            if self._continuous and (now - last_poll) >= self._poll_interval_s:
                try:
                    with self._lock:
                        if self._ser is not None and self._ser.is_open:
                            self._write_poll()
                    last_poll = now
                except serial.SerialException as exc:
                    self._on_error(f"write failed: {exc}")
                    break

            try:
                waiting = ser.in_waiting
                chunk = ser.read(waiting or 1)
            except serial.SerialException as exc:
                self._on_error(f"read failed: {exc}")
                break

            if not chunk:
                if self._continuous and (now - idle_since) > max(1.0, self._poll_interval_s * 10):
                    self._on_error("timeout: no ABN response")
                    idle_since = now
                time.sleep(0.01)
                continue

            idle_since = now
            self._handle_bytes(chunk)

        self._on_status("reader stopped")

    def _handle_bytes(self, data: bytes) -> None:
        try:
            samples = self._frames.feed(data)
        except ProtocolError as exc:
            self._on_error(str(exc))
            self._frames.reset()
            return
        for sample in samples:
            self._on_sample(sample)
