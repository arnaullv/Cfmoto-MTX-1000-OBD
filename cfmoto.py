#!/usr/bin/env python3
"""CFMOTO 1000MT-X diagnostics on a Mac with an OBDLink LX. Not yet verified on a Mac.

  cfmoto.py ADDRESS                                        read and back up
  cfmoto.py ADDRESS --scan                                 also test other functions
  cfmoto.py ADDRESS --km 5000                              set distance remaining
  cfmoto.py ADDRESS --count 3                              set service count
  cfmoto.py ADDRESS --front 1A2B3C4D --rear 5E6F7A8B       write TPMS IDs
"""
import argparse, datetime, os, re, sys, time

import objc
from Foundation import NSObject, NSRunLoop, NSDate
from IOBluetooth import IOBluetoothDevice

class BluetoothError(Exception):
    pass

def pump(seconds):
    """Let macOS deliver Bluetooth events."""
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(seconds))

class Delegate(NSObject):
    def init(self):
        self = objc.super(Delegate, self).init()
        self.buf = bytearray()
        return self

    def rfcommChannelData_data_length_(self, channel, data, length):
        self.buf += bytes(data[:length])

class Port:
    """Behaves like the parts of serial.Serial that the main script uses."""
    def __init__(self, name, *args, **kwargs):
        if re.fullmatch(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", name):
            self.device = IOBluetoothDevice.deviceWithAddressString_(name.replace(":", "-"))
            if self.device is None:
                raise BluetoothError(f"no device at address {name}")
        else:
            paired = IOBluetoothDevice.pairedDevices() or []
            found = [d for d in paired if name.lower() in str(d.name()).lower()]
            if not found:
                raise BluetoothError(f"no paired device containing '{name}': {[str(d.name()) for d in paired]}")
            self.device = found[0]
        number = 1
        for record in self.device.services() or []:
            status, channel_id = record.getRFCOMMChannelID_(None)
            if status == 0:
                number = channel_id
                break
        self.delegate = Delegate.alloc().init()
        status, self.channel = self.device.openRFCOMMChannelSync_withChannelID_delegate_(
            None, number, self.delegate)
        if status != 0 or self.channel is None:
            self.device.closeConnection()
            raise BluetoothError(f"could not open channel {number}, error {status}")

    def write(self, data):
        status = self.channel.writeSync_length_(data, len(data))
        if status != 0:
            raise BluetoothError(f"write failed, error {status}")

    def read(self, size):
        if not self.delegate.buf:
            pump(0.1)
        out = bytes(self.delegate.buf[:size])
        del self.delegate.buf[:size]
        return out

    def reset_input_buffer(self):
        pump(0.05)
        self.delegate.buf.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.channel.closeChannel()
        self.device.closeConnection()

SETUP = ["ATE0", "ATL0", "STP33", "ATH0", "ATCAF1", "ATSTFF", "ATSH714",
         "ATCRA794", "STCFCPA714,794", "STCSEGR1", "STCSEGT1",
         "ATFCSH714", "ATFCSD300000", "ATFCSM1"]
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cfmoto_") + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".log"

def send(port, cmd, timeout=8):
    port.reset_input_buffer()
    port.write((cmd + "\r").encode())
    buf, end = b"", time.time() + timeout
    while b">" not in buf:
        if time.time() > end:
            sys.exit(f"No answer to {cmd}. Check the port, ignition and pairing.")
        buf += port.read(64)
    text = buf.decode(errors="replace").replace(">", "").strip().replace("\r", "\n")
    with open(LOG, "a") as f:
        f.write(f"> {cmd}\n{text}\n")
    print(f"> {cmd}\n{text}")
    return text

def connect(name, tries=4):
    """Open the port, give the Bluetooth link time to come up and wait for a prompt."""
    error = "no prompt from the adapter"
    for n in range(1, tries + 1):
        print(f"Connecting to {name} (attempt {n} of {tries})...")
        port = None
        try:
            port = Port(name)
            time.sleep(3)
            port.write(b"\r")
            buf, end = b"", time.time() + 5
            while time.time() < end:
                buf += port.read(64)
                if b">" in buf:
                    time.sleep(0.5)
                    return port
        except (OSError, BluetoothError) as e:
            error = str(e)
        if port:
            port.close()
        time.sleep(3)
    sys.exit(f"Could not connect: {error}. Close OBD Auto Doctor and other apps, then retry.")

def payload(text):
    """Join the reply into one hex string, dropping frame numbers and length lines."""
    out = ""
    for line in text.splitlines():
        line = re.sub(r"^\s*[0-9A-F]:", "", line).replace(" ", "")
        if len(line) % 2 == 0 and re.fullmatch(r"[0-9A-F]+", line):
            out += line
    return out

def read_ids(port):
    m = re.search(r"620802([0-9A-F]{8})([0-9A-F]{8})", payload(send(port, "220802")))
    return m.groups() if m else None

# (module, request ID, reply ID, DIDs to try)
SCAN = [("Dash", "714", "794", ["F200", "F204", "F205", "F206"]),
        ("MMI", "712", "792", ["F200", "F204", "F205", "F206"]),
        ("Engine ECU", "7E0", "7E8", ["0321", "0132"])]

def scan(port):
    """Read-only: tries service and quickshifter DIDs and reports which answer."""
    results = []
    for name, req, resp, dids in SCAN:
        for cmd in ("ATSH" + req, "ATCRA" + resp, f"STCFCPA{req},{resp}"):
            send(port, cmd)
        for did in dids:
            reply = payload(send(port, "22" + did))
            ok = "62" + did in reply
            neg = re.search(r"7F22([0-9A-F]{2})", reply)
            status = "answers" if ok else f"refused ({neg.group(1)})" if neg else "no data"
            results.append(f"{name:11} {did}  {status}")
    summary = "\n".join(results)
    print("\n" + summary)
    with open(LOG, "a") as f:
        f.write(summary + "\n")

DASH_KEY_CONST = bytes.fromhex("34662E8D")

def compute_key(seed, const=DASH_KEY_CONST):
    """Reversed from DASH.dll / TPMS.dll GenerateKeyEx (level 1). Verified by
    emulating the real DLL code against 200 random seeds, not just read off
    the disassembly."""
    b = bytes(x ^ y for x, y in zip(seed, const))
    b0, b1, b2, b3 = b
    k0 = b3 & 0xF0
    k1 = (((b3 & 0xEF) * 4) & 0xFF) | (b1 & 0x3)
    shifted = ((b1 >> 2) | 0xC0) & 0xFF if b1 & 0x80 else (b1 >> 2) & 0xFF
    k2 = ((shifted ^ b0) & 0x3F) ^ b0
    k3 = ((b0 << 4) & 0xFF) | (b2 & 0xF)
    return bytes([k0, k1, k2, k3])

def unlock(port, const=DASH_KEY_CONST):
    """SID 27 security access, level 1. Needed for the dash's gated writes
    (confirmed: F200 service reset). Not the algorithm for the engine ECU."""
    reply = payload(send(port, "2701"))
    m = re.search("6701([0-9A-F]{8})", reply)
    if not m:
        return False, f"no seed received: {reply}"
    seed = bytes.fromhex(m.group(1))
    key = compute_key(seed, const)
    reply = payload(send(port, "2702" + key.hex().upper()))
    if "6702" in reply:
        return True, None
    neg = re.search("7F27([0-9A-F]{2})", reply)
    return False, NRC.get(neg.group(1), neg.group(1)) if neg else reply

NRC = {"13": "wrong length", "22": "conditions not met", "31": "not supported or out of range",
       "33": "security access needed", "7E": "wrong session", "7F": "wrong session"}

def read_value(port, did):
    reply = payload(send(port, "22" + did))
    m = re.search("62" + did + "([0-9A-F]+)", reply)
    return int(m.group(1), 16) if m else None

def write_value(port, label, did, value, size, need_unlock=False):
    old = read_value(port, did)
    print(f"\n{label} ({did}): now {'not readable' if old is None else old}, new {value}")
    if input("Write it? Type YES: ") != "YES":
        return
    if "5003" not in payload(send(port, "1003")):
        print("Extended session refused, nothing written.")
        return
    if need_unlock:
        ok, reason = unlock(port)
        if not ok:
            print(f"Security access refused: {reason}")
            return
        print("Security access granted.")
    reply = payload(send(port, f"2E{did}{value:0{size * 2}X}"))
    neg = re.search("7F2E([0-9A-F]{2})(?!.*6E" + did + ")", reply)
    if "6E" + did in reply:
        print("Write accepted.")
    elif neg:
        print(f"Refused: {neg.group(1)} ({NRC.get(neg.group(1), 'unknown reason')})")
    else:
        print("No confirmation from the dash.")
    print(f"Read back: {read_value(port, did)}")

def limited(low, high):
    def check(text):
        if not text.isdigit() or not low <= int(text) <= high:
            raise argparse.ArgumentTypeError(f"must be a number from {low} to {high}")
        return int(text)
    return check

def hex_id(value):
    if not re.fullmatch(r"[0-9A-Fa-f]{8}", value):
        raise argparse.ArgumentTypeError("sensor ID must be 8 hex digits")
    return value.upper()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port", help="adapter Bluetooth address")
    ap.add_argument("--front", type=hex_id)
    ap.add_argument("--rear", type=hex_id)
    ap.add_argument("--scan", action="store_true", help="read-only test of other functions")
    ap.add_argument("--km", type=limited(1, 25000), help="service distance remaining")
    ap.add_argument("--count", type=limited(0, 255), help="service count")
    ap.add_argument("--interval", type=limited(1000, 25000), help="service interval in km (experimental)")
    ap.add_argument("--reset", action="store_true", help="service reset command (experimental)")
    a = ap.parse_args()
    service = a.reset or any(v is not None for v in (a.km, a.count, a.interval))
    if service and (a.scan or a.front or a.rear):
        ap.error("run service changes on their own")
    if a.scan and (a.front or a.rear):
        ap.error("run --scan on its own")
    if bool(a.front) != bool(a.rear):
        ap.error("give both --front and --rear")

    with connect(a.port) as port:
        send(port, "ATZ")
        for cmd in SETUP:
            if "?" in send(port, cmd):
                sys.exit(f"Adapter rejected {cmd}")
        old = read_ids(port)
        send(port, "220600")
        send(port, "22F205")
        if old:
            print(f"\nCurrent IDs: front {old[0]}, rear {old[1]}")
        if a.scan:
            scan(port)
        if a.km is not None:
            write_value(port, "Distance remaining, km", "F206", a.km, 2)
        if a.count is not None:
            write_value(port, "Service count", "F205", a.count, 1)
        if a.interval is not None:
            write_value(port, "Service interval, km", "F204", a.interval, 2)
        if a.reset:
            write_value(port, "Service reset", "F200", 1, 1, need_unlock=True)
        print(f"Log saved to {LOG}")
        if not a.front:
            return
        if not old:
            sys.exit("Could not read the current IDs, so nothing was written.")
        if input(f"Write front {a.front}, rear {a.rear}? Type YES: ") != "YES":
            return
        if "5003" not in payload(send(port, "1003")):
            sys.exit("Extended session refused, nothing written.")
        reply = payload(send(port, f"STPX H:714, D:2E0802{a.front}{a.rear}, R:1"))
        if "6E0802" not in reply:
            print("Write NOT confirmed. 7F2E33 = security needed, 7F2E31 = data rejected.")
        now = read_ids(port)
        print("Verified." if now == (a.front, a.rear) else f"IDs do not match, read back: {now}")

if __name__ == "__main__":
    main()
