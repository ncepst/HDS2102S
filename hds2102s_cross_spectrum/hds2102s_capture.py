"""HDS2102S: USB bulk SCPI, freeze/read both channels, save paired CSV.
Hardware not tested by author. Use only after sine-wave calibration.
"""
import argparse
import json
import time
import hashlib
from pathlib import Path
import re
import numpy as np


def si(value, unit):
    m = re.fullmatch(r'\s*([+-]?[\d.]+(?:[eE][+-]?\d+)?)\s*([munpkMGµμ]?)'+unit+r'\s*', str(value), re.I if unit=='V' else 0)
    if not m:
        raise ValueError(f'Unknown quantity: {value!r}')
    p = m[2]
    return float(m[1])*{'':1,'m':1e-3,'u':1e-6,'µ':1e-6,'μ':1e-6,'n':1e-9,'p':1e-12,'k':1e3,'K':1e3,'M':1e6,'G':1e9}[p]


def lower_keys(obj):
    if isinstance(obj, dict): return {k.lower():lower_keys(v) for k,v in obj.items()}
    if isinstance(obj, list): return [lower_keys(v) for v in obj]
    return obj


class Scope:
    def __init__(self, args):
        import usb.core
        import usb.util
        self.util = usb.util
        self.dev = None
        self.detached = False
        self.claimed = False
        self.iface = args.interface
        self.timeout = args.timeout_ms
        backend = None
        if args.libusb:
            import usb.backend.libusb1
            backend = usb.backend.libusb1.get_backend(find_library=lambda _: args.libusb)
            if backend is None: raise RuntimeError('Cannot load specified libusb DLL')
        ds = list(usb.core.find(find_all=True,idVendor=args.vid,idProduct=args.pid,backend=backend))
        if len(ds)!=1: raise RuntimeError(f'Expected exactly one OWON device, found {len(ds)}')
        self.dev=ds[0]
        try:
            try:
                if self.dev.is_kernel_driver_active(self.iface):
                    self.dev.detach_kernel_driver(self.iface); self.detached=True
            except NotImplementedError:
                pass
            # Do not reset or reconfigure a working USB interface.
            cfg=self.dev.get_active_configuration()
            itf=cfg[(self.iface,0)]
            self.epin=usb.util.find_descriptor(itf,bEndpointAddress=args.ep_in)
            self.epout=usb.util.find_descriptor(itf,bEndpointAddress=args.ep_out)
            if self.epin is None or self.epout is None: raise RuntimeError('USB endpoint missing')
            usb.util.claim_interface(self.dev,self.iface); self.claimed=True
        except BaseException:
            self.close(); raise

    def close(self):
        if self.dev is not None:
            try:
                if self.claimed: self.util.release_interface(self.dev,self.iface)
            finally:
                if self.detached:
                    try: self.dev.attach_kernel_driver(self.iface)
                    except Exception: pass
                self.util.dispose_resources(self.dev)
                self.dev=None

    def write(self, command):
        msg=(command.rstrip()+'\n').encode('ascii')
        if self.epout.write(msg,timeout=self.timeout)!=len(msg): raise IOError('Short USB write')

    def read(self):
        b=bytes(self.epin.read(16384,timeout=self.timeout))
        if not b: raise IOError('Empty USB read')
        return b

    def query(self, command, block=False):
        self.write(command)
        b=self.read()
        if not block:
            return b.decode('ascii').strip('\x00\r\n ')
        while len(b)<4: b+=self.read()
        length=int.from_bytes(b[:4],'little')
        if not 0<length<=65536: raise ValueError(f'Invalid response length {length}: {b[:32].hex()}')
        while len(b)<length+4: b+=self.read()
        if b[length+4:].strip(b'\x00\r\n'): raise ValueError('Unexpected trailing bytes')
        return b[4:4+length]

    def head(self):
        return lower_keys(json.loads(self.query(':DATA:WAVE:SCREEN:HEAD?',True).decode('utf-8').strip('\x00\r\n ')))

    def status(self):
        return self.query(':TRIGGER:STATUS?').upper()

    def wait_state(self, predicate, timeout=5):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            s=self.status()
            if predicate(s): return s
            time.sleep(.05)
        raise RuntimeError(f'Unexpected trigger state: {s}; try --manual')


def decode(raw, encoding):
    if encoding=='i16':
        if len(raw)%2: raise ValueError('Odd int16 payload')
        return np.frombuffer(raw,dtype='<i2').astype(float)
    x=np.frombuffer(raw,dtype='i1').astype(float)
    if encoding=='pairmean':
        if len(x)%2: raise ValueError('Odd pair payload')
        x=x.reshape(-1,2).mean(axis=1)
    return x


def convert(raw, ch, args):
    x=decode(raw,args.encoding)
    probe=float(str(ch['probe']).lower().rstrip('x')) if args.header_scale=='unattenuated' else 1.0
    vdiv=si(ch['scale'],'V')*probe
    v=(x-float(ch['offset']))*vdiv/args.codes_per_div
    if not np.isfinite(v).all(): raise ValueError('Nonfinite waveform')
    return v


def signature(h):
    ch=[{k:c.get(k) for k in ('name','display','coupling','probe','scale','offset','inverse')} for c in h['channel']]
    return (h['timebase'],{k:h['sample'].get(k) for k in ('datalen','fullscreen','type','depmem','samplerate')},ch)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,default=Path('captures'))
    p.add_argument('--count',type=int,default=100)
    p.add_argument('--encoding',choices=['pairmean','i8','i16'],default='pairmean')
    p.add_argument('--codes-per-div',type=float,default=25.)
    p.add_argument('--header-scale',choices=['unattenuated','displayed'],default='unattenuated')
    p.add_argument('--divisions',type=float,default=12.)
    p.add_argument('--fs',type=float,help='Calibrated screen-point rate (Hz); overrides derived rate')
    p.add_argument('--settle',type=float,default=.5,help='Minimum RUN time, seconds')
    p.add_argument('--manual',action='store_true',help='Use front-panel RUN/STOP instead of control commands')
    p.add_argument('--probe-only',action='store_true',help='Read identity and header without writes to settings')
    p.add_argument('--vid',type=lambda x:int(x,0),default=0x5345)
    p.add_argument('--pid',type=lambda x:int(x,0),default=0x1234)
    p.add_argument('--ep-in',type=lambda x:int(x,0),default=0x81)
    p.add_argument('--ep-out',type=lambda x:int(x,0),default=0x01)
    p.add_argument('--interface',type=int,default=0)
    p.add_argument('--timeout-ms',type=int,default=3000)
    p.add_argument('--libusb',help='Optional absolute path to libusb-1.0.dll')
    a=p.parse_args()
    if a.count<1 or a.codes_per_div<=0 or a.divisions<=0 or a.settle<0 or (a.fs is not None and a.fs<=0): p.error('Invalid numeric argument')
    s=Scope(a); changed=False
    try:
        idn=s.query('*IDN?'); print(idn)
        if 'HDS2102' not in idn.upper(): raise RuntimeError('Not an HDS2102-series instrument')
        h=s.head(); print(json.dumps(h,indent=2,ensure_ascii=False))
        if a.probe_only: return
        if not a.manual:
            sweep=s.query(':TRIGGER:SWEEP?').upper()
            if sweep!='AUTO': raise RuntimeError('Set trigger sweep to AUTO on instrument first (or use --manual)')
        a.out.mkdir(parents=True,exist_ok=False)
        (a.out/'session.json').write_text(json.dumps({'idn':idn,'settings':{k:str(v) if isinstance(v,Path) else v for k,v in vars(a).items()},'notice':'Screen-derived data; verify amplitude, sampling interval and synchronization with known sine wave.'},indent=2),encoding='utf-8')
        seen=set(); ref=None
        for i in range(a.count):
            if a.manual:
                input(f'[{i+1}/{a.count}] RUN, wait for new acquisition, STOP, then Enter: ')
            else:
                changed=True
                s.write(':RUNNING RUN')
                s.wait_state(lambda z:z in ('AUTO','TRIG','SCAN','READY'))
                tdiv=si(h['timebase']['scale'],'s')
                time.sleep(max(a.settle,2*a.divisions*tdiv))
                s.write(':RUNNING STOP')
            s.wait_state(lambda z:z=='STOP')
            h=s.head()
            if str(h['runstatus']).upper()!='STOP': raise RuntimeError('Header not stopped')
            if not str(h['sample']['type']).upper().startswith('SAMP'): raise RuntimeError('Use SAMPLE acquisition, not PEAK')
            if int(h['sample'].get('slowmove',-1))>=0: raise RuntimeError('Roll/slow-move record not supported')
            c={str(v['name']).upper():v for v in h['channel']}
            if any(str(c[k]['display']).upper()!='ON' for k in ('CH1','CH2')): raise RuntimeError('Enable both channels')
            b1=s.query(':DATA:WAVE:SCREEN:CH1?',True)
            b2=s.query(':DATA:WAVE:SCREEN:CH2?',True)
            # Double-read both while stopped to detect moving/stale-buffer anomalies.
            if b1!=s.query(':DATA:WAVE:SCREEN:CH1?',True) or b2!=s.query(':DATA:WAVE:SCREEN:CH2?',True): raise RuntimeError('Waveform changed while stopped')
            h2=s.head()
            if s.status()!='STOP' or str(h2['runstatus']).upper()!='STOP' or signature(h)!=signature(h2): raise RuntimeError('Scope changed during paired read')
            if ref is None: ref=signature(h)
            elif ref!=signature(h): raise RuntimeError('Settings changed between records; start new session')
            key=hashlib.sha256(b1+b2).hexdigest()
            if key in seen: raise RuntimeError('Duplicate paired record: stale acquisition or insufficient quantization/dither')
            seen.add(key)
            x,y=convert(b1,c['CH1'],a),convert(b2,c['CH2'],a)
            if len(x)!=len(y) or len(x)<32: raise RuntimeError('Invalid paired sample count')
            expected=int(h['sample']['datalen'])
            if len(x) not in (expected,expected//2) or len(b1)!=len(b2): raise RuntimeError('Payload/header mismatch: check encoding')
            if a.encoding in ('i8','pairmean') and any(np.any(np.abs(np.frombuffer(b,dtype='i1').astype(float))>=127) for b in (b1,b2)): print('WARNING: possible clipping',i+1)
            fs=a.fs or len(x)/(a.divisions*si(h['timebase']['scale'],'s'))
            t=np.arange(len(x))/fs
            stem=a.out/f'record_{i+1:05d}'
            np.savetxt(stem.with_suffix('.csv'),np.column_stack([t,x,y]),delimiter=',',header='time_s,ch1_V,ch2_V',comments='',fmt='%.12g')
            np.savez_compressed(stem.with_suffix('.npz'),raw_ch1=np.frombuffer(b1,dtype='u1'),raw_ch2=np.frombuffer(b2,dtype='u1'))
            stem.with_suffix('.json').write_text(json.dumps({'header':h,'fs_screen_hz':fs,'n':len(x),'raw_bytes_per_ch':len(b1),'timestamp_unix':time.time()},indent=2),encoding='utf-8')
            print(f'{i+1}/{a.count}: N={len(x)}, fs_screen={fs:g} Hz, raw={len(b1)} bytes/ch')
    finally:
        if changed:
            try: s.write(':RUNNING STOP')
            except Exception as e: print('STOP failed:',e)
        s.close()

if __name__=='__main__': main()
