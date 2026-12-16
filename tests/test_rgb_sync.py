import importlib.util
import pathlib
import struct
import unittest
from unittest.mock import patch

path=pathlib.Path(__file__).resolve().parents[1]/'addons'/'ftl-rgb-sync'/'addon.py'
spec=importlib.util.spec_from_file_location('rgb_sync',path)
a=importlib.util.module_from_spec(spec); spec.loader.exec_module(a)

def st(**kw): return a.config({**a.DEFAULTS,**kw})
def music(**kw):
    return dict(playing=True,accent=(100,200,50),now=10.,pulse=.8,line_age=.5,line_progress=.5,singing=True,has_lyrics=True,position=30,duration=100,track_age=.4,**{})|kw

def string(s):
    v=s.encode()+b'\0'; return struct.pack('<H',len(v))+v

def controller():
    d=struct.pack('<I',5)+b''.join(string(x) for x in ('Keyboard','Example','desc','v1','serial','usb'))
    d+=struct.pack('<HI',1,0)+string('Direct')+b'\0'*48+struct.pack('<H',0)
    d+=struct.pack('<H',1)+string('keys')+struct.pack('<IIIIH',1,2,2,2,0)
    d+=struct.pack('<H',2)+string('A')+struct.pack('<I',1)+string('B')+struct.pack('<I',2)
    d+=struct.pack('<H',2)+bytes([1,2,3,0,4,5,6,0])
    return struct.pack('<I',len(d)+4)+d

class Tests(unittest.TestCase):
    def test_packed(self): self.assertEqual(a.packed((1,2,3)),0x030201)
    def test_settings(self):
        s=st(fps='999',brightness='-2',speed='nan',effect='bad')
        self.assertEqual((s['fps'],s['brightness'],s['speed'],s['effect']),(30,.01,1,'beat'))
    def test_all_modes(self):
        for mode in a.MODES:
            for x in a.sample(st(effect=mode),music(),22): self.assertTrue(all(0<=c<=255 for c in x))
    def test_paused(self): self.assertEqual(a.sample(st(),music(playing=False),3),[(0,0,0)]*3)
    def test_album(self): self.assertEqual(a.effect(st(effect='album',brightness='100'),music(),0),(100,200,50))
    def test_progress(self):
        s=st(effect='progress',brightness='100'); m=music(); self.assertNotEqual(a.effect(s,m,0),a.effect(s,m,1))
    def test_karaoke_gap(self):
        s=st(effect='karaoke'); m=music(singing=False); self.assertEqual(a.effect(s,m,0),a.effect(s,m,1))
    def test_lyrics_and_seek(self):
        m=a.Music(); m.set_lyrics('x',[{'time':10,'end':12,'text':'test'},{'time':15,'end':17,'text':'line'}])
        with patch.object(a.time,'monotonic',return_value=100): m.set_track({'key':'x','playing':True,'position':10,'duration':30})
        self.assertTrue(m.snapshot(101)['singing']); self.assertFalse(m.snapshot(103)['singing']); self.assertAlmostEqual(m.snapshot(101)['line_progress'],.5)
        with patch.object(a.time,'monotonic',return_value=104): m.set_track({'key':'x','playing':True,'position':15,'duration':30})
        self.assertTrue(m.snapshot(105)['singing']); self.assertEqual(m.snapshot(105)['position'],16)
    def test_razer_payloads(self):
        r=a.Razer(st()); r.uri='http://localhost:1234/chromasdk'; r.heartbeat=a.time.monotonic(); calls=[]
        r.request=lambda method,url,body=None:calls.append((method,url,body)) or {}
        r.frame(st(effect='progress'),music()); self.assertEqual(len(calls),3)
        kb=calls[0][2]; self.assertEqual(kb['effect'],'CHROMA_CUSTOM_KEY'); self.assertEqual(len(kb['param']['key']),6); self.assertEqual(len(kb['param']['key'][0]),22)
        self.assertEqual(len(calls[1][2]['param']),9); self.assertEqual(len(calls[1][2]['param'][0]),7); self.assertEqual(len(calls[2][2]['param']),20)
        r.frame(st(effect='progress'),music()); self.assertEqual(len(calls),3)
    def test_razer_disconnect(self):
        r=a.Razer(st()); r.uri='http://localhost:1234/chromasdk'; calls=[]; r.request=lambda *args:calls.append(args); r.close(); self.assertEqual(calls[0][0],'DELETE'); self.assertIsNone(r.uri)
    def test_razer_rejects_remote_uri(self):
        r=a.Razer(st()); r.request=lambda *args:{'uri':'http://example.org/chromasdk'}
        with self.assertRaises(RuntimeError): r.connect()
    def test_corsair_structures(self):
        import ctypes as c
        self.assertEqual(c.sizeof(a.CueDevice),396); self.assertEqual(c.sizeof(a.CueColor),8); self.assertEqual(c.sizeof(a.CuePosition),24)
    def test_openrgb_parser(self):
        typ,name,vendor,mode,colors=a.parse_openrgb(controller()); self.assertEqual((typ,name,vendor,mode),(5,'Keyboard','Example','Direct')); self.assertEqual(len(colors),8)
    def test_openrgb_malformed(self):
        with self.assertRaises(ValueError): a.parse_openrgb(controller()[:-1])
    def test_openrgb_frame(self):
        o=a.OpenRGB(st()); o.sock=object(); o.devices=[(3,'Example',bytes(8))]; calls=[]; o.send=lambda *args:calls.append(args)
        with patch.object(a.select,'select',return_value=([],[],[])):
            o.frame(st(effect='album'),music()); o.frame(st(effect='album'),music())
        self.assertEqual(len(calls),1); self.assertEqual(calls[0][:2],(3,1050)); self.assertEqual(struct.unpack('<IH',calls[0][2][:6]),(14,2))
    def test_openrgb_restore(self):
        from unittest.mock import Mock
        o=a.OpenRGB(st()); o.sock=Mock(); original=bytes(range(8)); o.devices=[(3,'Example',original)]; calls=[]; o.send=lambda *args:calls.append(args)
        with patch.object(a.select,'select',return_value=([],[],[])): o.close()
        self.assertEqual(calls[0][2][6:],original); self.assertIsNone(o.sock)
    def test_hotplug_not_restored(self):
        from unittest.mock import Mock
        o=a.OpenRGB(st()); o.sock=Mock(); o.valid=False; o.devices=[(3,'Example',bytes(8))]; o.send=Mock(); o.close(); o.send.assert_not_called()
    def test_controller_disabled_lifecycle(self):
        class API:
            def get_settings(self): return {'active':False}
            def log(self,x): pass
        c=a.Controller(API()); c.close(); self.assertTrue(all(not w.thread.is_alive() for w in c.workers))

if __name__=='__main__': unittest.main()
