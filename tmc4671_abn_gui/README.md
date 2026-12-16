# TMC4671 ABN Encoder Serial GUI

Host-side Python GUI that polls a serial-attached MCU for the TMC4671
**ABN_DECODER_COUNT** (register `0x27`) value and displays it.

This `powerpmac` tree is an EPICS Power PMAC motor driver; it does **not**
contain TMC4671 firmware or an existing UART protocol. The framing below is
therefore an **assumed host ↔ firmware contract** and must be confirmed /
implemented on the MCU.

## Requirements

- Python 3.9+
- `pyserial`
- Tkinter (usually `python3-tk` on Debian/Ubuntu)

```bash
cd tmc4671_abn_gui
pip install -r requirements.txt
# Debian/Ubuntu if needed:
# sudo apt install python3-tk
```

## Run

```bash
cd tmc4671_abn_gui
python3 gui.py
```

1. Select serial port and baud (default **115200 8N1**).
   Pseudo-terminals from `mock_device.py` often do not appear in the
   Refresh list — type the printed `/dev/pts/N` path into **Port**.
2. **Connect**.
3. Leave **Continuous poll** enabled, or use **Read once**.

### Offline mock device (no hardware)

```bash
# terminal 1
python3 mock_device.py
# prints e.g. /dev/pts/3

# terminal 2
python3 gui.py
# connect to that PTY path
```

### Tests

```bash
python3 test_protocol.py
```

## Assumed UART protocol (needs firmware confirmation)

| Setting | Value |
| --- | --- |
| UART | 8 data bits, no parity, 1 stop bit (8N1) |
| Suggested baud | 115200 (GUI selectable) |
| Line endings | `\n` (LF); `\r\n` accepted on RX |

### Registers (TMC4671 datasheet)

| Address | Name | Width | Meaning |
| --- | --- | --- | --- |
| `0x27` | `ABN_DECODER_COUNT` | u24 | Raw ABN decoder count (modulo PPR) |
| `0x28` | `ABN_DECODER_COUNT_N` | u24 | Count latched on N (optional) |

The MCU is expected to SPI-read these from the TMC4671 and forward them over UART.

### ASCII framing (primary)

**Host → device**

```text
GET ABN\n
```

**Device → host**

```text
ABN <count>\n
```

`<count>` is unsigned decimal or `0x`-hex, range `0 .. 0xFFFFFF`
(bits 23:0 of `ABN_DECODER_COUNT`).

Optional N-latch report:

```text
ABN_N <count>\n
```

Errors:

```text
ERR <message>\n
```

### Binary framing (optional)

```text
SOF(0xAA) | TYPE | COUNT_LO | COUNT_MID | COUNT_HI | XOR
```

- `TYPE 0x01` = `ABN_DECODER_COUNT`
- `TYPE 0x02` = `ABN_DECODER_COUNT_N`
- `XOR = TYPE ^ COUNT_LO ^ COUNT_MID ^ COUNT_HI`
- Count is little-endian u24

## GUI status / errors

The status line and log report:

- **port open fail** — cannot open the selected device
- **framing** — unexpected ASCII line or bad binary SOF/type
- **checksum** — binary XOR mismatch
- **timeout** — continuous mode with no reply for ~10 poll intervals
- **device error** — `ERR ...` line from firmware

## Layout

| File | Role |
| --- | --- |
| `gui.py` | Tkinter UI |
| `protocol.py` | Framing + TMC4671 register constants |
| `serial_client.py` | pyserial reader / poller |
| `mock_device.py` | PTY mock MCU |
| `test_protocol.py` | Parser unit tests |
| `requirements.txt` | `pyserial` |
