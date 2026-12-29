from dp100 import DP100
import time
import csv

VOLTAGE = 3.3       # V
CURRENT = 0.1       # A
INTERVAL = 0.5      # s
DURATION = 30       # s
CSV_PATH = "DP100_log.csv"


def measure(psu, duration, interval, csv_path):
    start = time.monotonic()
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = None
        while True:
            elapsed = time.monotonic() - start
            if elapsed >= duration:
                break
            data = psu.info()
            row = {"Time_s": elapsed, **data}
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writeheader()
            writer.writerow(row)
            f.flush()
            print(row)
            time.sleep(interval)


def main():
    with DP100() as psu:
        try:
            psu.output(False)
            psu.apply(v=VOLTAGE, i=CURRENT)
            psu.output(True)
            time.sleep(1)
            measure(psu, DURATION, INTERVAL, CSV_PATH)
        finally:
            psu.output(False)


if __name__ == "__main__":
    main()
