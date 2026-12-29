from dp100 import DP100
import numpy as np
import time
import csv

voltages = np.linspace(2.7, 3.6, 10)

with DP100() as psu:
    try:
        psu.output(False)
        psu.apply(v=2.7, i=0.1)
        psu.output(True)
        with open("VoltageSweep.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = None
            for voltage in voltages:
                psu.apply(v=float(voltage))
                time.sleep(1)
                row = {"Vset_V": voltage, **psu.info()}
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
                print(row)
    finally:
        psu.output(False)
