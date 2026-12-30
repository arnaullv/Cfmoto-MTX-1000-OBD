# Cfmoto-MTX-1000-OBD
Findings on CFmoto OBD Interface trying to reset service intervals

Reverse-engineered UDS diagnostic info for CFMOTO motorcycles, extracted from a
dealer-tool database (`ActiaDiag.db`) and confirmed on a **CFMOTO 1000MT-X
(CF900-2H)** using an OBDLink LX adapter. Nothing here is from CFMOTO; use at
your own risk, on your own bike.

## Status

| Function | Status |
|---|---|
| TPMS: read sensor IDs | **Confirmed working** |
| TPMS: read learn status | Confirmed working (meaning of reply unclear — see below) |
| TPMS: write sensor IDs directly (`2E`) | Untested — format known, not yet tried |
| TPMS: sensor-learn routine (`31`) | Exact procedure known (from dealer-tool source), untested — needs security access |
| Service: read distance remaining, count | **Confirmed working** |
| Service: write distance remaining (`F206`, plain `2E` write) | **Confirmed working** |
| Service: write count, interval | Untested |
| Service: reset routine (`F200`) | Procedure known, security access **solved** — untested on a real bike |
| Quickshifter: read sensor voltage, gear | **Confirmed working** |
| Quickshifter: calibration / self-learning | Full dealer-tool procedure known, **blocked** — engine ECU security access not yet solved |
| Gear self-learning | Full dealer-tool procedure known, **blocked** — same as above |
| Security access (`SID 27`) for dash-gated functions (service reset, TPMS routine) | **Solved** — algorithm recovered from the dealer tool's own `DASH.dll`/`TPMS.dll` and verified by emulating the real code against 200 random seeds |
| Security access for the engine ECU (quickshifter, gear learning) | Still unknown — a different, more complex algorithm in `MSE8.0_ECU.dll`, not yet reversed |

A second source — the dealer tool's own routine definitions, bundled as XML
files rather than extracted from readings — confirmed the exact procedures
below for the CF9002 ECU set. They match what our own bike testing already
showed, and fill in the parts (quickshifter calibration, the real service
reset) that weren't discoverable from readings alone.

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

## Security access (SID 27)

Dealer tools compute the key from the ECU's seed using a per-module DLL
(found as `DASH.dll`, `TPMS.dll`, etc., in the tool's own data). The
**dash's algorithm** (which gates `F200` and the TPMS sensor-learn routine,
both addressed through `714`) has been recovered and verified by running
the real DLL code in an emulator against 200 random seeds — not just read
off a disassembly.

Level 1 (seed request `27 01` / key submit `27 02`):

```
key[0] =  (seed[3] XOR C[3]) & 0xF0
key[1] = (((seed[3] XOR C[3]) & 0xEF) * 4 mod 256) | ((seed[1] XOR C[1]) & 0x03)
key[2] = ((rot2(seed[1] XOR C[1]) XOR (seed[0] XOR C[0])) & 0x3F) XOR (seed[0] XOR C[0])
key[3] = ((seed[0] XOR C[0]) << 4 mod 256) | ((seed[2] XOR C[2]) & 0x0F)
```

`rot2(x)` is an 8-bit arithmetic right shift by 2 (if bit 7 of `x` is set,
the top 2 result bits are set to 1 rather than 0).

| Module | Constant `C` (hex) |
|---|---|
| Dash (`714`) | `34 66 2E 8D` |
| TPMS | `59 3E 88 24` |

```python
def compute_key(seed, const):
    b = bytes(x ^ y for x, y in zip(seed, const))
    b0, b1, b2, b3 = b
    k0 = b3 & 0xF0
    k1 = (((b3 & 0xEF) * 4) & 0xFF) | (b1 & 0x3)
    shifted = ((b1 >> 2) | 0xC0) & 0xFF if b1 & 0x80 else (b1 >> 2) & 0xFF
    k2 = ((shifted ^ b0) & 0x3F) ^ b0
    k3 = ((b0 << 4) & 0xFF) | (b2 & 0xF)
    return bytes([k0, k1, k2, k3])
```

This is implemented in `cfmoto.py` and runs automatically before the
`--reset` write. **Not yet tested on a real bike.** If a dealer tool's
genuine seed/key exchange can be captured on a real unit, that would confirm
or refute this against ground truth.

The engine ECU (`MSE8.0_ECU.dll`, which the quickshifter and gear-learning
routines are gated by) uses a visibly different and more involved routine —
not a simple XOR/shuffle — and hasn't been reversed yet. Help welcome.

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

Direct write (format only, from the service DID definitions — **not yet tested**):

```
1003
2E 08 02 <front 4 bytes> <rear 4 bytes>
```

### Dealer-tool sensor-learn routine (exact procedure, untested)

This is the real "pressure matching" function, separate from writing an ID
directly. Run once per wheel (security access uses the TPMS constant above):

```
10 03                       enter extended session
27 01 → 67 01 <seed>        request seed
27 02 <key>                 key, computed with the TPMS constant (59 3E 88 24)
31 01 53 90 00              start front-wheel matching   (53 91 00 for rear)
→ 71 01 53 90               accepted

poll:
31 03 53 90                 (53 91 for rear)
→ 71 03 53 90 xx ..         byte at position 8: 00 = in progress (retry up to 20x,
                             500 ms apart), 01 = failed, 02 = done

22 08 02                    read back the learned IDs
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

Confirmed write sequence for `F206` (sets the mileage value directly — does
**not** need security access):

```
1003                  → 50 03 ...     (session opened)
2E F2 06 13 88         → 6E F2 06     (wrote 0x1388 = 5000 km)
22 F2 06                → 62 F2 06 13 88  (read back matches)
```

`F200` is the actual **reset routine**, confirmed from the dealer tool's own
procedure to be a single flag byte, not a mileage value:

```
10 03                  enter extended session
27 01 → 67 01 <seed>    request seed
27 02 <key>             submit computed key (see "Security access" above)
→ 67 02                 access granted
2E F2 00 01             write DID F200, data = 01
→ 6E F2 00              reset confirmed
```

Our bike refused the write with `7F 2E 33` (security access needed) before
the key algorithm was known. `cfmoto.py`'s `--reset` now performs the
unlock automatically — **this full chain is untested on a real bike.**

## Quickshifter (engine ECU, 7E0/7E8)

| DID | Name | Format |
|---|---|---|
| `0321` | Shifter sensor voltage | 2 bytes, linear, factor ≈ 0.004883, unit V |
| `0132` | Engaged gear | 1 byte, 0 = neutral |

Both read-only confirmed. Calibration itself is **not** a DID write — it's a
routine control (`31`), and the full guided procedure is now known from the
dealer tool's own source, confirmed for CF9002/CF900-2 (**untested on a real
bike — needs security access**):

**Preconditions** (all read via `22<DID>`, dealer tool checks these before
starting):

| DID | Check |
|---|---|
| `010A` | Battery voltage > 12 V (factor 0.1) |
| `0132` | Gear = neutral |
| `0190` | Clutch pulled in |
| `0237` | Side stand up |
| `0104` | Engine speed 1200–1800 rpm (factor 0.5) |

**Procedure:**

```
10 03                enter extended session
27 01 ...            security access — the engine ECU's algorithm (MSE8.0_ECU.dll)
                     is different from the dash's and NOT yet solved
31 01 FF 04          start quickshifter self-learning
                     (motorcycle on rear-wheel stand, engine idling, neutral)
```

Then, shifting gears in this exact order, pausing ~2 s at each and polling
`22 02 53` / `22 02 54` between shifts for a "stable"/"finished" flag
(`01` = done, `00` = retry, up to 6–20x depending on the step, `03` = aborted):

```
N → 1 → 2 → 3 → 4 → 5 → 6 → 5 → 4 → 3 → 2 → 1 → N
```

Finally:

```
22 02 40             confirms learning completed (01 = success)
```

### Gear self-learning (separate, simpler routine)

Same preconditions pattern (battery, side stand `0237`, clutch `0238`),
then:

```
27 01 ...            security access (engine ECU — not yet solved)
31 01 FF 02          send gear self-learning flag
22 02 30             read learning result (01 = success)
22 02 31             learning deviation angle, factor 0.05, unit degrees
```

### Clearing learned values (separate routines, also security-gated)

```
27 01 ...
31 01 FF 05          clear quickshifter self-learning value
22 02 56             confirms (01 = cleared)
```

```
27 01 ...
31 01 FF 03          clear gear self-learning value
22 02 32             confirms (01 = cleared)
```

## Tools

- `cfmoto.py` — Python script, macOS (direct Bluetooth, no serial port) and
  Windows/Linux (`pyserial`) variants. Supports: read/backup, `--scan`
  (tests all the above DIDs read-only), `--front`/`--rear` (write TPMS IDs),
  `--km`/`--count`/`--interval`/`--reset` (service writes).

## Open questions / help wanted

1. **Security access for the engine ECU** (`MSE8.0_ECU.dll`) — this is the
   remaining blocker for quickshifter calibration and gear self-learning.
   The dash's algorithm (above) was recovered by reversing the dealer
   tool's own key-generation DLLs; the engine ECU uses a different,
   visibly more complex routine in the same family of files that hasn't
   been worked out yet. A CAN capture of a dealer tool actually unlocking
   the engine ECU, or further reversing of that DLL, would help.
2. **Confirm the dash algorithm on real hardware.** It's verified against
   the dealer tool's own code by emulation, but not yet tried against a
   real ECU over CAN.
3. **MMI module (`712`/`792`) silent** on this bike — unclear if it's present
   on CF9002, uses a different address, or needs a wakeup frame first.
4. **Model-code mapping** — the source data ties definitions to internal
   codes like `CF9002`/`FA80`, not retail model names, and no mapping table
   for these specific codes was found in the source data. Confirmations
   from other CFMOTO models/years welcome.
5. **`F204` read refusal (`31`)** — unclear if this DID genuinely doesn't
   exist on this platform or needs a different session/precondition.

## Sources

- `ActiaDiag.db` — a dealer diagnostic tool's database of per-ECU
  parameters, DIDs, and CAN addressing.
- Dealer-tool routine definitions (XML) — step-by-step procedures the same
  tool runs for service resets, sensor matching, calibration, and ECU
  resets, across many CFMOTO ECUs and model codes. These gave the exact
  sequences above; nothing here was guessed.
- Dealer-tool security-access DLLs (per-module `GenerateKeyEx` functions,
  e.g. `DASH.dll`, `TPMS.dll`, `MSE8.0_ECU.dll`) — small 32-bit Windows
  DLLs the dealer tool calls to compute the seed/key response. The dash
  algorithm was recovered by disassembly and confirmed by emulating the
  real code against 200 random seeds.
- Our own CAN logs from a CFMOTO 1000MT-X (CF900-2H / CF9002), taken with
  an OBDLink LX adapter.

## Safety notes

- All of the above was tested with the ignition on, engine off.
- Service writes change what the dash reports; note your current values
  before writing anything.
- Do not attempt writes while riding.
- This is unofficial, reverse-engineered information with no warranty.
