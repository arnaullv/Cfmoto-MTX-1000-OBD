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
| TPMS: write sensor IDs directly (`2E`) | Untested — format known, not yet tried |
| TPMS: sensor-learn routine (`31`) | Exact procedure known (from dealer-tool source), untested — needs security access |
| Service: read distance remaining, count | **Confirmed working** |
| Service: write distance remaining (`F206`, plain `2E` write) | **Confirmed working** |
| Service: write count, interval | Untested |
| Service: reset routine (`F200`) | Exact procedure known, **blocked on security access** |
| Quickshifter: read sensor voltage, gear | **Confirmed working** |
| Quickshifter: calibration / self-learning | Full dealer-tool procedure known, **blocked on security access** |
| Gear self-learning | Full dealer-tool procedure known, **blocked on security access** |
| Security access (`SID 27`, seed/key) | **Unknown** — the algorithm is not present in the dealer-tool data files; it's called internally by the tool itself |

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

### Dealer-tool sensor-learn routine (exact procedure, untested — needs security access)

This is the real "pressure matching" function, separate from writing an ID
directly. Run once per wheel:

```
10 03                       enter extended session
27 01 ...                   security access (seed/key — see "Open questions")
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
27 01 ...              security access (seed/key — blocked, see below)
2E F2 00 01             write DID F200, data = 01
→ 6E F2 00              reset confirmed
```

Our bike refused this with `7F 2E 33` (security access needed), which the
dealer-tool source confirms is required — not a missing feature, just a
locked one.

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
27 01 ...            security access (seed/key — blocked, see below)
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
27 01 ...            security access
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

1. **Security access algorithm (`SID 27`)** — this is now the single
   blocker for everything above. It is **not** stored as data anywhere in
   the dealer tool's files; the tool computes the key from the seed
   internally (confirmed by checking the full set of routine definitions
   for every CFMOTO ECU in the source data, not just this bike's). Likely
   next steps: a CAN bus capture of the dealer tool actually performing a
   security-gated operation (would show the seed and the corresponding
   key, which may be reversible), or disassembly of the dealer tool
   software itself.
2. **MMI module (`712`/`792`) silent** on this bike — unclear if it's present
   on CF9002, uses a different address, or needs a wakeup frame first.
3. **Model-code mapping** — the source data ties definitions to internal
   codes like `CF9002`/`FA80`, not retail model names, and no mapping table
   for these specific codes was found in the source data. Confirmations
   from other CFMOTO models/years welcome.
4. **`F204` read refusal (`31`)** — unclear if this DID genuinely doesn't
   exist on this platform or needs a different session/precondition.

## Sources

- `ActiaDiag.db` — a dealer diagnostic tool's database of per-ECU
  parameters, DIDs, and CAN addressing.
- Dealer-tool routine definitions (XML) — step-by-step procedures the same
  tool runs for service resets, sensor matching, calibration, and ECU
  resets, across many CFMOTO ECUs and model codes. These gave the exact
  sequences above; nothing here was guessed.
- Our own CAN logs from a CFMOTO 1000MT-X (CF900-2H / CF9002), taken with
  an OBDLink LX adapter.

## Safety notes

- All of the above was tested with the ignition on, engine off.
- Service writes change what the dash reports; note your current values
  before writing anything.
- Do not attempt writes while riding.
- This is unofficial, reverse-engineered information with no warranty.
