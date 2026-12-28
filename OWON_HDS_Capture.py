
import json
import re
import time
import struct
from pathlib import Path

import numpy as np
import usb.core
import usb.util
import libusb_package


# ==========================================
# User settings
# ==========================================

VID = 0x5345
PID = 0x1234

EP_OUT = 0x01
EP_IN = 0x81

CHANNEL = 1
N_CAPTURE = 100
INTERVAL = 1.0

TIMEOUT = 3000

SAVE_DIR = Path("./waveforms")

# Number of horizontal divisions
H_DIV = 12

# Override effective sample rate if necessary
FS_OVERRIDE = None


# ==========================================
# Unit conversion
# ==========================================

def parse_unit(value):

    value = str(value).strip()

    match = re.fullmatch(
        r"([+-]?\d*\.?\d+(?:[eE][+-]?\d+)?)"
        r"\s*([a-zA-Zµμ]*)",
        value
    )

    if match is None:
        raise ValueError(value)

    number = float(match.group(1))
    unit = match.group(2).lower()

    units = {
        "": 1,
        "v": 1,
        "mv": 1e-3,
        "uv": 1e-6,
        "µv": 1e-6,
        "μv": 1e-6,
        "kv": 1e3,
        "s": 1,
        "ms": 1e-3,
        "us": 1e-6,
        "µs": 1e-6,
        "μs": 1e-6,
        "ns": 1e-9,
        "x": 1
    }

    return number * units[unit]


# ==========================================
# OWON HDS USB class
# ==========================================

class OWON_HDS:

    def __init__(self):

        self.dev = usb.core.find(
            idVendor=VID,
            idProduct=PID,
            backend=libusb_package.get_libusb1_backend()
        )

        if self.dev is None:
            raise RuntimeError(
                "OWON HDS not found"
            )

        self.dev.set_configuration()

        usb.util.claim_interface(
            self.dev, 0
        )

    def write(self, command):

        data = (
            command.rstrip() + "\n"
        ).encode("ascii")

        self.dev.write(
            EP_OUT,
            data,
            timeout=TIMEOUT
        )

    def read(self):

        data = self.dev.read(
            EP_IN,
            16384,
            timeout=TIMEOUT
        )

        return bytes(data)

    def query(self, command):

        self.write(command)

        return self.read().decode(
            "ascii"
        ).strip("\r\n\x00 ")

    def query_binary(self, command):

        self.write(command)

        data = self.read()

        while len(data) < 4:
            data += self.read()

        # 4-byte little-endian length header
        length = struct.unpack(
            "<I", data[:4]
        )[0]

        if not 0 < length <= 1000000:
            raise ValueError(
                f"Invalid data length: {length}"
            )

        payload = data[4:]

        while len(payload) < length:
            payload += self.read()

        return payload[:length]

    def identify(self):

        return self.query("*IDN?")

    def get_header(self):

        payload = self.query_binary(
            ":DATA:WAVE:SCREEN:HEAD?"
        )

        header = json.loads(
            payload.decode("utf-8")
            .strip("\x00\r\n ")
        )

        return header

    def get_raw_waveform(self, channel=1):

        payload = self.query_binary(
            f":DATA:WAVE:SCREEN:CH{channel}?"
        )

        # Signed 8-bit data
        return np.frombuffer(
            payload, dtype=np.int8
        ).copy()

    def get_trigger_status(self):

        return self.query(
            ":TRIG:STATUS?"
        )

    def close(self):

        usb.util.dispose_resources(
            self.dev
        )


# ==========================================
# Waveform conversion
# ==========================================

def convert_waveform(header, raw, channel):

    header = {
        k.upper(): v
        for k, v in header.items()
    }

    channel_list = [
        {k.upper(): v for k, v in ch.items()}
        for ch in header["CHANNEL"]
    ]

    ch = next(
        ch for ch in channel_list
        if ch["NAME"].upper() == f"CH{channel}"
    )

    timebase = {
        k.upper(): v
        for k, v in header["TIMEBASE"].items()
    }

    sample = {
        k.upper(): v
        for k, v in header["SAMPLE"].items()
    }

    if ch["DISPLAY"].upper() != "ON":
        raise RuntimeError(
            f"CH{channel} is disabled"
        )

    # Voltage conversion
    scale = parse_unit(ch["SCALE"])
    probe = parse_unit(ch["PROBE"])
    offset = float(ch["OFFSET"])

    voltage = (
        raw.astype(float) - offset
    ) * scale * probe / 25.0

    # Time conversion
    sec_per_div = parse_unit(
        timebase["SCALE"]
    )

    n = len(raw)

    if n < 2:
        raise ValueError("Too few samples")

    screen_points = int(
        sample["FULLSCREEN"]
    )

    if int(sample["DATALEN"]) != n:
        raise ValueError(
            "Waveform length mismatch"
        )

    if FS_OVERRIDE is None:

        dt = (
            sec_per_div * H_DIV
            / screen_points
        )

        fs = 1.0 / dt

    else:

        fs = float(FS_OVERRIDE)
        dt = 1.0 / fs

    t = np.arange(n) * dt

    return t, voltage, fs


# ==========================================
# Main
# ==========================================

def main():

    SAVE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    if list(SAVE_DIR.glob("*.csv")):
        raise RuntimeError(
            "CSV files already exist. "
            "Select an empty SAVE_DIR."
        )

    osc = OWON_HDS()

    previous_raw = None
    reference_settings = None

    try:

        print("Device:", osc.identify())
        print("Capture start")

        for i in range(N_CAPTURE):

            status = osc.get_trigger_status()

            if status.upper().startswith("STOP"):
                raise RuntimeError(
                    "Oscilloscope is stopped"
                )

            header = osc.get_header()

            raw = osc.get_raw_waveform(
                CHANNEL
            )

            t, voltage, fs = convert_waveform(
                header,
                raw,
                CHANNEL
            )

            if i == 0:

                print(
                    json.dumps(
                        header, indent=4
                    )
                )

            # Check that measurement settings
            # have not changed during capture
            h = {
                k.upper(): v
                for k, v in header.items()
            }

            ch = next(
                {k.upper(): v for k, v in c.items()}
                for c in h["CHANNEL"]
                if next(
                    v for k, v in c.items()
                    if k.upper() == "NAME"
                ).upper() == f"CH{CHANNEL}"
            )

            settings = (
                len(raw),
                fs,
                ch["SCALE"],
                ch["PROBE"],
                ch["COUPLING"],
                ch["OFFSET"]
            )

            if reference_settings is None:
                reference_settings = settings

            elif settings != reference_settings:
                raise RuntimeError(
                    "Measurement settings changed"
                )

            # Check duplicate waveform
            if previous_raw is not None:

                if np.array_equal(
                    previous_raw, raw
                ):
                    print(
                        "WARNING: Same waveform "
                        "as previous capture"
                    )

            previous_raw = raw.copy()

            # Check potential clipping
            if np.any(
                (raw == -128) | (raw == 127)
            ):
                print(
                    "WARNING: Possible clipping"
                )

            filename = SAVE_DIR / (
                f"wave_{i+1:04d}.csv"
            )

            data = np.column_stack([
                t,
                voltage,
                raw
            ])

            np.savetxt(
                filename,
                data,
                delimiter=",",
                header="Time,Voltage,Raw",
                comments="",
                fmt=[
                    "%.12e",
                    "%.12e",
                    "%d"
                ]
            )

            # Save original waveform metadata
            metadata = {
                "effective_fs_Hz": fs,
                "sample_count": len(raw),
                "trigger_status": status,
                "header": header
            }

            filename.with_suffix(
                ".json"
            ).write_text(
                json.dumps(
                    metadata, indent=4
                ),
                encoding="utf-8"
            )

            print(
                f"[{i+1}/{N_CAPTURE}] "
                f"N={len(raw)}, "
                f"Fs={fs:.3f} Hz, "
                f"dF={fs/len(raw):.3f} Hz"
            )

            if i + 1 < N_CAPTURE:

                # Wait longer than one screen duration
                wait = max(
                    INTERVAL,
                    2.0 * len(raw) / fs
                )

                time.sleep(wait)

    finally:

        osc.close()

    print("Capture completed.")


if __name__ == "__main__":
    main()
