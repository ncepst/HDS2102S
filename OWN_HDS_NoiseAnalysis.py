
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.signal import welch, get_window


# ==========================================
# User settings
# ==========================================

DATA_DIR = Path("./waveforms")
OUTPUT_DIR = Path("./result")

WINDOW = "hamming"

# "welch" : Welch method
# "full"  : Full-length FFT averaging
METHOD = "full"

NPERSEG = 2048
OVERLAP = 0.5

# CSV settings
SKIP_ROWS = 1
TIME_COL = 0
VOLT_COL = 1

TIME_SCALE = 1.0   # s -> s
VOLT_SCALE = 1.0   # V -> V

# Preamplifier voltage gain
GAIN_DB = 0

# Noise integration bandwidth
F_MIN = 100
F_MAX = 10000


# ==========================================
# Load waveform
# ==========================================

def load_waveform(path):

    df = pd.read_csv(
        path,
        skiprows=SKIP_ROWS,
        header=None
    )

    t = df.iloc[:, TIME_COL].to_numpy(
        dtype=float
    ) * TIME_SCALE

    v = df.iloc[:, VOLT_COL].to_numpy(
        dtype=float
    ) * VOLT_SCALE

    if len(t) < 2:
        raise ValueError(f"{path}: too few samples")

    if not np.all(np.isfinite(t)):
        raise ValueError(f"{path}: invalid time")

    if not np.all(np.isfinite(v)):
        raise ValueError(f"{path}: invalid voltage")

    dt_array = np.diff(t)
    dt = np.median(dt_array)

    if dt <= 0 or not np.allclose(
        dt_array, dt,
        rtol=0.01, atol=0
    ):
        raise ValueError(
            f"{path}: non-uniform sampling"
        )

    fs = 1.0 / dt

    return t, v, fs


# ==========================================
# PSD calculation
# ==========================================

def calc_psd(v, fs):

    if METHOD == "full":

        nperseg = len(v)
        noverlap = 0

    elif METHOD == "welch":

        nperseg = min(NPERSEG, len(v))
        noverlap = int(nperseg * OVERLAP)

    else:
        raise ValueError("Unknown METHOD")

    f, psd = welch(
        v,
        fs=fs,
        window=WINDOW,
        nperseg=nperseg,
        noverlap=noverlap,
        detrend="constant",
        scaling="density",
        return_onesided=True,
        average="mean"
    )

    window = get_window(WINDOW, nperseg)

    enbw = (
        fs * np.sum(window**2)
        / np.sum(window)**2
    )

    return f, psd, enbw


# ==========================================
# Main
# ==========================================

def main():

    OUTPUT_DIR.mkdir(
        parents=True, exist_ok=True
    )

    files = sorted(
        DATA_DIR.glob("*.csv")
    )

    if not files:
        raise FileNotFoundError(
            "No waveform CSV files"
        )

    psd_list = []
    f_ref = None
    fs_ref = None

    for i, path in enumerate(files):

        t, v, fs = load_waveform(path)

        f, psd, enbw = calc_psd(v, fs)

        if f_ref is None:

            f_ref = f
            fs_ref = fs

        elif (
            f.shape != f_ref.shape
            or not np.isclose(
                fs, fs_ref, rtol=1e-6
            )
            or not np.allclose(
                f, f_ref, rtol=1e-6
            )
        ):
            raise ValueError(
                f"{path}: sampling mismatch"
            )

        psd_list.append(psd)

        print(
            f"[{i+1}/{len(files)}] "
            f"{path.name}, "
            f"N={len(v)}, "
            f"Fs={fs:.3f} Hz"
        )

    # Average PSD, not ASD
    psd_mean = np.mean(
        psd_list, axis=0
    )

    # Preamplifier gain correction
    gain = 10**(GAIN_DB / 20)

    psd_mean /= gain**2

    # Amplitude spectral density
    asd = np.sqrt(psd_mean)

    asd_nv = asd * 1e9

    asd_db = 20 * np.log10(
        np.maximum(
            asd,
            np.finfo(float).tiny
        )
    )

    df = f_ref[1] - f_ref[0]

    print("\n--- Measurement result ---")
    print(f"Measurements : {len(files)}")
    print(f"Sample rate  : {fs_ref:.3f} Hz")
    print(f"FFT bin width: {df:.3f} Hz")
    print(f"ENBW         : {enbw:.3f} Hz")

    # Integrated RMS noise
    if 0 < F_MIN < F_MAX <= f_ref[-1]:

        mask = (
            (f_ref >= F_MIN)
            & (f_ref <= F_MAX)
        )

        if np.any(mask):

            noise_rms = np.sqrt(
                np.sum(psd_mean[mask]) * df
            )

            print(
                f"RMS noise ({F_MIN}-{F_MAX} Hz): "
                f"{noise_rms * 1e6:.3f} uV"
            )

    else:
        print("Integration band out of range")

    # Save CSV
    result = pd.DataFrame({
        "Frequency_Hz": f_ref,
        "PSD_V2_per_Hz": psd_mean,
        "ASD_V_per_sqrtHz": asd,
        "ASD_nV_per_sqrtHz": asd_nv,
        "ASD_dBV_per_sqrtHz": asd_db
    })

    result.to_csv(
        OUTPUT_DIR / "noise_density.csv",
        index=False
    )

    # Plot
    valid = f_ref > 0

    fig, ax = plt.subplots(
        2, 1,
        figsize=(10, 8),
        sharex=True
    )

    ax[0].loglog(
        f_ref[valid],
        asd_nv[valid]
    )

    ax[0].set_ylabel(
        "Noise density [nV/√Hz]"
    )

    ax[1].semilogx(
        f_ref[valid],
        asd_db[valid]
    )

    ax[1].set_ylabel(
        "Noise density [dBV/√Hz]"
    )

    ax[1].set_xlabel("Frequency [Hz]")

    for a in ax:
        a.grid(
            True,
            which="both",
            alpha=0.4
        )

    fig.suptitle(
        f"{WINDOW} / {METHOD} / "
        f"{len(files)} averages"
    )

    fig.tight_layout()

    fig.savefig(
        OUTPUT_DIR / "noise_density.png",
        dpi=300
    )

    plt.show()


if __name__ == "__main__":
    main()
