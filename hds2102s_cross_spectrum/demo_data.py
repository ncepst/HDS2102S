"""Generate known common + independent Gaussian white noise; for analysis testing."""
import argparse
from pathlib import Path
import numpy as np

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--out',type=Path,default=Path('demo')); p.add_argument('--count',type=int,default=500); p.add_argument('--n',type=int,default=1024); p.add_argument('--fs',type=float,default=100000)
a=p.parse_args(); a.out.mkdir(parents=True,exist_ok=False)
rng=np.random.default_rng(1234); t=np.arange(a.n)/a.fs
common=1e-6; independent=5e-6
for i in range(a.count):
    s=rng.normal(0,common*np.sqrt(a.fs/2),a.n)
    x=s+rng.normal(0,independent*np.sqrt(a.fs/2),a.n)
    y=s+rng.normal(0,independent*np.sqrt(a.fs/2),a.n)
    np.savetxt(a.out/f'record_{i+1:05d}.csv',np.column_stack([t,x,y]),delimiter=',',header='time_s,ch1_V,ch2_V',comments='',fmt='%.12g')
print('Truth: common 1 uV/sqrtHz; individual 5 uV/sqrtHz; auto sqrt(26) uV/sqrtHz')
