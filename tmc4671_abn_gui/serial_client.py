"""Serial port reader for TMC4671 ABN ASCII/binary frames."""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import serial
from serial.tools import list_ports

from protocol import (
    BinaryFrameAssembler,
    LineAssembler,
    ProtocolError,
    AbnSample,
    SOF,
    encode_get_abn,
    parse_ascii_line,
)

StatusCallback = Callable[[str], None]
SampleCallback = Callable[[AbnSample], None]
ErrorCallback = Callable[[str], None]


def list_serial_ports() -> list[str]:
    return [p.device for p in list_ports.comports()]


class AbnSerialClient:
    """Connects to a UART, polls or listens for ABN position reports."""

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
        self._lines = LineAssembler()
        self._binary = BinaryFrameAssembler()
        self._mode: Optional[str] = None  # "ascii" | "binary" | None

    @property
    def connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def set_continuous(self, enabled: bool) -> None:
        self._continuous = enabled

    def set_poll_interval(self, seconds: float) -> None:
        self._poll_interval_s = max(0.02, float(seconds))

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

        self._lines.reset()
        self._binary.reset()
        self._mode = None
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

    def request_once(self) -> None:
        """Send one GET ABN poll (works in continuous or on-demand mode)."""
        with self._lock:
            if self._ser is None or not self._ser.is_open:
                raise ConnectionError("not connected")
            try:
                self._ser.write(encode_get_abn())
                self._ser.flush()
            except serial.SerialException as exc:
                raise ConnectionError(f"write failed: {exc}") from exc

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
                            self._ser.write(encode_get_abn())
                            self._ser.flush()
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
        """Demux: lock onto binary after SOF, else treat as ASCII lines."""
        for byte in data:
            if self._mode == "binary" or (self._mode is None and byte == SOF):
                self._mode = "binary"
                try:
                    samples = self._binary.feed(bytes([byte]))
                except ProtocolError as exc:
                    self._on_error(str(exc))
                    self._binary.reset()
                    self._mode = None
                    continue
                for sample in samples:
                    self._on_sample(sample)
                    self._mode = None
                continue

            # ASCII path
            self._mode = "ascii"
            try:
                lines = self._lines.feed(bytes([byte]))
            except ProtocolError as exc:
                self._on_error(str(exc))
                self._lines.reset()
                self._mode = None
                continue
            for line in lines:
                self._mode = None
                if not line.strip():
                    continue
                try:
                    sample = parse_ascii_line(line)
                except ProtocolError as exc:
                    self._on_error(str(exc))
                    continue
                if sample is not None:
                    self._on_sample(sample)
