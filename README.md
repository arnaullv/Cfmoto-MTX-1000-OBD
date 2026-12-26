# Cfmoto-MTX-1000-OBD
Findings on CFmoto OBD Interfacem trying to reset service intervals

Reverse-engineered UDS diagnostic info for CFMOTO motorcycles, extracted from a
dealer-tool database (`ActiaDiag.db`) and confirmed on a **CFMOTO 1000MT-X
(CF900-2H)** using an OBDLink LX adapter. Nothing here is from CFMOTO; use at
your own risk, on your own bike.

## Status

| Function | Status |
|---|---|
| TPMS: read sensor IDs | **Confirmed working** |
| TPMS: read learn status | Confirmed working (meaning of reply unclear — see below) |
| TPMS: write sensor IDs | Untested — format known, not yet tried |
| Service: read distance remaining, count | **Confirmed working** |
| Service: write distance remaining | **Confirmed working** |
| Service: write count, interval | Untested |
| Service: reset routine | **Blocked** — refused with "security access needed" |
| Quickshifter: read sensor voltage, gear | **Confirmed working** |
| Quickshifter: calibration / learn | **Not found** — no command identified yet |

## Connection

- CAN bus, 500 kbit/s, on OBD pins 6 (CAN-H) and 14 (CAN-L). Some other
  CFMOTO platforms in the source database use pins 3/11 instead — unconfirmed
  on this bike.
- Standard ISO 15765-4 (CAN 11-bit, 500 kbit/s) addressing.
- Adapter: OBDLink LX (Bluetooth Classic — Android/Windows/Linux; does not
  pair as a serial port on macOS the same way, see `/mac-notes.md`). An
  ELM327-class adapter likely can't send the multi-frame TPMS write; the LX's
  STN chipset can with explicit flow-control settings (see below).

### Module addresses (CF9002 platform)

| Module | Request ID | Response ID | Notes |
|---|---|---|---|
| Dash / cluster | `714` | `794` | TPMS data and most service DIDs live here |
| MMI | `712` | `792` | No response to any DID tested — may not exist on this platform, or uses different addressing |
| Engine ECU | `7E0` | `7E8` | Quickshifter voltage, gear |

### Adapter init sequence (confirmed working)

```
ATZ
ATE0
ATL0
STP33
ATH0
ATCAF1
ATSTFF
ATSH714
ATCRA794
STCFCPA714,794
STCSEGR1
STCSEGT1
ATFCSH714
ATFCSD300000
ATFCSM1
```

The `ATFCS*` flow-control lines were the fix for a long reply (TPMS IDs, 11
data bytes) coming back as `NO DATA` without them.

## TPMS

| DID | Name | Format |
|---|---|---|
| `0802` | Sensor IDs | 4 bytes front ID + 4 bytes rear ID, hex, read-only confirmed |
| `0600` | Learn status | 1 byte per wheel; database says `1` = learned, `2` = not learned |

Read: `220802` → reply `62 08 02 <front 4 bytes> <rear 4 bytes>`.

Confirmed on this bike: IDs read back correctly once the flow-control lines
above were added. `0600` consistently reads `22` (not learned, per the
database's table) even though valid IDs are stored and the dash shows live
tyre pressure — the exact meaning of this status byte is still unclear.

Write (format only, from the service DID definitions — **not yet tested**):

```
1003
2E 08 02 <front 4 bytes> <rear 4 bytes>
```

## Service interval / reset

| DID | Name | Format | Result |
|---|---|---|---|
| `F200` | Reset command | 1 byte, write `01` | Refused: `7F 2E 33` (security access needed) |
| `F204` | Service interval, km | 1–2 bytes | Dash refused even the **read**: `7F 22 31` |
| `F205` | Service count | 1 byte | Read confirmed (`02`) |
| `F206` | Distance remaining, km | 2 bytes | **Read and write confirmed** |

Read: `22<DID>`. Write: `1003` (enter extended diagnostic session) then
`2E<DID><data>`.

Confirmed write sequence for `F206`:

```
1003                  → 50 03 ...     (session opened)
2E F2 06 13 88         → 6E F2 06     (wrote 0x1388 = 5000 km)
22 F2 06                → 62 F2 06 13 88  (read back matches)
```

`F200` (the actual reset routine) is gated behind UDS security access (seed/key),
which we don't have yet — see "Open questions" below.

## Quickshifter (engine ECU)

| DID | Name | Format |
|---|---|---|
| `0321` | Shifter sensor voltage | 2 bytes, linear, factor ≈ 0.004883, unit V |
| `0132` | Engaged gear | 1 byte, 0 = neutral |

Both read-only confirmed. No learn/calibration DID or routine has been found
in the source database for this ECU — calibration may be done by a routine
control (`31 01 ...`) rather than a DID, which hasn't been explored yet.

## Tools

- `cfmoto.py` — Python script, macOS (direct Bluetooth, no serial port) and
  Windows/Linux (`pyserial`) variants. Supports: read/backup, `--scan`
  (tests all the above DIDs read-only), `--front`/`--rear` (write TPMS IDs),
  `--km`/`--count`/`--interval`/`--reset` (service writes).

## Open questions / help wanted

1. **Security access algorithm** for the `F200` service-reset routine
   (seed/key exchange, service `27`). A CAN capture of a dealer tool
   performing a reset would likely solve this.
2. **Quickshifter calibration command** — not present in the source database
   under the DIDs we've checked; may be a routine-control service (`31`)
   rather than a DID.
3. **MMI module (`712`/`792`) silent** on this bike — unclear if it's present
   on CF9002, uses a different address, or needs a wakeup frame first.
4. **Model-code mapping** — the source database ties definitions to internal
   codes like `CF9002`, not retail model names. Confirmations from other
   CFMOTO models/years welcome.
5. **`F204` read refusal (`31`)** — unclear if this DID genuinely doesn't
   exist on this platform or needs a different session/precondition.

## Safety notes

- All of the above was tested with the ignition on, engine off.
- Service writes change what the dash reports; note your current values
  before writing anything.
- Do not attempt writes while riding.
- This is unofficial, reverse-engineered information with no warranty.
