from dp100 import DP100
import time

with DP100() as psu:
    try:
        psu.output(False)
        psu.apply(v=3.3, i=0.1)
        psu.output(True)
        time.sleep(1)
        print(psu.info())
    finally:
        psu.output(False)
