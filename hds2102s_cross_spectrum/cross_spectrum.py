"""Paired CSV analysis. Never concatenate discontinuous oscilloscope records."""
import argparse
from pathlib import Path
import json
import numpy as np
from scipy.signal import csd, welch, get_window
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def load_record(path,a):
    d=np.loadtxt(path,delimiter=a.delimiter,skiprows=a.skiprows,ndmin=2,encoding='utf-8-sig')
    t,x,y=(d[:,k] for k in a.columns)
    if len(t)<32 or not np.isfinite(np.column_stack([t,x,y])).all(): raise ValueError(f'Bad data: {path}')
    t=t*a.time_scale; x=x*a.voltage_scale/a.gain1; y=y*a.voltage_scale/a.gain2
    dt=np.diff(t); dt0=np.median(dt)
    if dt0<=0 or not np.allclose(dt,dt0,rtol=.002,atol=abs(dt0)*1e-6): raise ValueError(f'Nonuniform time: {path}')
    return 1/dt0,x,y


def sqrt_positive(x):
    return np.sqrt(np.where(x>0,x,np.nan))


def analyze(paths,a):
    count=0; acc=None; m2=None; fs0=None; n0=None; checkpoints=[]; f=None
    for path in paths:
        fs,x,y=load_record(path,a)
        if fs0 is None: fs0,n0=fs,len(x)
        elif not np.isclose(fs,fs0,rtol=1e-5,atol=0) or len(x)!=n0: raise ValueError(f'Mixed sample rates or lengths: {path}')
        n=a.nperseg or len(x)
        if not 16<=n<=len(x): raise ValueError('nperseg must be between 16 and record length')
        overlap=int(a.overlap*n)
        kw=dict(fs=fs0,window=a.window,nperseg=n,noverlap=overlap,detrend='constant',scaling='density',return_onesided=True,average='mean')
        f,p12=csd(x,y,**kw)
        _,p11=welch(x,**kw); _,p22=welch(y,**kw)
        # y(t)=s(t-delay2) -> conjugate(X)*Y has negative phase.
        p12*=np.exp(2j*np.pi*f*a.delay2)
        z=np.array([p11,p22,p12],dtype=complex)
        count+=1
        if acc is None: acc=np.zeros_like(z); m2=np.zeros(len(f))
        delta=z-acc; acc+=delta/count
        m2+=delta[2].real*(z[2].real-acc[2].real)
        if count in (1,10,100,1000,10000) or count==len(paths): checkpoints.append((count,acc[2].copy()))
    p11,p22,p12=acc[0].real,acc[1].real,acc[2]
    se=np.sqrt(np.maximum(m2,0)/(count*(count-1))) if count>1 else np.full(len(f),np.nan)
    coherence=np.divide(abs(p12)**2,p11*p22,out=np.full_like(p11,np.nan),where=p11*p22>0)
    coherence=np.clip(coherence,0,1)
    w=get_window(a.window,n,fftbins=True)
    enbw=fs0*np.sum(w*w)/np.sum(w)**2
    meta={'records':count,'points_per_record':n0,'fs_hz':fs0,'nperseg':n,'noverlap':overlap,'segments_per_record':1+(n0-n)//(n-overlap),'bin_hz':fs0/n,'enbw_hz':enbw,'window':a.window,'delay2_s':a.delay2,'gain1':a.gain1,'gain2':a.gain2,'note':'Standard error from independent record means; approximate only. Negative real CSD is retained; ASD=NaN there. No gaps concatenated.'}
    a.out.mkdir(parents=True,exist_ok=False)
    asd=sqrt_positive(p12.real)
    # Both gains refer to the same DUT node; optional TIA input-referred current.
    current=asd/abs(a.transimpedance) if a.transimpedance else np.full_like(asd,np.nan)
    values=np.column_stack([f,p11,p22,p12.real,p12.imag,abs(p12),np.angle(p12,deg=True),coherence,np.sqrt(p11),np.sqrt(p22),asd,se,p12.real-1.96*se,p12.real+1.96*se,current])
    np.savetxt(a.out/'spectrum.csv',values,delimiter=',',comments='',header='frequency_Hz,PSD1_V2_Hz,PSD2_V2_Hz,CPSD_real_V2_Hz,CPSD_imag_V2_Hz,CPSD_abs_V2_Hz,CPSD_phase_deg,coherence,ASD1_V_sqrtHz,ASD2_V_sqrtHz,ASD_cross_V_sqrtHz,CPSD_real_SE_V2_Hz,CPSD_real_approx95low,CPSD_real_approx95high,input_ASD_A_sqrtHz',fmt='%.12g')
    (a.out/'analysis.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
    mask=(f>0)&(f<= (a.fmax or fs0/2))
    if not np.any(mask): raise ValueError('No positive frequency bins in plot range')
    fig,ax=plt.subplots(figsize=(9,5))
    for v,label in [(np.sqrt(p11),'CH1'),(np.sqrt(p22),'CH2'),(asd,'Cross ASD (positive real)')]: ax.loglog(f[mask],v[mask],label=label)
    ax.set(xlabel='Frequency [Hz]',ylabel='ASD [V/sqrt(Hz)]'); ax.grid(True,which='both',alpha=.3); ax.legend(); fig.tight_layout(); fig.savefig(a.out/'noise_asd.png',dpi=160); plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,5)); ax.semilogx(f[mask],coherence[mask]); ax.set(xlabel='Frequency [Hz]',ylabel='Magnitude-squared coherence',ylim=(0,1.05)); ax.grid(True,which='both',alpha=.3); fig.tight_layout(); fig.savefig(a.out/'coherence.png',dpi=160); plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,5))
    for k,p in checkpoints: ax.loglog(f[mask],abs(p[mask]),label=f'{k} records')
    ax.set(xlabel='Frequency [Hz]',ylabel='|mean CSD| [V^2/Hz]'); ax.grid(True,which='both',alpha=.3); ax.legend(); fig.tight_layout(); fig.savefig(a.out/'convergence.png',dpi=160); plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,5)); ax.semilogx(f[mask],p12.real[mask],label='Real'); ax.semilogx(f[mask],p12.imag[mask],label='Imaginary'); ax.axhline(0,color='gray',linewidth=.7); ax.set(xlabel='Frequency [Hz]',ylabel='CPSD [V^2/Hz]'); ax.legend(); ax.grid(True,which='both',alpha=.3); fig.tight_layout(); fig.savefig(a.out/'signed_cpsd.png',dpi=160); plt.close(fig)
    print(json.dumps(meta,indent=2)); return f,asd,p11,p22,p12


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path); p.add_argument('--glob',default='record_*.csv'); p.add_argument('--out',type=Path,default=Path('analysis'))
    p.add_argument('--nperseg',type=int,default=0,help='0=one full record (maximum resolution)'); p.add_argument('--overlap',type=float,default=.5); p.add_argument('--window',default='hann')
    p.add_argument('--gain1',type=float,default=1); p.add_argument('--gain2',type=float,default=1); p.add_argument('--delay2',type=float,default=0,help='CH2 delay relative to CH1, seconds'); p.add_argument('--transimpedance',type=float,default=0,help='DUT TIA magnitude in V/A, flat band only')
    p.add_argument('--fmax',type=float); p.add_argument('--columns',type=int,nargs=3,default=[0,1,2]); p.add_argument('--skiprows',type=int,default=1); p.add_argument('--delimiter',default=','); p.add_argument('--time-scale',type=float,default=1); p.add_argument('--voltage-scale',type=float,default=1)
    a=p.parse_args()
    if not 0<=a.overlap<1 or a.gain1==0 or a.gain2==0 or a.time_scale<=0 or a.voltage_scale<=0 or min(a.columns)<0 or (a.fmax is not None and a.fmax<=0): p.error('Invalid numeric arguments')
    paths=sorted(a.folder.glob(a.glob))
    if not paths: p.error('No paired CSV files found')
    analyze(paths,a)

if __name__=='__main__': main()
