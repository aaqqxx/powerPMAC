#!/usr/bin/env python3
"""Tkinter GUI: read TMC4671 ABN_DECODER_COUNT over UART.

Run from this directory::

    pip install -r requirements.txt
    python3 gui.py

See README.md for the assumed serial protocol (firmware must match).
"""

from __future__ import annotations

import queue
import tkinter as tk
from tkinter import ttk, messagebox

from protocol import (
    TMC4671_ABN_DECODER_COUNT,
    TMC4671_ABN_DECODER_COUNT_N,
    AbnSample,
)
from serial_client import AbnSerialClient, list_serial_ports

BAUD_RATES = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
DEFAULT_BAUD = 115200


class AbnGui(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("TMC4671 ABN Encoder")
        self.geometry("640x480")
        self.minsize(520, 400)

        self._events: queue.Queue = queue.Queue()
        self._client = AbnSerialClient(
            on_sample=lambda s: self._events.put(("sample", s)),
            on_status=lambda m: self._events.put(("status", m)),
            on_error=lambda m: self._events.put(("error", m)),
        )
        self._sample_count = 0

        self._build()
        self._refresh_ports()
        self.after(50, self._drain_events)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        pad = {"padx": 8, "pady": 4}

        conn = ttk.LabelFrame(self, text="Serial connection")
        conn.pack(fill=tk.X, **pad)

        ttk.Label(conn, text="Port").grid(row=0, column=0, sticky=tk.W, padx=4, pady=4)
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(conn, textvariable=self.port_var, width=28)
        self.port_combo.grid(row=0, column=1, sticky=tk.W, padx=4, pady=4)
        ttk.Button(conn, text="Refresh", command=self._refresh_ports).grid(
            row=0, column=2, padx=4, pady=4
        )

        ttk.Label(conn, text="Baud").grid(row=0, column=3, sticky=tk.W, padx=4, pady=4)
        self.baud_var = tk.StringVar(value=str(DEFAULT_BAUD))
        ttk.Combobox(
            conn,
            textvariable=self.baud_var,
            values=[str(b) for b in BAUD_RATES],
            width=10,
            state="readonly",
        ).grid(row=0, column=4, sticky=tk.W, padx=4, pady=4)

        self.connect_btn = ttk.Button(conn, text="Connect", command=self._toggle_connect)
        self.connect_btn.grid(row=0, column=5, padx=4, pady=4)

        ctrl = ttk.LabelFrame(self, text="Read mode")
        ctrl.pack(fill=tk.X, **pad)

        self.continuous_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            ctrl,
            text="Continuous poll (GET ABN)",
            variable=self.continuous_var,
            command=self._on_mode_change,
        ).grid(row=0, column=0, sticky=tk.W, padx=4, pady=4)

        ttk.Label(ctrl, text="Interval (ms)").grid(row=0, column=1, sticky=tk.W, padx=4)
        self.interval_var = tk.StringVar(value="100")
        ttk.Entry(ctrl, textvariable=self.interval_var, width=8).grid(
            row=0, column=2, sticky=tk.W, padx=4, pady=4
        )
        ttk.Button(ctrl, text="Apply", command=self._on_mode_change).grid(
            row=0, column=3, padx=4, pady=4
        )
        ttk.Button(ctrl, text="Read once", command=self._read_once).grid(
            row=0, column=4, padx=4, pady=4
        )

        pos = ttk.LabelFrame(self, text="ABN encoder position (TMC4671)")
        pos.pack(fill=tk.X, **pad)

        self.count_var = tk.StringVar(value="—")
        self.hex_var = tk.StringVar(value="—")
        self.reg_var = tk.StringVar(value=f"register 0x{TMC4671_ABN_DECODER_COUNT:02X}")
        self.source_var = tk.StringVar(value="")

        ttk.Label(pos, text="Count (dec)").grid(row=0, column=0, sticky=tk.W, padx=8, pady=4)
        ttk.Label(pos, textvariable=self.count_var, font=("TkFixedFont", 28, "bold")).grid(
            row=0, column=1, sticky=tk.W, padx=8, pady=4
        )
        ttk.Label(pos, text="Count (hex)").grid(row=1, column=0, sticky=tk.W, padx=8, pady=4)
        ttk.Label(pos, textvariable=self.hex_var, font=("TkFixedFont", 18)).grid(
            row=1, column=1, sticky=tk.W, padx=8, pady=4
        )
        ttk.Label(pos, textvariable=self.reg_var).grid(
            row=2, column=0, columnspan=2, sticky=tk.W, padx=8, pady=2
        )
        ttk.Label(pos, textvariable=self.source_var).grid(
            row=3, column=0, columnspan=2, sticky=tk.W, padx=8, pady=2
        )

        status = ttk.LabelFrame(self, text="Status / errors")
        status.pack(fill=tk.BOTH, expand=True, **pad)

        self.status_var = tk.StringVar(value="idle — select a port and Connect")
        ttk.Label(status, textvariable=self.status_var, wraplength=580).pack(
            anchor=tk.W, padx=8, pady=4
        )

        self.log = tk.Text(status, height=10, wrap=tk.WORD, state=tk.DISABLED)
        self.log.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        hint = (
            "Protocol: host sends 'GET ABN\\n'; device replies 'ABN <u24>\\n' "
            f"(ABN_DECODER_COUNT @ 0x{TMC4671_ABN_DECODER_COUNT:02X}). "
            "See README.md."
        )
        ttk.Label(self, text=hint, wraplength=620, foreground="#444").pack(
            fill=tk.X, padx=8, pady=4
        )

    def _refresh_ports(self) -> None:
        ports = list_serial_ports()
        self.port_combo["values"] = ports
        if ports and not self.port_var.get():
            self.port_var.set(ports[0])
        elif not ports:
            self.port_var.set("")
            self._set_status("no serial ports found")

    def _toggle_connect(self) -> None:
        if self._client.connected:
            self._client.disconnect()
            self.connect_btn.configure(text="Connect")
            return

        port = self.port_var.get().strip()
        if not port:
            messagebox.showerror("Port", "Select a serial port.")
            return
        try:
            baud = int(self.baud_var.get())
        except ValueError:
            messagebox.showerror("Baud", "Invalid baud rate.")
            return

        self._on_mode_change()
        try:
            self._client.connect(port, baud)
        except ConnectionError as exc:
            self._set_status(str(exc), error=True)
            messagebox.showerror("Connect failed", str(exc))
            return
        self.connect_btn.configure(text="Disconnect")

    def _on_mode_change(self) -> None:
        continuous = bool(self.continuous_var.get())
        self._client.set_continuous(continuous)
        try:
            ms = float(self.interval_var.get())
        except ValueError:
            ms = 100.0
            self.interval_var.set("100")
        self._client.set_poll_interval(ms / 1000.0)

    def _read_once(self) -> None:
        if not self._client.connected:
            messagebox.showwarning("Not connected", "Connect to a serial port first.")
            return
        try:
            self._client.request_once()
            self._set_status("poll sent: GET ABN")
        except ConnectionError as exc:
            self._set_status(str(exc), error=True)

    def _drain_events(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "sample":
                    self._show_sample(payload)
                elif kind == "status":
                    # connect() calls disconnect() first, which queues
                    # "disconnected"; only flip the button when truly idle.
                    if payload == "disconnected" and not self._client.connected:
                        self.connect_btn.configure(text="Connect")
                        self._set_status(payload)
                    elif payload != "disconnected":
                        self._set_status(payload)
                elif kind == "error":
                    self._set_status(payload, error=True)
        except queue.Empty:
            pass
        self.after(50, self._drain_events)

    def _show_sample(self, sample: AbnSample) -> None:
        self._sample_count += 1
        self.count_var.set(str(sample.count))
        self.hex_var.set(f"0x{sample.count:06X}")
        reg = sample.register
        name = (
            "ABN_DECODER_COUNT_N"
            if reg == TMC4671_ABN_DECODER_COUNT_N
            else "ABN_DECODER_COUNT"
        )
        self.reg_var.set(f"{name} register 0x{reg:02X}")
        self.source_var.set(f"source={sample.source}  samples={self._sample_count}")
        self._append_log(f"OK  {sample.raw}")
        self._set_status("receiving ABN data")

    def _set_status(self, message: str, error: bool = False) -> None:
        prefix = "ERROR: " if error else ""
        self.status_var.set(prefix + message)
        if error:
            self._append_log(f"ERR {message}")

    def _append_log(self, line: str) -> None:
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, line + "\n")
        self.log.see(tk.END)
        # Keep log bounded
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > 400:
            self.log.delete("1.0", "100.0")
        self.log.configure(state=tk.DISABLED)

    def _on_close(self) -> None:
        self._client.disconnect()
        self.destroy()


def main() -> None:
    app = AbnGui()
    app.mainloop()


if __name__ == "__main__":
    main()
