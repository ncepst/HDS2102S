"""Offline tests only (no hardware). Run: python test_analysis.py"""
import unittest
from types import SimpleNamespace
import numpy as np
from hds2102s_bode import decode_capture, analyze, apply_cal, BadTrace

class Test(unittest.TestCase):
    def setUp(self):
        self.a=SimpleNamespace(encoding='auto',header_scale='base',probe1=1,probe2=1,divisions=12,
            freq_tolerance=.06,phase_drift=5,min_snr=15)
        self.f=1000
        self.t=np.arange(300)*12*.0005/300
        self.h=1/(1+1j)
        self.x=.2*np.cos(2*np.pi*self.f*self.t+.2)
        self.y=np.real(.2*self.h*np.exp(1j*(2*np.pi*self.f*self.t+.2)))
        self.head={'TIMEBASE':{'SCALE':'500us'},'SAMPLE':{'FULLSCREEN':600,'DATALEN':600},'CHANNEL':[
            {'NAME':f'CH{i}','PROBE':'1X','SCALE':'100mV','OFFSET':0,'DISPLAY':'ON','COUPLING':'DC'} for i in (1,2)],'RUNSTATUS':'TRIG'}
    def raw(self,v): return np.repeat(np.rint(v*25/.1).astype(np.int8),2).tobytes()
    def test_pair_decode(self):
        t,x,y,x2,*_=decode_capture(self.head,self.raw(self.x),self.raw(self.y),self.raw(self.x),self.a)
        z,*_=analyze(t,x,y,x2,self.f,self.a)
        self.assertLess(abs(20*np.log10(abs(z))+3.0103),.05)
        self.assertLess(abs(np.angle(z,deg=True)+45),.3)
    def test_phase_drift_rejected(self):
        with self.assertRaises(BadTrace): analyze(self.t,self.x,self.y,np.roll(self.x,4),self.f,self.a)
    def test_unwrap(self):
        rows=[dict(status='ok',frequency_hz=i+1,h_real=np.cos(np.deg2rad(p)),h_imag=np.sin(np.deg2rad(p))) for i,p in enumerate([-170,-190,-210])]
        apply_cal(rows,None)
        np.testing.assert_allclose([r['phase_unwrapped_deg'] for r in rows],[-170,-190,-210])
    def test_incomplete(self):
        with self.assertRaises(BadTrace): decode_capture(self.head,b'\x00'*60,b'\x00'*60,b'\x00'*60,self.a)

if __name__=='__main__': unittest.main()
