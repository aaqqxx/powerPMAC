# TMC4671 ABN Encoder Serial GUI

Host-side Python GUI that polls a serial-attached MCU for the TMC4671
**ABN_DECODER_COUNT** (register `0x27`) value and displays it as a
**signed 24-bit** position.

Framing matches what a serial debug assistant shows for the real device
(raw HEX, fixed 5-byte frames). This is **not** the earlier ASCII
`GET ABN` / `ABN <u24>` assumption.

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
4. Optionally switch register to **0x28 ABN_DECODER_COUNT_N**.

### Offline mock device (no hardware)

```bash
# terminal 1
python3 mock_device.py --start -5 --step 1
# prints e.g. /dev/pts/3

# terminal 2
python3 gui.py
# connect to that PTY path
```

### Tests

```bash
python3 test_protocol.py
```

## Confirmed UART protocol (serial assistant parity)

| Setting | Value |
| --- | --- |
| UART | 8 data bits, no parity, 1 stop bit (8N1) |
| Suggested baud | 115200 (GUI selectable) |
| Framing | Fixed **5-byte** raw binary / HEX |

### Registers (TMC4671 datasheet)

| Address | Name | Width | Meaning |
| --- | --- | --- | --- |
| `0x27` | `ABN_DECODER_COUNT` | s24 | Raw ABN decoder count |
| `0x28` | `ABN_DECODER_COUNT_N` | s24 | Count latched on N (optional) |

### 5-byte HEX frames

**Host → device** (read `ABN_DECODER_COUNT`):

```text
SEND  27 00 00 00 00
```

**Device → host**:

```text
RECV  27 00 XX YY ZZ
```

**Position (signed 24-bit, two's complement)** from `XX YY ZZ` (big-endian):

```text
raw_u24 = (XX << 16) | (YY << 8) | ZZ
if raw_u24 & 0x800000:          # bit 23 set
    position = raw_u24 - 0x1000000
else:
    position = raw_u24
```

Same pattern for `0x28`:

```text
SEND  28 00 00 00 00
RECV  28 00 XX YY ZZ
```

### Serial assistant how-to

1. Open the MCU UART port at the same baud as the GUI (typically 115200 8N1).
2. Set the tool to **HEX** send/receive (not ASCII text).
3. Send: `27 00 00 00 00`.
4. Expect five HEX bytes back: `27 00 XX YY ZZ`.
5. Convert `XX YY ZZ` with the signed-24 formula above — the GUI's
   **Position (s24)** field should match that value.
6. For N-latch (if firmware exposes it), send `28 00 00 00 00` instead.

## GUI status / errors

The status line and log report:

- **port open fail** — cannot open the selected device
- **framing** — unexpected register / flag byte or soft-resync
- **timeout** — continuous mode with no reply for ~10 poll intervals
- **write/read failed** — pyserial I/O errors

The position panel shows:

- **Position (s24)** — signed decimal (primary)
- **Raw u24 hex / dec** — `XX YY ZZ` before sign extension
- **RX** — last 5-byte frame as space-separated HEX

## Layout

| File | Role |
| --- | --- |
| `gui.py` | Tkinter UI |
| `protocol.py` | 5-byte framing + signed 24-bit helpers |
| `serial_client.py` | pyserial reader / poller |
| `mock_device.py` | PTY mock MCU |
| `test_protocol.py` | Parser unit tests |
| `requirements.txt` | `pyserial` |
