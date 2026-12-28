
import time
import hashlib
from pathlib import Path

# ==========================================
# User settings
# ==========================================

# HDS USB drive
USB_DIR = Path("E:/")

SAVE_DIR = Path("./raw_waveforms")

N_CAPTURE = 100
POLL_INTERVAL = 0.5


# ==========================================
# Main
# ==========================================

def main():

    SAVE_DIR.mkdir(
        parents=True, exist_ok=True
    )

    hashes = {}
    count = 0

    while count < N_CAPTURE:

        if not USB_DIR.exists():
            time.sleep(POLL_INTERVAL)
            continue

        try:
            files = sorted(
                USB_DIR.rglob("*.csv")
            )
        except OSError:
            time.sleep(POLL_INTERVAL)
            continue

        for path in files:

            try:
                data = path.read_bytes()

                # Check whether writing has finished
                time.sleep(0.3)

                if data != path.read_bytes():
                    continue

            except OSError:
                continue

            if not data:
                continue

            digest = hashlib.sha256(
                data
            ).hexdigest()

            key = str(
                path.relative_to(USB_DIR)
            )

            if hashes.get(key) == digest:
                continue

            count += 1

            filename = SAVE_DIR / (
                f"wave_{time.time_ns()}.csv"
            )

            filename.write_bytes(data)

            hashes[key] = digest

            print(
                f"[{count}/{N_CAPTURE}] "
                f"{path.name} -> {filename.name}"
            )

            if count >= N_CAPTURE:
                break

        time.sleep(POLL_INTERVAL)

    print("Capture completed.")


if __name__ == "__main__":
    main()
