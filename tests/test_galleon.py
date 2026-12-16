import unittest
from unittest.mock import patch
from test_rgb_sync import a, st, music

class FakeHID:
    def __init__(self,mode=1): self.mode=mode; self.sent=[]; self.replies=[]; self.closed=False; self.fail=None
    def open(self): pass
    def read(self,ms=0): return self.replies.pop(0) if self.replies else None
    def write(self,p):
        self.sent.append(p); cmd=p[4]
        if self.fail==cmd: return
        r=bytearray(128); r[3]=cmd
        if cmd==0x1b: r[9]=42
        if cmd==2: r[5:9]=self.mode.to_bytes(4,'little')
        if cmd==1: self.mode=p[7]
        self.replies.append(b'\0'+r)
    def close(self): self.closed=True

class GalleonTests(unittest.TestCase):
    def test_exact_frame(self):
        colors=[(i,255-i,42) for i in range(146)]
        packets=list(a.galleon_frames(42,colors)); self.assertEqual(len(packets),4)
        self.assertTrue(all(len(p)==129 for p in packets)); self.assertEqual([p[4] for p in packets],[6,7,7,7]); self.assertEqual(packets[0][6:10],b'\xb8\x01\0\0')
        data=packets[0][10:]+b''.join(p[6:] for p in packets[1:]); self.assertEqual(data[:440],b'\x12\0'+b''.join(bytes(c) for c in colors)); self.assertFalse(any(data[440:]))
    def test_guard_rejects_persistent_and_bootloader(self):
        g=a.GalleonGuard()
        for cmd,p in [(1,b'\x03\0\x03\0'),(1,b'\xea\0\x01\0'),(0x0d,b'\0\x65\x6d'),(0x0f,b''),(7,b'\0')]:
            with self.assertRaises(ValueError): g.check(a.galleon_report(42,cmd,p))
    def test_guard_requires_open_and_sequence(self):
        g=a.GalleonGuard(); frames=list(a.galleon_frames(42,[(1,2,3)]*146))
        with self.assertRaises(ValueError): g.check(frames[0])
        g.confirm(a.galleon_report(42,0x0d,b'\0\x22\0'))
        with self.assertRaises(ValueError): g.check(frames[1])
        for p in frames: g.confirm(p)
        self.assertEqual(g.remaining,0)
        with self.assertRaises(ValueError): g.check(frames[1])
    def test_connect_frame_release(self):
        io=FakeHID(); g=a.Galleon(st(),io); g.connect(); self.assertEqual(io.mode,2)
        g.frame(st(effect='album'),music()); self.assertEqual([p[4] for p in io.sent][-4:],[6,7,7,7]); n=len(io.sent)
        g.frame(st(effect='album'),music()); self.assertEqual(len(io.sent),n)
        g.close(); self.assertEqual(io.mode,1); self.assertTrue(io.closed); self.assertIn('restored',g.message)
    def test_foreign_before_connection(self):
        io=FakeHID(); io.replies.append(bytes(129)); g=a.Galleon(st(),io)
        with self.assertRaises(a.GalleonConflict): g.connect()
        g.close(); self.assertEqual(io.sent,[])
    def test_existing_owner(self):
        io=FakeHID(mode=2); g=a.Galleon(st(),io)
        with self.assertRaises(a.GalleonConflict): g.connect()
        g.close(); self.assertEqual([p[4] for p in io.sent],[0x1b,2]); self.assertEqual(io.mode,2)
    def test_foreign_during_control(self):
        io=FakeHID(); g=a.Galleon(st(),io); g.connect(); n=len(io.sent); io.replies.append(bytes(129))
        with self.assertRaises(a.GalleonConflict): g.frame(st(),music())
        g.close(); self.assertEqual(len(io.sent),n)
    def test_timeout_stops_frame(self):
        io=FakeHID(); g=a.Galleon(st(),io); g.connect(); io.fail=7
        with self.assertRaises(TimeoutError): g.frame(st(),music())
        self.assertEqual([p[4] for p in io.sent][-2:],[6,7]); g.close(); self.assertEqual(io.mode,1)
    def test_mode_change(self):
        io=FakeHID(); g=a.Galleon(st(),io); g.connect(); io.mode=1; g.last_poll=-1e9
        with self.assertRaises(a.GalleonConflict): g.frame(st(),music())
        n=len(io.sent); g.close(); self.assertEqual(len(io.sent),n)
    def test_rate_limit(self):
        io=FakeHID(); g=a.Galleon(st(),io); g.connect(); g.frame(st(),music()); n=len(io.sent)
        with patch.object(a.time,'monotonic',return_value=g.last_frame+.01): g.frame(st(),music(pulse=.1))
        self.assertEqual(len(io.sent),n); g.close()
    def test_default_opt_in(self): self.assertFalse(st()['galleon'])
    def test_other_platform(self):
        with patch.object(a.sys,'platform','linux'):
            with self.assertRaisesRegex(RuntimeError,'Windows'): a.GalleonHID()
