"""OWON HDS2102S frequency response (USB SCPI, experimental hardware support).
Python 3.10+. See README.md. Default measurement: grounded, low-voltage DUT.
"""
from __future__ import annotations
import argparse
import csv
import json
import math
import time
from pathlib import Path
from datetime import datetime
import warnings
import numpy as np
from scipy.optimize import minimize_scalar

VID, PID = 0x5345, 0x1234
SCALES = np.array([.01,.02,.05,.1,.2,.5,1,2,5,10])
TIMES = np.array([2e-9,5e-9]+[m*10.**e for e in range(-8,3) for m in (1,2,5) if m*10.**e <=1000])
HEAD = ':DATA:WAVE:SCREEN:HEAD?'

def units(value, unit):
    import re
    text = str(value).strip().replace('µ','u').replace('μ','u')
    m = re.fullmatch(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z]*)',text)
    if not m: raise ValueError(f'Invalid quantity: {value!r}')
    num, u = m.groups(); u = u.lower(); unit = unit.lower()
    factors = {unit:1, 'm'+unit:1e-3, 'u'+unit:1e-6, 'n'+unit:1e-9, 'k'+unit:1e3, '':1}
    if u not in factors: raise ValueError(f'Unexpected unit: {value!r}')
    return float(num)*factors[u]

def gear(value, unit):
    # Exact 1-2-5 gears with human-readable SI suffix.
    for fac, prefix in [(1,'') ,(1e-3,'m'),(1e-6,'u'),(1e-9,'n')]:
        if value >= fac*(1-1e-10): return f'{value/fac:.8g}{prefix}{unit}'
    raise ValueError(value)

def normalize_keys(obj):
    if isinstance(obj,dict): return {k.upper():normalize_keys(v) for k,v in obj.items()}
    if isinstance(obj,list): return [normalize_keys(v) for v in obj]
    return obj

class HDS2102S:
    def __init__(self, args):
        import usb.core, usb.util, usb.backend.libusb1
        self.usb = usb; self.dev = None; self.detached = False; self.claimed = False
        self.timeout = args.timeout; self.pause = args.command_delay
        backend = None
        try:
            import libusb_package
            backend = libusb_package.get_libusb1_backend()
        except ImportError:
            pass
        devices = list(usb.core.find(find_all=True,idVendor=args.vid,idProduct=args.pid,backend=backend))
        if len(devices)!=1:
            raise RuntimeError(f'Expected one OWON USB device, found {len(devices)}. Check HID mode / driver / cable.')
        self.dev=devices[0]
        try:
            try: cfg=self.dev.get_active_configuration()
            except usb.core.USBError:
                self.dev.set_configuration(); cfg=self.dev.get_active_configuration()
            candidates=[]
            for intf in cfg:
                if intf.bAlternateSetting != 0: continue
                ins=[e for e in intf if e.bEndpointAddress & 0x80]
                outs=[e for e in intf if not e.bEndpointAddress & 0x80]
                for i in ins:
                    for o in outs:
                        if (args.ep_in is None or args.ep_in==i.bEndpointAddress) and (args.ep_out is None or args.ep_out==o.bEndpointAddress):
                            candidates.append((intf.bInterfaceNumber,i,o))
            if len(candidates)!=1:
                raise RuntimeError(f'Ambiguous USB endpoint pairs: {[(n,hex(i.bEndpointAddress),hex(o.bEndpointAddress)) for n,i,o in candidates]}; use --ep-in / --ep-out.')
            self.intf,self.ein,self.eout=candidates[0]
            try:
                if self.dev.is_kernel_driver_active(self.intf):
                    self.dev.detach_kernel_driver(self.intf); self.detached=True
            except NotImplementedError: pass
            usb.util.claim_interface(self.dev,self.intf); self.claimed=True
            self.idn=self.query('*IDN?')
            print(f'USB {self.eout.bEndpointAddress:#04x} -> {self.ein.bEndpointAddress:#04x}: {self.idn}')
            if 'HDS2102S' not in self.idn.upper(): raise RuntimeError('Not an HDS2102S; refusing to configure.')
        except BaseException:
            self.close(); raise
    def close(self):
        if self.dev is None: return
        try:
            if self.claimed: self.usb.util.release_interface(self.dev,self.intf)
            if self.detached: self.dev.attach_kernel_driver(self.intf)
        finally: self.usb.util.dispose_resources(self.dev); self.dev=None
    def send(self, cmd):
        data=(cmd+'\n').encode('ascii')
        if self.eout.write(data,timeout=self.timeout)!=len(data): raise IOError('Short USB write')
    def write(self, cmd):
        self.send(cmd); time.sleep(self.pause)
    def query(self,cmd,block=False):
        self.send(cmd)
        buf=bytearray(self.ein.read(4096,timeout=self.timeout))
        if not block:
            while b'\n' not in buf and len(buf)<4096:
                buf.extend(self.ein.read(4096,timeout=self.timeout))
            if b'\n' not in buf: raise IOError(f'Unterminated reply: {cmd}')
            return bytes(buf).split(b'\n',1)[0].decode('ascii').strip('\r\x00 ')
        if len(buf)<4: raise IOError('Missing 4-byte waveform header')
        length=int.from_bytes(buf[:4],'little')
        if not 0<length<=65536: raise IOError(f'Bad block length {length}')
        while len(buf)<length+4:
            chunk=self.ein.read(4096,timeout=self.timeout)
            if not len(chunk): raise IOError('Incomplete waveform block')
            buf.extend(chunk)
        return bytes(buf[4:4+length])
    def header(self):
        return normalize_keys(json.loads(self.query(HEAD,True).decode('utf-8').strip('\x00\r\n ')))
    def raw(self,ch):
        return self.query(f':DATA:WAVE:SCREEN:CH{ch}?',True)
    def scale(self,ch,value): self.write(f':CH{ch}:SCALE {gear(value,"V")}')
    def setup(self,a):
        self.write(':CHANNEL OFF')
        for ch,probe,scale in [(1,a.probe1,a.scale1),(2,a.probe2,a.scale2)]:
            self.write(f':CH{ch}:DISPLAY ON'); self.write(f':CH{ch}:PROBE {probe}X')
            self.write(f':CH{ch}:COUPLING DC'); self.write(f':CH{ch}:OFFSET 0'); self.scale(ch,scale)
        self.write(':ACQUIRE:MODE SAMPLE'); self.write(':HORIZONTAL:OFFSET 0')
        self.write(':TRIGGER:SINGLE:SOURCE CH1'); self.write(':TRIGGER:SINGLE:COUPLING DC')
        self.write(':TRIGGER:SINGLE:EDGE RISE'); self.write(':TRIGGER:SINGLE:EDGE:LEVEL 0V')
        self.write(':TRIGGER:SINGLE:SWEEP AUTO')
        self.write(':FUNCTION SINE'); self.write(':FUNCTION:OFFSET 0')
        self.write(f':FUNCTION:AMPLITUDE {a.vpp:.9g}')
        self.frequency(a.start,a); self.write(':CHANNEL ON')
    def frequency(self,f,a):
        target=a.cycles/(a.divisions*f)
        scale=float(TIMES[np.argmin(abs(np.log(TIMES/target)))])
        self.write(f':FUNCTION:FREQUENCY {f:.10g}')
        self.write(f':HORIZONTAL:SCALE {gear(scale,"s")}')
        return max(a.settle,a.settle_cycles/f,2*a.divisions*scale)
    def capture(self,a):
        head=self.header()
        # CH1 -> CH2 -> CH1 tests the stability of the trigger/time origin.
        b1,b2,b3=self.raw(1),self.raw(2),self.raw(1)
        return decode_capture(head,b1,b2,b3,a)

class BadTrace(ValueError): pass

def decode_capture(head,b1,b2,b3,a):
    head=normalize_keys(head); channels={c['NAME'].upper():c for c in head['CHANNEL']}
    n=len(b1)
    if n!=len(b2) or n!=len(b3) or n<64: raise BadTrace('Unequal or short waveform blocks')
    if head.get('DATATYPE','SCREEN').upper()!='SCREEN': raise BadTrace('Not screen data')
    if head.get('RUNSTATUS','').upper() in ('SCAN','READY','STOP'): raise BadTrace('Scope not continuously triggered; check RUN/STOP and trigger')
    sample=head['SAMPLE']; full=int(sample.get('FULLSCREEN',n)); length=int(sample.get('DATALEN',n))
    # Different firmware layouts: require a full-screen record, not a moving partial trace.
    if full!=length or n not in (length,2*length): raise BadTrace(f'Unexpected screen format: {n=} {full=} {length=}')
    encoding=a.encoding
    if encoding=='auto': encoding='pair' if n==2*length or n==600 else 'int8'
    def convert(b,ch):
        c=channels[f'CH{ch}']; probe=float(str(c['PROBE']).upper().rstrip('X'))
        if probe!=getattr(a,f'probe{ch}') or str(c['DISPLAY']).upper()!='ON': raise BadTrace('Channel display/probe mismatch')
        if str(c.get('COUPLING','DC')).upper()!='DC' or str(c.get('INVERSE','OFF')).upper()=='ON': raise BadTrace('Expected DC coupling and non-inverted channel')
        scale=units(c['SCALE'],'V')*probe if a.header_scale=='base' else units(c['SCALE'],'V')
        if encoding=='int16': raw=np.frombuffer(b,dtype='<i2').astype(float)
        else:
            raw=np.frombuffer(b,dtype=np.int8).astype(float)
        rail=float(np.max(abs(raw)))
        if encoding=='pair': raw=raw.reshape(-1,2).mean(axis=1)
        return raw,(raw-float(c['OFFSET']))*scale/25,scale,rail
    r1,y1,s1,p1=convert(b1,1); r2,y2,s2,p2=convert(b2,2); r3,y3,_,p3=convert(b3,1)
    dt=units(head['TIMEBASE']['SCALE'],'s')*a.divisions/len(y1)
    t=np.arange(len(y1))*dt
    return t,y1,y2,y3,(r1,r2,r3),(s1,s2),(max(p1,p3),p2),head

def fit(t,y,f):
    w=2*np.pi*f*t
    mat=np.column_stack((np.cos(w),np.sin(w),np.ones(len(t))))
    coef=np.linalg.lstsq(mat,y,rcond=None)[0]; c=complex(coef[0],-coef[1])
    rms=float(np.sqrt(np.mean((y-mat@coef)**2)))
    return c,rms,float(coef[2])

def estimate_frequency(t,y,nominal):
    # The timebase is approximate screen timing, not the ADC sample clock.
    # Search around expected frequency, reject large mismatches rather than aliasing silently.
    grid=np.linspace(.8*nominal,1.2*nominal,61)
    costs=[fit(t,y,f)[1] for f in grid]; i=int(np.argmin(costs))
    if i in (0,len(grid)-1): raise BadTrace('Frequency outside fit search range')
    res=minimize_scalar(lambda f:fit(t,y,f)[1],bounds=(grid[i-1],grid[i+1]),method='bounded',options={'xatol':nominal*1e-8})
    return float(res.x)

def analyze(t,y1,y2,y3,f,a):
    if len(t)<32 or f*(t[-1]-t[0])<1.8 or 1/(t[1]-t[0])/f<12: raise BadTrace('Insufficient cycles or screen points per cycle')
    ff=estimate_frequency(t,y1,f)
    if abs(ff/f-1)>a.freq_tolerance: raise BadTrace(f'Frequency mismatch: {ff:g} vs {f:g} Hz')
    c1,e1,_=fit(t,y1,ff); c2,e2,_=fit(t,y2,ff); c3,e3,_=fit(t,y3,ff)
    if min(abs(c1),abs(c2),abs(c3))<=0: raise BadTrace('Zero fitted amplitude')
    snr=[20*np.log10(abs(c)/np.sqrt(2)/max(e,1e-30)) for c,e in [(c1,e1),(c2,e2),(c3,e3)]]
    drift=abs(np.angle(c3/c1,deg=True)); amp_drift=abs(20*np.log10(abs(c3/c1)))
    if drift>a.phase_drift or amp_drift>1: raise BadTrace(f'CH1 unstable: {drift:.2f} deg, {amp_drift:.2f} dB')
    if min(snr)<a.min_snr: raise BadTrace(f'Low sine fit SNR: {min(snr):.1f} dB')
    c_ref=(c1+c3)/2
    return c2/c_ref,2*abs(c_ref),2*abs(c2),ff,min(snr),drift

def autorange(scope,a,f,wait):
    for _ in range(8):
        t,y1,y2,y3,raw,scales,rails,head=scope.capture(a)
        changes=False
        for ch,r,s,rail,probe in zip((1,2),raw[:2],scales,rails,(a.probe1,a.probe2)):
            gears=SCALES*probe; idx=int(np.argmin(abs(np.log(gears/s))))
            # Aim for 2.5-6 vertical divisions peak-to-peak (25 codes/div).
            peak=float(np.max(abs(r))); span=float(np.ptp(r))
            new=idx
            if rail>=98 or peak>85: new=min(idx+1,len(gears)-1)
            elif span<55 and peak<35: new=max(idx-1,0)
            if new!=idx: scope.scale(ch,float(gears[new])); changes=True
        if not changes: return
        time.sleep(wait)
    raise BadTrace('Vertical autorange failed to settle')

def phase_std(z):
    r=min(1.,abs(np.mean(z/abs(z))))
    return float(np.degrees(np.sqrt(max(0.,-2*np.log(max(r,1e-30))))))

def row_from_samples(f,samples,a):
    z=np.array([s[0] for s in samples]); m=np.mean(z)
    spread=phase_std(z); gain_std=float(np.std(20*np.log10(abs(z)),ddof=1)) if len(z)>1 else float('nan')
    if abs(m)==0 or spread>a.max_phase_std: raise BadTrace(f'Phase repeatability poor: {spread:.2f} deg')
    return dict(frequency_hz=f,fit_frequency_hz=float(np.mean([s[3] for s in samples])),
        vin_vpp=float(np.mean([s[1] for s in samples])),vout_vpp=float(np.mean([s[2] for s in samples])),
        h_real=m.real,h_imag=m.imag,gain_db=20*np.log10(abs(m)),phase_deg=np.angle(m,deg=True),
        gain_std_db=gain_std,phase_std_deg=spread,fit_snr_db=min(s[4] for s in samples),
        ch1_drift_deg=max(s[5] for s in samples),valid_count=len(samples),status='ok')

FIELDS='frequency_hz fit_frequency_hz vin_vpp vout_vpp h_real h_imag gain_db phase_deg gain_std_db phase_std_deg fit_snr_db ch1_drift_deg valid_count status corrected_real corrected_imag corrected_gain_db corrected_phase_deg phase_unwrapped_deg'.split()

def save_csv(path,rows):
    with path.open('w',newline='',encoding='utf-8-sig') as file:
        w=csv.DictWriter(file,fieldnames=FIELDS); w.writeheader(); w.writerows(rows)

def apply_cal(rows,cal):
    if cal:
        with cal.open(encoding='utf-8-sig') as file: ref=list(csv.DictReader(file))
        ref=[r for r in ref if r['status']=='ok']; x=np.array([float(r['frequency_hz']) for r in ref]); z=np.array([complex(float(r['h_real']),float(r['h_imag'])) for r in ref])
        if len(x)<2 or np.any(np.diff(x)<=0) or np.any(abs(z)==0): raise ValueError('Invalid calibration file')
    phases=[]; valid=[]
    for i,r in enumerate(rows):
        if r['status']!='ok': continue
        h=complex(r['h_real'],r['h_imag']); f=r['frequency_hz']
        if cal:
            j=int(np.argmin(abs(x-f)))
            if not np.isclose(x[j],f,rtol=1e-8,atol=0):
                r['status']='no calibration point'; continue
            h/=z[j]
        r.update(corrected_real=h.real,corrected_imag=h.imag,corrected_gain_db=20*np.log10(abs(h)),corrected_phase_deg=np.angle(h,deg=True))
        valid.append(i); phases.append(np.angle(h))
    # Do not unwrap through missing points.
    for indices in np.split(np.arange(len(valid)),np.flatnonzero(np.diff(valid)>1)+1):
        if len(indices):
            for j,p in zip(indices,np.degrees(np.unwrap(np.array(phases)[indices]))): rows[valid[j]]['phase_unwrapped_deg']=p

def plot(rows,out,show):
    import matplotlib.pyplot as plt
    f=np.array([r['frequency_hz'] for r in rows]); gain=[r.get('corrected_gain_db',np.nan) for r in rows]; phase=[r.get('phase_unwrapped_deg',np.nan) for r in rows]
    fig,ax=plt.subplots(2,1,sharex=True,figsize=(9,7),layout='constrained')
    ax[0].semilogx(f,gain,'o-',ms=3); ax[1].semilogx(f,phase,'o-',ms=3)
    ax[0].set_ylabel('Gain (dB)'); ax[1].set_ylabel('Phase (deg)'); ax[1].set_xlabel('Frequency (Hz)')
    ax[0].set_title('HDS2102S frequency response')
    for axis in ax: axis.grid(True,which='both',alpha=.35)
    for ext in ['png','svg']: fig.savefig(out/f'bode.{ext}',dpi=180)
    if show: plt.show()
    plt.close(fig)

def demo_capture(f,a,rng):
    t=np.arange(300)*a.cycles/(300*f); h=1/(1+1j*f/1000); ph=rng.uniform(-.1,.1)
    y1=a.vpp/2*np.cos(2*np.pi*f*t+ph); y2=np.real(a.vpp/2*h*np.exp(1j*(2*np.pi*f*t+ph)))
    return t,y1+rng.normal(0,1e-5,len(t)),y2+rng.normal(0,1e-5,len(t)),y1+rng.normal(0,1e-5,len(t))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['check','measure','calibrate','demo'])
    p.add_argument('--start',type=float,default=100); p.add_argument('--stop',type=float,default=1e6)
    p.add_argument('--ppd',type=int,default=10,help='points per decade'); p.add_argument('--vpp',type=float,default=.2)
    p.add_argument('--probe1',type=int,choices=[1,10],default=1); p.add_argument('--probe2',type=int,choices=[1,10],default=1)
    p.add_argument('--scale1',type=float,default=.2); p.add_argument('--scale2',type=float,default=.2)
    p.add_argument('--fixed-scale',action='store_true'); p.add_argument('--cycles',type=float,default=5); p.add_argument('--divisions',type=float,default=12)
    p.add_argument('--settle',type=float,default=.5); p.add_argument('--settle-cycles',type=float,default=10)
    p.add_argument('--averages',type=int,default=5); p.add_argument('--min-snr',type=float,default=15)
    p.add_argument('--phase-drift',type=float,default=5); p.add_argument('--max-phase-std',type=float,default=5)
    p.add_argument('--freq-tolerance',type=float,default=.06); p.add_argument('--encoding',choices=['auto','pair','int8','int16'],default='auto')
    p.add_argument('--header-scale',choices=['base','display'],default='base')
    p.add_argument('--timeout',type=int,default=3000); p.add_argument('--command-delay',type=float,default=.08)
    for name,default in [('vid',VID),('pid',PID),('ep-in',None),('ep-out',None)]: p.add_argument('--'+name,type=lambda x:int(x,0),default=default)
    p.add_argument('--cal',type=Path); p.add_argument('--out',type=Path); p.add_argument('--show',action='store_true'); p.add_argument('--save-waveforms',action='store_true')
    a=p.parse_args()
    if not (.1<=a.start<=a.stop<=25e6 and 0<a.vpp<=2 and a.ppd>=1 and a.averages>=2 and a.divisions>0 and 2<=a.cycles<=10 and a.settle>=0 and a.settle_cycles>=0 and a.timeout>0 and a.command_delay>=0 and 0<a.freq_tolerance<=.2): p.error('Invalid sweep settings (0.1 Hz–25 MHz, 0<Vpp<=2 V, averages>=2)')
    for ch in [1,2]:
        if not np.any(np.isclose(getattr(a,f'scale{ch}'),SCALES*getattr(a,f'probe{ch}'),rtol=1e-8,atol=0)): p.error(f'CH{ch} scale must be a valid gear for probe setting')
    if a.cal and a.mode!='measure': p.error('--cal is for measure mode')
    if a.mode=='check':
        scope=HDS2102S(a)
        try:
            print(json.dumps(scope.header(),indent=2)); print('Connection OK (no generator settings changed).')
        finally: scope.close()
        return
    if a.mode!='demo':
        print('Verify both probe switches, safe low-voltage common GND, scope RUN, GEN load setting (Hi-Z), and DUT limits.')
        print('Calibration: connect CH1 and CH2 to the same GEN OUT node.' if a.mode=='calibrate' else 'Measurement: GEN OUT -> DUT input, CH1 input, CH2 output.')
        if input('Type YES to enable GEN OUT: ').strip()!='YES': return
    out=a.out or Path('hds_bode_'+a.mode+'_'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    out.mkdir(parents=True,exist_ok=False)
    f_list=np.geomspace(a.start,a.stop,max(1,math.ceil(a.ppd*math.log10(a.stop/a.start))+1))
    rng=np.random.default_rng(2102); rows=[]; scope=None
    meta={k:str(v) if isinstance(v,Path) else v for k,v in vars(a).items()}; meta['hardware_verified']=False
    try:
        if a.mode!='demo':
            scope=HDS2102S(a); meta['idn']=scope.idn; scope.setup(a)
        (out/'settings.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
        for i,f in enumerate(f_list):
            samples=[]; reason=''
            try:
                if scope:
                    wait=scope.frequency(f,a); time.sleep(wait)
                    if not a.fixed_scale: autorange(scope,a,f,wait)
                for attempt in range(2*a.averages):
                    try:
                        if scope:
                            t,y1,y2,y3,raw,scales,rails,head=scope.capture(a)
                            if max(rails)>=98: raise BadTrace('Possible screen clipping')
                            if min(np.ptp(raw[0]),np.ptp(raw[1]),np.ptp(raw[2]))<8: raise BadTrace('Signal too small in screen codes')
                        else: t,y1,y2,y3=demo_capture(f,a,rng)
                        s=analyze(t,y1,y2,y3,f,a); samples.append(s)
                        if a.save_waveforms:
                            np.savetxt(out/f'wave_{i:04d}_{attempt:02d}.csv',np.column_stack((t,y1,y2,y3)),delimiter=',',header='time_s,ch1_v,ch2_v,ch1_repeat_v',comments='')
                        if len(samples)>=a.averages: break
                    except BadTrace as e: reason=str(e)
                    if scope: time.sleep(max(.05, a.cycles/f))
                if len(samples)<a.averages: raise BadTrace(f'{len(samples)}/{a.averages} valid: {reason}')
                r=row_from_samples(f,samples,a)
                print(f'{i+1:3}/{len(f_list)} {f:12.5g} Hz  {r["gain_db"]:8.3f} dB  {r["phase_deg"]:8.3f} deg')
            except BadTrace as e:
                r=dict(frequency_hz=f,valid_count=len(samples),status=str(e)); print(f'{f:g} Hz INVALID: {e}')
            rows.append(r); save_csv(out/'bode_raw.csv',rows)
    finally:
        if scope:
            try: scope.write(':CHANNEL OFF')
            except Exception as e: warnings.warn(f'Generator OFF command failed: {e}. Turn GEN OUT off manually!')
            finally: scope.close()
        if rows:
            apply_cal(rows,a.cal); save_csv(out/'bode.csv',rows); plot(rows,out,a.show)
    print(f'Results: {out.resolve()} ({sum(r["status"]=="ok" for r in rows)}/{len(rows)} valid)')

if __name__=='__main__': main()
