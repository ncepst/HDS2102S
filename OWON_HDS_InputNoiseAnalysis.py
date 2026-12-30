"""
OWON HDS: CSV waveform noise analysis
- Full-length FFT or Welch PSD
- Linear power averaging over repeated acquisitions
- Preamplifier gain correction
- Input-referred voltage/current noise and integrated RMS noise

Dependencies:
    python -m pip install numpy scipy pandas matplotlib

Input CSV: Time [s], Voltage [V], Raw (optional)
See USER SETTINGS below. The USB capture script is separate.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.signal import welch, get_window


# ==========================================
# User settings
# ==========================================

DATA_DIR = Path("./waveforms")
OUTPUT_DIR = Path("./result_input_noise")

WINDOW = "hamming"

# "full": full-length FFT, averaged across records
# "welch": split each record into overlapping segments
METHOD = "full"
NPERSEG = 2048
OVERLAP = 0.5
DETREND = "constant"

# CSV settings (zero-based column indexes)
SKIP_ROWS = 1
TIME_COL = 0
VOLT_COL = 1
TIME_SCALE = 1.0  # convert time to s
VOLT_SCALE = 1.0  # convert voltage to V

# External preamplifier voltage gain [dB].
# 0 dB = 1x, 20 dB = 10x, 40 dB = 100x.
GAIN_DB = 0.0

# Current-input DUT (e.g. PD front-end + current mirror + TIA).
# Set CURRENT_GAIN or RF to None to disable current-noise conversion.
CURRENT_GAIN = 250.0
RF = 100e3                 # TIA feedback resistance [ohm]
POST_GAIN = 1.0            # DUT voltage gain after the TIA [V/V]
# Constant total transimpedance of DUT [V/A].
# Set ZT_OVERRIDE to a measured transimpedance if available.
ZT_OVERRIDE = None         # e.g. 7.25e6

# Voltage-input DUT: optional voltage gain [V/V], excluding preamp.
# None disables extra input-referred voltage conversion.
DUT_VOLTAGE_GAIN = None    # e.g. 100.0

# Noise integration bandwidth [Hz]
F_MIN = 100.0
F_MAX = 10000.0

SHOW_PLOT = True


# ==========================================
# Gain settings
# ==========================================

def positive(value, name):
    value = float(value)
    if not np.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def get_transimpedance():
    if ZT_OVERRIDE is not None:
        return positive(abs(ZT_OVERRIDE), "ZT_OVERRIDE")

    if CURRENT_GAIN is None or RF is None:
        return None

    return (
        positive(abs(CURRENT_GAIN), "CURRENT_GAIN")
        * positive(abs(RF), "RF")
        * positive(abs(POST_GAIN), "POST_GAIN")
    )


# ==========================================
# Load waveform
# ==========================================

def load_waveform(path):
    df = pd.read_csv(path, skiprows=SKIP_ROWS, header=None)

    t = df.iloc[:, TIME_COL].to_numpy(dtype=float) * TIME_SCALE
    v = df.iloc[:, VOLT_COL].to_numpy(dtype=float) * VOLT_SCALE

    if len(t) < 2:
        raise ValueError(f"{path}: too few samples")

    if not np.all(np.isfinite(t)) or not np.all(np.isfinite(v)):
        raise ValueError(f"{path}: non-finite time or voltage")

    dt_array = np.diff(t)
    dt = np.median(dt_array)

    if dt <= 0 or not np.allclose(dt_array, dt, rtol=0.01, atol=0):
        raise ValueError(f"{path}: non-uniform sampling")

    return t, v, 1.0 / dt


# ==========================================
# PSD and ENBW
# ==========================================

def calc_psd(v, fs):
    if METHOD == "full":
        nperseg = len(v)
        noverlap = 0

    elif METHOD == "welch":
        if not 0 <= OVERLAP < 1:
            raise ValueError("OVERLAP must be in [0, 1)")
        nperseg = min(int(NPERSEG), len(v))
        if nperseg < 2:
            raise ValueError("NPERSEG must be >= 2")
        noverlap = int(nperseg * OVERLAP)

    else:
        raise ValueError("METHOD must be 'full' or 'welch'")

    f, psd = welch(
        v,
        fs=fs,
        window=WINDOW,
        nperseg=nperseg,
        noverlap=noverlap,
        detrend=DETREND,
        scaling="density",
        return_onesided=True,
        average="mean",
    )

    window = get_window(WINDOW, nperseg)
    enbw = fs * np.sum(window**2) / np.sum(window)**2

    return f, psd, enbw


def rms_noise(f, psd, f_min, f_max):
    """Integrate selected FFT bins; returns NaN if band is unavailable."""
    if not 0 <= f_min < f_max <= f[-1]:
        return np.nan

    mask = (f >= f_min) & (f <= f_max)
    if not np.any(mask):
        return np.nan

    df = f[1] - f[0]
    return np.sqrt(np.sum(psd[mask]) * df)


def asd_db(asd):
    """dB relative to 1 V/sqrt(Hz), when ASD is in V/sqrt(Hz)."""
    return 20 * np.log10(np.maximum(asd, np.finfo(float).tiny))


# ==========================================
# Main
# ==========================================

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    files = sorted(DATA_DIR.glob("*.csv"))

    if not files:
        raise FileNotFoundError(f"No waveform CSV files in {DATA_DIR}")

    gain = positive(10.0**(GAIN_DB / 20.0), "Preamplifier gain")
    zt = get_transimpedance()
    av = (
        None if DUT_VOLTAGE_GAIN is None
        else positive(abs(DUT_VOLTAGE_GAIN), "DUT_VOLTAGE_GAIN")
    )

    # Accumulate PSD (not ASD or dB).
    psd_sum = None
    f_ref = None
    fs_ref = None
    n_ref = None

    for i, path in enumerate(files):
        t, v, fs = load_waveform(path)
        f, psd, enbw = calc_psd(v, fs)

        if f_ref is None:
            f_ref = f
            fs_ref = fs
            n_ref = len(v)
            psd_sum = np.zeros_like(psd)

        elif (
            len(v) != n_ref
            or f.shape != f_ref.shape
            or not np.isclose(fs, fs_ref, rtol=1e-6, atol=0)
            or not np.allclose(f, f_ref, rtol=1e-6, atol=0)
        ):
            raise ValueError(f"{path}: sampling mismatch")

        psd_sum += psd

        print(
            f"[{i+1}/{len(files)}] {path.name}, "
            f"N={len(v)}, Fs={fs:.3f} Hz"
        )

    # 1. Actual voltage noise at the oscilloscope input.
    psd_meas = psd_sum / len(files)
    asd_meas = np.sqrt(psd_meas)

    # 2. Voltage noise referred to DUT output before external preamp.
    # This includes measurement-system noise unless separately removed.
    psd_mean = psd_meas / gain**2
    asd = np.sqrt(psd_mean)
    asd_nv = asd * 1e9
    asd_dBV = asd_db(asd)

    # 3. Input-referred current noise, when a constant Zt is supplied.
    # Zt excludes the external preamp gain (already corrected above).
    input_current_psd = psd_mean / zt**2 if zt is not None else None
    input_current_asd = (
        np.sqrt(input_current_psd)
        if input_current_psd is not None else None
    )

    # 4. Input-referred voltage noise for a voltage-input DUT (optional).
    input_voltage_psd = psd_mean / av**2 if av is not None else None
    input_voltage_asd = (
        np.sqrt(input_voltage_psd)
        if input_voltage_psd is not None else None
    )

    df = f_ref[1] - f_ref[0]

    print("\n--- Measurement result ---")
    print(f"Measurements : {len(files)}")
    print(f"Sample points: {n_ref}")
    print(f"Sample rate  : {fs_ref:.3f} Hz")
    print(f"FFT bin width: {df:.3f} Hz")
    print(f"ENBW         : {enbw:.3f} Hz")
    print(f"Preamp gain  : {gain:.6g} V/V ({GAIN_DB:.3f} dB)")
    if zt is not None:
        print(f"Transimpedance: {zt:.6g} V/A")
    if av is not None:
        print(f"DUT voltage gain: {av:.6g} V/V")

    # Band-integrated RMS noise
    meas_rms = rms_noise(f_ref, psd_meas, F_MIN, F_MAX)
    noise_rms = rms_noise(f_ref, psd_mean, F_MIN, F_MAX)
    input_current_rms = (
        rms_noise(f_ref, input_current_psd, F_MIN, F_MAX)
        if input_current_psd is not None else np.nan
    )
    input_voltage_rms = (
        rms_noise(f_ref, input_voltage_psd, F_MIN, F_MAX)
        if input_voltage_psd is not None else np.nan
    )

    print(f"Integration band: {F_MIN:g} - {F_MAX:g} Hz")

    if np.isfinite(noise_rms):
        print(f"Measured RMS noise     : {meas_rms * 1e6:.6g} uV RMS")
        print(f"DUT output RMS noise   : {noise_rms * 1e6:.6g} uV RMS")

        if input_current_psd is not None:
            print(
                f"Input current RMS noise: "
                f"{input_current_rms * 1e12:.6g} pA RMS"
            )

        if input_voltage_psd is not None:
            print(
                f"Input voltage RMS noise: "
                f"{input_voltage_rms * 1e9:.6g} nV RMS"
            )
    else:
        print("WARNING: integration band out of range or no FFT bins.")

    # ==========================================
    # Save spectrum CSV
    # ==========================================

    result = pd.DataFrame({
        "Frequency_Hz": f_ref,
        "Measured_PSD_V2_per_Hz": psd_meas,
        "Measured_ASD_V_per_sqrtHz": asd_meas,

        # Original output names: corrected for external preamp.
        "PSD_V2_per_Hz": psd_mean,
        "ASD_V_per_sqrtHz": asd,
        "ASD_nV_per_sqrtHz": asd_nv,
        "ASD_dBV_per_sqrtHz": asd_dBV,
    })

    if input_current_asd is not None:
        result["InputNoise_PSD_A2_per_Hz"] = input_current_psd
        result["InputNoise_A_per_sqrtHz"] = input_current_asd
        result["InputNoise_pA_per_sqrtHz"] = input_current_asd * 1e12
        result["InputNoise_fA_per_sqrtHz"] = input_current_asd * 1e15

    if input_voltage_asd is not None:
        result["InputVoltageNoise_PSD_V2_per_Hz"] = input_voltage_psd
        result["InputVoltageNoise_V_per_sqrtHz"] = input_voltage_asd
        result["InputVoltageNoise_nV_per_sqrtHz"] = input_voltage_asd * 1e9

    result.to_csv(OUTPUT_DIR / "noise_density.csv", index=False)

    # Separate summary table for integrated noise and settings.
    summary = {
        "Measurements": len(files),
        "Sample_count": n_ref,
        "Sample_rate_Hz": fs_ref,
        "FFT_bin_Hz": df,
        "ENBW_Hz": enbw,
        "Window": WINDOW,
        "Method": METHOD,
        "Preamp_gain_dB": GAIN_DB,
        "DUT_transimpedance_V_per_A": zt,
        "DUT_voltage_gain": av,
        "F_min_Hz": F_MIN,
        "F_max_Hz": F_MAX,
        "Measured_noise_RMS_V": meas_rms,
        "DUT_output_noise_RMS_V": noise_rms,
        "Input_current_noise_RMS_A": input_current_rms,
        "Input_voltage_noise_RMS_V": input_voltage_rms,
    }

    pd.DataFrame([summary]).to_csv(
        OUTPUT_DIR / "noise_summary.csv", index=False
    )

    # ==========================================
    # Plot
    # ==========================================

    valid = f_ref > 0
    f_plot = f_ref[valid]
    n_plots = 2 + int(input_current_asd is not None) + int(
        input_voltage_asd is not None
    )

    fig, axes = plt.subplots(
        n_plots, 1,
        figsize=(10, 3 * n_plots),
        sharex=True,
        squeeze=False
    )

    ax = axes[:, 0]

    ax[0].loglog(f_plot, asd_nv[valid])
    ax[0].set_ylabel("Output noise [nV/√Hz]")

    ax[1].semilogx(f_plot, asd_dBV[valid])
    ax[1].set_ylabel("Output noise [dBV/√Hz]")

    next_ax = 2

    if input_current_asd is not None:
        ax[next_ax].loglog(f_plot, input_current_asd[valid] * 1e12)
        ax[next_ax].set_ylabel("Input current noise [pA/√Hz]")
        next_ax += 1

    if input_voltage_asd is not None:
        ax[next_ax].loglog(f_plot, input_voltage_asd[valid] * 1e9)
        ax[next_ax].set_ylabel("Input voltage noise [nV/√Hz]")

    ax[-1].set_xlabel("Frequency [Hz]")

    for a in ax:
        a.grid(True, which="both", alpha=0.4)

        if 0 < F_MIN < F_MAX <= f_ref[-1]:
            a.axvspan(F_MIN, F_MAX, color="gray", alpha=0.08)

    fig.suptitle(f"{WINDOW} / {METHOD} / {len(files)} averages")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "noise_density.png", dpi=300)

    if SHOW_PLOT:
        plt.show()

    plt.close(fig)

    print(f"Results saved: {OUTPUT_DIR.resolve()}")


if __name__ == "__main__":
    main()
