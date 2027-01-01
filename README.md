# CFMOTO OBD Diagnostics (unofficial, community research)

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
| Service: write distance remaining to a chosen value (`F206`, `--km`) | **Confirmed working, with security access** (see note below) |
| Service: write count (`F205`) directly | **Not supported** — confirmed refused (`7F 2E 31`) even with security access granted; no write path for it anywhere in the dealer tool's own data. Only moves by +1, automatically, as a side effect of `--reset` |
| Service: write interval (`F204`) | **Not supported** — not even a valid DID to *read* on this dash (`7F 22 31`); no evidence it exists as a settable value on this platform |
| Service: reset routine, resets distance remaining to a fixed 5000 km (`F200`, `--reset`) | **Confirmed working on a real bike** — seed/key exchange and the write both succeeded (`67 02`, then `6E F2 00`) |
| Quickshifter: read sensor voltage, gear | **Confirmed working** |
| Quickshifter: calibration / self-learning | Full dealer-tool procedure known, **blocked** — engine ECU security access not yet solved |
| Gear self-learning | Full dealer-tool procedure known, **blocked** — same as above |
| Security access (`SID 27`) for dash-gated functions (service reset, TPMS routine) | **Solved and confirmed on a real bike** — algorithm recovered from the dealer tool's own `DASH.dll`/`TPMS.dll`, verified first by emulating the real code against 200 random seeds, then by a genuine seed/key exchange on the bike itself |
| Identifying which ECUs are present (dash, ABS, BCM, engine, T-Box, IMU) | **Confirmed on a real bike** — all six addresses answer (some with data, some with a negative response, both of which mean a module is there) |
| Security access for the engine ECU (quickshifter, gear learning) | **Solved and confirmed on a real bike** — same algorithm as the dash, different constant. `27 01`/`27 02` genuinely granted (`67 02`) on the engine ECU |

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
| ABS | `7E1` | `7E9` | Wheel speeds, valve/pump status, security access unsolved |
| BCM | `715` | `795` | Lights, horn |
| T-Box | `717` | `797` | No response to any DID tested on this bike so far |
| IMU (Bosch MM7.1, guess) | `7D4` | `7DC` | Not in this bike's source data at all — address carried over from other CFMOTO platforms, unconfirmed |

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
| MCU / MCU2 / MCU3 (not used on this bike's known modules — kept for reference) | `5A 1C 33 68` |
| T-Box (`717`) | `2E 48 63 B9` |
| Engine ECU (`7E0`) | `D3 52 23 31` |

`DASH.dll`, `TPMS.dll`, `MCU.dll`×3, and `TBOX.dll` are the exact same
compiled code — confirmed byte-for-byte identical outside the 4-byte
constant — just relinked per module. `MSE8.0_ECU.dll` (the engine ECU) is a
separate, differently-compiled binary with extra CRT/debug scaffolding
around it, but the actual key-generation logic inside turned out to be the
identical formula once traced through — only the constant differs. Each
module was individually verified against 100–200 random seeds by emulation.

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

Implemented in `cfmoto.py`, which performs it automatically before the
`--reset` write. **Confirmed working on a real bike** — see the service
reset section below.

The engine ECU (`MSE8.0_ECU.dll`, which gates quickshifter and
gear-learning) is compiled differently, with extra scaffolding around the
actual logic, but once traced through turned out to be the **same formula**,
just the constant above. Verified by emulation against 200 random seeds,
then **confirmed on a real CF900-2H**: `cfmoto.py --unlock-engine-test`
(read-only — session + `27 01`/`27 02` on `7E0`, no write) produced a
genuine seed/key exchange that the ECU accepted:

```
2701 → 67 01 2B 7C A8 42        (seed)
2702 708ECB8B → 67 02            (our computed key, granted)
```

Security access itself is now solved end to end for both modules this
project has needed it for. What's left is actually running the
quickshifter/gear-learning routines below — untested, and more involved
(engine running, physical gear shifts) than the read-only unlock check.

**ABS is different.** The only ABS key-generation DLL in the source data
(`ABS.dll`) is in the **K-line** folder, not CAN — a larger, different
algorithm (`_GflSec_CalculateKey`/`_seedToKey`), and it isn't confirmed to
apply to the CAN-based ABS on this bike. ABS security access is still
unsolved for CF9002.

**IMU:** this bike's database entry has no IMU module at all — no CAN
address, no DIDs, no key DLL. Every *other* CFMOTO platform's IMU in the
source data sits at the same address (`7D4`/`7DC`), which is my best guess
for this bike's Bosch MM7.1, but it's unconfirmed and could simply not
exist in this data dump yet. If you can scan that address and get a reply,
that's new information worth documenting here.

### Identifying which ECUs are on the bus

`cfmoto.py --identify` sweeps the known/guessed addresses above and reads
battery voltage (`CF00`), a DID defined identically on every CF9002 module
in the source data — so *any* reply (even a negative one) means something
answered at that address, and silence means nothing did. **Confirmed on a
real CF900-2H**, all six addresses answered:

| Module | Reply |
|---|---|
| Dash | `7F 22 31` (present, `CF00` just isn't a valid DID there) |
| ABS | `62 CF 00 03 B1` (present, with data) |
| BCM | `62 CF 00 03 BB` (present, with data) |
| Engine ECU | `7F 22 31` (present) |
| T-Box | `62 CF 00 00 7D` (present, with data) |
| IMU (guessed address `7D4`/`7DC`) | `7F 22 31` (**present** — this address guess, carried over from other CFMOTO platforms, turned out to be right) |

A negative response (`7F 22 ..`) can only come from an ECU that actually
received and processed the request, so it counts as confirmed presence, the
same as a positive one — only silence means nothing is there. This also
corrected an earlier mistake in this project: T-Box was thought to be silent
because an early test used the wrong address (`712`, borrowed from the MMI
guess) — `717` is the right one, and it answers.

The dealer tool itself detects module presence
with its own sequence (`10 C0` enter a diagnostic session, then `21 83`,
checking for a `0x60` byte in a fixed position) — identical across every
ABS/BCM/dash/engine variant in the source data, so it only confirms
presence, not which specific sub-variant is fitted. `--identify` uses the
simpler battery-voltage read instead, which is easier to verify from a log.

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
| `F200` | Reset command | 1 byte, write `01` | **Write confirmed, with security access.** Can't be read (`7F 22 31`) — write-only |
| `F204` | Service interval, km (guessed name) | — | **Not a valid DID on this dash.** Refused on read (`7F 22 31`) regardless of security access, and absent from the dealer tool's own DID list for this ECU entirely |
| `F205` | Service count ("Maintaince times") | 1 byte | Read confirmed. **Read-only** — the dealer tool's own data defines no write service for it, and real writes are refused (`7F 2E 31`) even with security access granted. It only moves by +1, as a side effect of `F200` |
| `F206` | Distance remaining, km | 2 bytes | Read confirmed; write needs security access (see note below) |

Read: `22<DID>`. Write: `1003` (enter extended diagnostic session), then
security access (below), then `2E<DID><data>`.

**`F200` and `F206` writes are security-gated, and confirmed working with
it.** An early test in this project wrote `F206` once *without* unlocking
and it was accepted — every later attempt, including after the `F200` reset
ran, was refused with `7F 2E 33` until security access was granted first.
`cfmoto.py` now performs the unlock automatically before both.

`F204` and `F205`, once security access is correctly granted, are refused
with a *different* code — `7F 2E 31` ("request out of range"), not a
security error. Combined with the dealer tool's own data defining no write
path for either, that means they're simply not settable this way, not that
the unlock is wrong. See the table below.

Confirmed write sequence for `F206`:

```
1003                    → 50 03 ...     (session opened)
27 01 → 67 01 <seed>     request seed
27 02 <key>              submit computed key (see "Security access" above)
→ 67 02                  access granted
2E F2 06 13 88            → 6E F2 06     (wrote 0x1388 = 5000 km)
22 F2 06                   → 62 F2 06 13 88  (read back matches)
```

`F200` is the actual **reset routine** — a single flag byte, not a mileage
value — and this exact sequence has been run successfully on a real bike:

```
10 03                  enter extended session
27 01 → 67 01 <seed>    request seed
27 02 <key>             submit computed key (see "Security access" above)
→ 67 02                 access granted
2E F2 00 01             write DID F200, data = 01
→ 6E F2 00              reset confirmed
```

**Confirmed on a real CF900-2H**: `67 02` (access granted) followed by
`6E F2 00` (write accepted). The service count (`F205`) went from `02` to
`03`, and the remaining distance (`F206`) read back as a fixed **`5000` km
every time** afterwards — this is `F200`'s built-in default, not a value you
choose. To set a specific distance instead, write `F206` directly with
`--km <value>` (see above) — that accepts any number, not just 5000.
`cfmoto.py`'s `--reset` performs the default-reset sequence automatically;
use `--km` instead when you want a particular figure.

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
27 01 ...            security access (engine ECU — solved, see above; untested on hardware)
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
  (tests all the above DIDs read-only), `--identify` (which ECUs respond),
  `--front`/`--rear` (write TPMS IDs), `--km`/`--reset` (service writes —
  `--count`/`--interval` are refused and explained, not attempted), and
  `--unlock-engine-test` (read-only check of the engine-ECU security access).

## Open questions / help wanted

1. **Actually run the quickshifter-calibration / gear-self-learning
   routines.** Security access for the engine ECU is now solved *and*
   confirmed on real hardware (constant `D3 52 23 31`) — the remaining work
   is trying the routine control sequences documented above for real, which
   needs the engine running and the preconditions met, so go carefully.
   **ABS security access is still unsolved** — the only ABS key DLL found is
   for the unrelated K-line variant; a CAN capture of a dealer tool
   unlocking the CAN-based ABS, or further reversing of that DLL, would
   help.
2. **Why did one early `F206` write succeed without security access**, when
   every later attempt (including after a successful `F200` reset) was
   refused with `7F 2E 33`? Possibly a one-off quirk of the ECU's state at
   the time; treating every `F2xx` write as needing the unlock has worked
   reliably since.
3. **MMI module (`712`/`792`) silent** on this bike — unclear if it's present
   on CF9002, uses a different address, or needs a wakeup frame first.
4. **Model-code mapping** — the source data ties definitions to internal
   codes like `CF9002`/`FA80`, not retail model names, and no mapping table
   for these specific codes was found in the source data. Confirmations
   from other CFMOTO models/years welcome.
5. ~~`F204` read refusal~~ — resolved: confirmed not a valid DID on this
   platform, in the dealer tool's own data and in repeated real tests.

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
