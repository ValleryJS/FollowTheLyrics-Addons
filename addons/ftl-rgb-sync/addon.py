"""FTL RGB Sync. Hardware integrations are experimental until tested on devices."""
import bisect
import contextlib
import ctypes as C
import json
import math
import os
import re
import select
import socket
import struct
import sys
import threading
import time
import urllib.parse
import urllib.request

DEFAULTS = dict(active=False, razer=True, corsair=False, openrgb=False, galleon=False,
                keyboard=True, mouse=True, mousepad=True, effect='beat',
                palette='album', color='#A56BFF', secondary='#368BE9',
                brightness='45', fps='15', speed='1.0', corsair_dll='',
                openrgb_port='6742', restore=True)
MODES = {'album':'Album Sync', 'beat':'Beat Pulse', 'wave':'Lyric Wave',
         'karaoke':'Karaoke Progress', 'progress':'Track Progress',
         'ambient':'Ambient Flow', 'instrumental':'Instrumental Glow',
         'transition':'Track Transition', 'bass':'Bass Onset Pulse'}
KINDS = ('keyboard','mouse','mousepad')

def number(v, default, lo, hi):
    try:
        v = float(v)
        if math.isfinite(v): return max(lo,min(hi,v))
    except (ValueError,TypeError): pass
    return default

def color(s, fallback=(165,107,255)):
    if isinstance(s,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',s):
        return tuple(bytes.fromhex(s[1:]))
    return fallback

def mix(a,b,t):
    t=max(0,min(1,t)); return tuple(round(x+(y-x)*t) for x,y in zip(a,b))

def dim(a,t): return mix((0,0,0),a,t)

def packed(c): return c[0] | c[1]<<8 | c[2]<<16

def config(settings):
    s={**DEFAULTS,**settings}
    s['effect']=s['effect'] if s['effect'] in MODES else 'beat'
    s['brightness']=number(s['brightness'],45,1,100)/100
    s['fps']=number(s['fps'],15,5,30)
    s['speed']=number(s['speed'],1,.25,3)
    s['openrgb_port']=int(number(s['openrgb_port'],6742,1,65535))
    return s

class Music:
    def __init__(self):
        self.lock=threading.RLock(); self.track=None; self.anchor=0.; self.changed=0.
        self.lyrics={}; self.accent=None; self.last_beat=-1e9; self.strength=0.; self.hud_pulse=0.; self.hud_at=-1e9
    def set_track(self,t):
        now=time.monotonic()
        with self.lock:
            old=self.track or {}; new=dict(t) if t else None
            if new is None or old.get('key')!=new.get('key'):
                self.changed=now; self.accent=None; self.last_beat=-1e9; self.hud_at=-1e9
            self.track=new; self.anchor=now
    def set_lyrics(self,key,lines):
        result=[]
        for ln in lines or []:
            try:
                start=float(ln['time']); end=ln.get('end')
                if not math.isfinite(start) or start<0 or not str(ln.get('text','')).strip(): continue
                end=float(end) if end is not None else None
                if end is not None and (not math.isfinite(end) or end<=start): end=None
                result.append((start,end))
            except (TypeError,ValueError,KeyError): continue
        result.sort()
        with self.lock:
            self.lyrics[str(key)]=tuple(result)
            while len(self.lyrics)>12: self.lyrics.pop(next(iter(self.lyrics)))
    def beat(self,strength):
        with self.lock:
            self.last_beat=time.monotonic(); self.strength=number(strength,0,0,1)
    def observe_pulse(self,value):
        with self.lock:
            self.hud_pulse=number(value,0,0,1); self.hud_at=time.monotonic()
    def set_accent(self,value):
        try: c=(value.red(),value.green(),value.blue())
        except (AttributeError,RuntimeError): return
        with self.lock: self.accent=c
    def snapshot(self,now=None):
        now=time.monotonic() if now is None else now
        with self.lock:
            t=dict(self.track or {}); pos=number(t.get('position'),0,0,1e9)
            if t.get('playing'): pos+=max(0,now-self.anchor)
            duration=number(t.get('duration'),0,0,1e9)
            if duration: pos=min(pos,duration)
            lines=self.lyrics.get(str(t.get('key')),())
            idx=bisect.bisect_right([v[0] for v in lines],pos)-1
            elapsed=1e9; line_progress=0.; singing=False
            if idx>=0:
                start,end=lines[idx]; next_start=lines[idx+1][0] if idx+1<len(lines) else None
                end=end if end is not None else min(start+8,next_start if next_start is not None else start+8)
                if next_start is not None: end=min(end,next_start)
                elapsed=pos-start; singing=pos<end; line_progress=number(elapsed/max(.05,end-start),0,0,1)
            return dict(playing=bool(t.get('playing')), position=pos,duration=duration,
                        has_lyrics=bool(lines),singing=singing,line_age=elapsed,line_progress=line_progress,
                        accent=self.accent,pulse=max(self.strength*math.exp(-max(0,now-self.last_beat)*5),self.hud_pulse*math.exp(-max(0,now-self.hud_at)*7)),
                        track_age=max(0,now-self.changed),now=now,title=t.get('title',''))

def effect(s,m,x):
    a=(m['accent'] if s['palette']=='album' and m['accent'] else color(s['color']))
    b=color(s['secondary']); mode=s['effect']; speed=s['speed']; now=m['now']
    if not m['playing']: return (0,0,0)
    pulse=m['pulse']; phase=now*speed
    if mode=='album': c=a
    elif mode in ('beat','bass'): c=mix(dim(a,.22),b if mode=='bass' else a,pulse)
    elif mode=='ambient': c=mix(a,b,(1+math.sin(phase*.7+x*5))/2)
    elif mode=='wave':
        age=m['line_age']*speed; peak=math.exp(-((x-age/1.5)/.19)**2) if age<2 else 0
        c=mix(dim(a,.22),b,peak)
    elif mode=='karaoke': c=mix(dim(a,.18),b,1 if m['singing'] and x<=m['line_progress'] else 0)
    elif mode=='progress': c=mix(dim(a,.15),b,1 if m['duration'] and x<=m['position']/m['duration'] else 0)
    elif mode=='instrumental': c=mix(a,b,(1+math.sin(phase*1.6+x*6))/2) if m['has_lyrics'] and not m['singing'] else dim(a,.30)
    elif mode=='transition': c=mix(a,b,max(0,1-m['track_age']*speed/2)*(1+math.sin(x*5-m['track_age']*5))/2)
    else: c=a
    return dim(c,s['brightness'])

def sample(s,m,n): return [effect(s,m,i/max(1,n-1)) for i in range(n)]

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class Razer:
    name='Razer'; endpoint='http://127.0.0.1:54235/razer/chromasdk'
    def __init__(self,s): self.s=s; self.uri=None; self.heartbeat=0; self.last={}; self.disabled={}; self.message=''
    @staticmethod
    def request(method,url,body=None):
        req=urllib.request.Request(url,method=method,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        # Avoid proxying traffic outside the machine.
        with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=.7) as f:
            raw=f.read(65536); reply=json.loads(raw) if raw else {}
        if reply.get('result',0)!=0: raise RuntimeError('Chroma error '+str(reply['result']))
        return reply
    def connect(self):
        kinds=[k for k in KINDS if self.s[k]]
        if not kinds: raise RuntimeError('No peripheral classes selected')
        r=self.request('POST',self.endpoint,dict(title='FTL RGB Sync',description='FollowTheLyrics RGB synchronization',author={'name':'ValleryJS','contact':'https://github.com/ValleryJS'},device_supported=kinds,category='application'))
        u=urllib.parse.urlparse(r['uri'])
        if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost','::1') or u.username or u.password: raise RuntimeError('Unexpected Chroma session URL')
        self.uri=r['uri'].rstrip('/'); self.heartbeat=time.monotonic(); self.message='Chroma session connected (device presence not verified)'
    def frame(self,s,m):
        if time.monotonic()-self.heartbeat>=1:
            self.request('PUT',self.uri+'/heartbeat'); self.heartbeat=time.monotonic()
        errors=[]; successes=0
        for k,rows,cols in [('keyboard',6,22),('mouse',9,7),('mousepad',1,20)]:
            if not s[k]: continue
            if self.disabled.get(k,0)>time.monotonic(): continue
            values=[packed(c) for c in sample(s,m,cols)]
            if len(set(values))==1: body={'effect':'CHROMA_STATIC','param':{'color':values[0]}}
            elif k=='keyboard': body={'effect':'CHROMA_CUSTOM_KEY','param':{'color':[values[:] for _ in range(rows)],'key':[[v|0x01000000 for v in values] for _ in range(rows)]}}
            elif k=='mouse': body={'effect':'CHROMA_CUSTOM2','param':[values[:] for _ in range(rows)]}
            else: body={'effect':'CHROMA_CUSTOM','param':values}
            if self.last.get(k)==body: successes+=1; continue
            try:
                self.request('PUT',self.uri+'/'+k,body); self.last[k]=body; successes+=1
            except (OSError,ValueError,RuntimeError) as e:
                errors.append(k+': '+str(e)); self.disabled[k]=time.monotonic()+3
        if errors and not successes: self.message='Chroma session; '+ '; '.join(errors)
        elif errors: self.message='Partial Chroma output: '+'; '.join(errors)
        elif successes: self.message='Chroma effects accepted (hardware not enumerated)'
    def close(self):
        if self.uri:
            with contextlib.suppress(Exception): self.request('DELETE',self.uri)
        self.uri=None

class CueDevice(C.Structure):
    _fields_=[('type',C.c_int),('id',C.c_char*128),('serial',C.c_char*128),('model',C.c_char*128),('ledCount',C.c_int),('channelCount',C.c_int)]
class CuePosition(C.Structure):
    _fields_=[('id',C.c_uint),('cx',C.c_double),('cy',C.c_double)]
class CueColor(C.Structure):
    _fields_=[('id',C.c_uint),('r',C.c_ubyte),('g',C.c_ubyte),('b',C.c_ubyte),('a',C.c_ubyte)]
class CueFilter(C.Structure): _fields_=[('mask',C.c_int)]
CUE_CALLBACK=C.CFUNCTYPE(None,C.c_void_p,C.POINTER(C.c_int))

class Corsair:
    name='Corsair'
    def __init__(self,s): self.s=s; self.dll=None; self.connected=threading.Event(); self.devices=[]; self.callback=None; self.refresh=0; self.message=''; self.last={}; self.dll_dir=None; self.started=False
    def call(self,n,*args):
        ret=getattr(self.dll,n)(*args)
        if ret: raise RuntimeError(f'{n}: iCUE error {ret}')
    def connect(self):
        if sys.platform!='win32': raise RuntimeError('Native iCUE integration is Windows only in this release')
        p=os.path.abspath(os.path.expanduser(self.s['corsair_dll'])) if self.s['corsair_dll'] else ''
        if not p or not os.path.isfile(p) or not p.lower().endswith('.dll'): raise RuntimeError('Select the official iCUE SDK 4 DLL in RGB Sync settings')
        if hasattr(os,'add_dll_directory'): self.dll_dir=os.add_dll_directory(os.path.dirname(p))
        self.dll=C.CDLL(p)
        sig={'CorsairConnect':[CUE_CALLBACK,C.c_void_p],'CorsairDisconnect':[], 'CorsairGetDevices':[C.POINTER(CueFilter),C.c_int,C.POINTER(CueDevice),C.POINTER(C.c_int)], 'CorsairGetLedPositions':[C.c_char_p,C.c_int,C.POINTER(CuePosition),C.POINTER(C.c_int)],'CorsairSetLedColors':[C.c_char_p,C.c_int,C.POINTER(CueColor)]}
        for name,args in sig.items():
            fn=getattr(self.dll,name); fn.argtypes=args; fn.restype=C.c_int
        def state(_ctx,data):
            if data and data[0]==6: self.connected.set()
            else: self.connected.clear()
        self.callback=CUE_CALLBACK(state); self.call('CorsairConnect',self.callback,None); self.started=True
        if not self.connected.wait(2): raise RuntimeError('iCUE not connected; enable third-party SDK control')
        self.enumerate()
    def enumerate(self):
        mask=sum(v for k,v in zip(KINDS,(1,2,4)) if self.s[k]); dev=(CueDevice*64)(); count=C.c_int()
        self.call('CorsairGetDevices',C.byref(CueFilter(mask)),64,dev,C.byref(count)); found=[]
        for d in dev[:max(0,min(64,count.value))]:
            if not d.type&mask or d.ledCount<=0: continue
            pos=(CuePosition*512)(); n=C.c_int(); self.call('CorsairGetLedPositions',d.id,512,pos,C.byref(n))
            points=list(pos[:max(0,min(512,n.value))]); xs=[p.cx for p in points]
            if not xs: continue
            lo,hi=min(xs),max(xs)
            locations=[(p.id,(p.cx-lo)/(hi-lo) if hi>lo else i/max(1,len(points)-1)) for i,p in enumerate(points)]
            found.append((d.id,d.model.decode(errors='replace'),locations))
        self.devices=found; self.refresh=time.monotonic(); self.last={}; self.message='iCUE: '+(', '.join(d[1] for d in found) if found else 'no selected devices')
    def frame(self,s,m):
        if not self.connected.is_set(): raise RuntimeError('iCUE connection lost')
        if time.monotonic()-self.refresh>10: self.enumerate()
        for device,name,points in self.devices:
            values=[effect(s,m,x) for _,x in points]
            if self.last.get(device)==values: continue
            colors=(CueColor*len(points))(*(CueColor(i,*c,255) for (i,_),c in zip(points,values)))
            self.call('CorsairSetLedColors',device,len(colors),colors); self.last[device]=values
    def close(self):
        if self.dll and self.started:
            with contextlib.suppress(Exception): self.call('CorsairDisconnect')
        self.started=False; self.connected.clear(); self.dll=None
        # Keep callback alive until disconnect returns.
        self.callback=None
        if self.dll_dir: self.dll_dir.close(); self.dll_dir=None

class Reader:
    def __init__(self,b): self.b=b; self.i=0
    def take(self,n):
        if n<0 or self.i+n>len(self.b): raise ValueError('Invalid OpenRGB packet')
        v=self.b[self.i:self.i+n]; self.i+=n; return v
    def u16(self): return struct.unpack('<H',self.take(2))[0]
    def u32(self): return struct.unpack('<I',self.take(4))[0]
    def string(self): return self.take(self.u16()).rstrip(b'\0').decode('utf-8','replace')

def parse_openrgb(data):
    # Negotiated protocol 3, not protocol 4+; preserves existing Direct mode.
    r=Reader(data); size=r.u32()
    if size!=len(data): raise ValueError('OpenRGB controller size mismatch')
    typ=r.u32(); name=r.string(); vendor=r.string()
    for _ in range(4): r.string()
    n=r.u16(); active=r.u32(); modes=[]
    for _ in range(n):
        modes.append(r.string()); r.take(48); r.take(4*r.u16())
    for _ in range(r.u16()):
        r.string(); r.take(16); r.take(r.u16())
    leds=r.u16()
    for _ in range(leds): r.string(); r.take(4)
    count=r.u16(); colors=r.take(count*4)
    if count!=leds or not count or count>4096: raise ValueError('Unsupported OpenRGB LED count')
    if r.i!=len(data): raise ValueError('Unexpected OpenRGB controller format')
    return typ,name,vendor,(modes[active] if active<len(modes) else ''),colors

class OpenRGB:
    name='OpenRGB'
    def __init__(self,s): self.s=s; self.sock=None; self.devices=[]; self.message=''; self.last={}; self.refresh=0; self.valid=True
    def send(self,dev,cmd,data=b''): self.sock.sendall(struct.pack('<4sIII',b'ORGB',dev,cmd,len(data))+data)
    def exact(self,n):
        out=bytearray()
        while len(out)<n:
            a=self.sock.recv(n-len(out))
            if not a: raise ConnectionError('OpenRGB disconnected')
            out.extend(a)
        return bytes(out)
    def read(self):
        magic,dev,cmd,n=struct.unpack('<4sIII',self.exact(16))
        if magic!=b'ORGB' or n>8*1024*1024: raise ValueError('Invalid OpenRGB header')
        return dev,cmd,self.exact(n)
    def request(self,dev,cmd,payload=b''):
        self.send(dev,cmd,payload)
        for _ in range(64):
            d,c,b=self.read()
            if c==100: self.valid=False; raise ConnectionError('OpenRGB device list changed')
            if (d,c)==(dev,cmd): return b
        raise RuntimeError('OpenRGB response missing')
    def connect(self):
        self.sock=socket.create_connection(('127.0.0.1',self.s['openrgb_port']),timeout=.7)
        if struct.unpack('<I',self.request(0,40,struct.pack('<I',3)))[0]<3: raise RuntimeError('OpenRGB SDK protocol 3 or newer required')
        self.send(0,50,b'FTL RGB Sync\0'); self.enumerate()
    def enumerate(self):
        raw=self.request(0,0); n=struct.unpack('<I',raw)[0]
        if n>128: raise ValueError('Unexpected controller count')
        found=[]; skipped=[]
        for idx in range(n):
            typ,name,vendor,mode,original=parse_openrgb(self.request(idx,1,struct.pack('<I',3)))
            k={5:'keyboard',6:'mouse',7:'mousepad'}.get(typ)
            if not k or not self.s[k]: continue
            label=(name+' '+vendor).lower()
            if self.s['razer'] and 'razer' in label or self.s['corsair'] and 'corsair' in label: continue
            if self.s.get('galleon') and 'galleon' in label: continue
            if mode.lower()!='direct': skipped.append(name); continue
            found.append((idx,name,original))
        self.devices=found; self.last={}; self.refresh=time.monotonic(); self.valid=True
        self.message='OpenRGB: '+(', '.join(d[1] for d in found) if found else 'no selected Direct-mode devices')+('; set Direct mode: '+', '.join(skipped) if skipped else '')
    def frame(self,s,m):
        while select.select([self.sock],[],[],0)[0]:
            _,cmd,_=self.read()
            if cmd==100: self.valid=False; raise ConnectionError('OpenRGB device list changed')
        for idx,name,original in self.devices:
            values=b''.join(bytes((*c,0)) for c in sample(s,m,len(original)//4))
            if self.last.get(idx)==values: continue
            self.send(idx,1050,struct.pack('<IH',6+len(values),len(values)//4)+values); self.last[idx]=values
    def close(self):
        if self.sock:
            if self.valid and self.s['restore']:
                with contextlib.suppress(Exception):
                    # Do not restore stale indexes after hotplug.
                    while select.select([self.sock],[],[],0)[0]:
                        _,cmd,_=self.read()
                        if cmd==100: self.valid=False
                    if self.valid:
                        for idx,name,original in self.devices:
                            self.send(idx,1050,struct.pack('<IH',6+len(original),len(original)//4)+original)
            with contextlib.suppress(OSError): self.sock.close()
        self.sock=None

# GALLEON live protocol reference: GalleonCore, Paul Woisard and Aaryush1,
# docs/WINDOWS_LIVE_LIGHTING_CSHARP.md and lib/keyboard/LiveFrame.h.
# Independently implemented Python transport; no GalleonCore process required.
class GalleonConflict(RuntimeError): pass

class GalleonGuard:
    """Only permit volatile RGB commands; state advances on acknowledged reports."""
    def __init__(self): self.open=False; self.remaining=0
    def check(self,p):
        if len(p)!=129 or p[:3]!=b'\0\0\1': raise ValueError('Invalid HID report')
        session,cmd=p[3:5]; q=p[5:]
        if cmd==0x1b and session==0 and q[0]==1 and not any(q[5:]): return
        if not session: raise ValueError('No live session')
        if cmd==2 and q[0]==3 and not any(q[1:]): return
        if cmd==1 and q[:2]==b'\x03\0' and q[2] in (1,2) and not any(q[3:]): return
        if cmd==0x0d and q[:3]==b'\0\x22\0' and not any(q[3:]) and not self.remaining: return
        if cmd==5 and q[0]==1 and not any(q[1:]): return
        if cmd==6 and self.open and not self.remaining and q[:5]==b'\0'+struct.pack('<I',440) and q[5:7]==b'\x12\0': return
        if cmd==7 and self.open and self.remaining and q[0]==0 and not any(q[1+min(123,self.remaining):]): return
        raise ValueError('GALLEON command rejected by live-only allowlist')
    def confirm(self,p):
        self.check(p)
        cmd=p[4]
        if cmd==0x0d: self.open=True
        elif cmd==5: self.open=False; self.remaining=0
        elif cmd==6: self.remaining=321
        elif cmd==7: self.remaining=max(0,self.remaining-123)
        elif cmd==1 and p[7]==1: self.open=False; self.remaining=0

def galleon_report(session,cmd,payload=b''):
    raw=bytes((0,0,1,session,cmd))+payload
    if len(raw)>129: raise ValueError('Report too long')
    return raw.ljust(129,b'\0')

def galleon_frames(session,colors):
    if len(colors)!=146 or any(len(c)!=3 for c in colors): raise ValueError('Expected 146 RGB triplets')
    data=b'\x12\0'+b''.join(bytes(c) for c in colors)
    yield galleon_report(session,6,b'\0'+struct.pack('<I',440)+data[:119])
    for i in range(119,440,123): yield galleon_report(session,7,b'\0'+data[i:i+123])

# Approximate US HID usage positions, with fallback for other layout keys.
_GALLEON_X={}
for _row in ((0x29,*range(0x3a,0x46),0x46,0x47,0x48),
             (0x35,*range(0x1e,0x28),0x2d,0x2e,0x2a,0x49,0x4a,0x4b),
             (0x2b,20,26,8,21,23,28,24,12,18,19,0x2f,0x30,0x31,0x4c,0x4d,0x4e),
             (0x39,4,22,7,9,10,11,13,14,15,0x33,0x34,0x28),
             (0xe1,29,27,6,25,5,17,16,0x36,0x37,0x38,0xe5,0x52),
             (0xe0,0xe3,0xe2,0x2c,0xe6,0xe7,0x65,0xe4,0x50,0x51,0x4f)):
    for _i,_key in enumerate(_row): _GALLEON_X[_key]=_i/max(1,len(_row)-1)
for _i in range(0x82,0x92): _GALLEON_X[_i]=(_i-0x82)/15

class GalleonHID:
    """Windows SetupAPI + HID. One validated vendor collection, overlapped I/O."""
    def __init__(self):
        if sys.platform!='win32': raise RuntimeError('GALLEON Direct requires Windows')
        from ctypes import wintypes as W
        self.W=W; self.k=C.WinDLL('kernel32',use_last_error=True); self.h=C.WinDLL('hid',use_last_error=True); self.setup=C.WinDLL('setupapi',use_last_error=True)
        self.handle=None; self.pending=None
        class GUID(C.Structure): _fields_=[('a',W.DWORD),('b',W.WORD),('c',W.WORD),('d',C.c_ubyte*8)]
        class IFACE(C.Structure): _fields_=[('size',W.DWORD),('guid',GUID),('flags',W.DWORD),('reserved',C.c_size_t)]
        class ATTR(C.Structure): _fields_=[('size',W.ULONG),('vendor',W.USHORT),('product',W.USHORT),('version',W.USHORT)]
        class CAPS(C.Structure): _fields_=[('usage',W.USHORT),('page',W.USHORT),('input',W.USHORT),('output',W.USHORT),('feature',W.USHORT),('rest',W.USHORT*27)]
        class OVER(C.Structure): _fields_=[('internal',C.c_size_t),('high',C.c_size_t),('offset',W.DWORD),('offsethigh',W.DWORD),('event',W.HANDLE)]
        self.OVER=OVER; self.IFACE=IFACE; self.ATTR=ATTR; self.CAPS=CAPS; self.GUID=GUID
        P=C.c_void_p; D=W.DWORD; H=W.HANDLE; B=W.BOOL
        for lib,name,args,ret in [
          (self.h,'HidD_GetHidGuid',[C.POINTER(GUID)],None),
          (self.h,'HidD_GetAttributes',[H,C.POINTER(ATTR)],C.c_ubyte),
          (self.h,'HidD_GetPreparsedData',[H,C.POINTER(P)],C.c_ubyte),
          (self.h,'HidD_FreePreparsedData',[P],C.c_ubyte),
          (self.h,'HidP_GetCaps',[P,C.POINTER(CAPS)],C.c_long),
          (self.setup,'SetupDiGetClassDevsW',[C.POINTER(GUID),W.LPCWSTR,H,D],H),
          (self.setup,'SetupDiEnumDeviceInterfaces',[H,P,C.POINTER(GUID),D,C.POINTER(IFACE)],B),
          (self.setup,'SetupDiGetDeviceInterfaceDetailW',[H,C.POINTER(IFACE),P,D,C.POINTER(D),P],B),
          (self.setup,'SetupDiDestroyDeviceInfoList',[H],B),
          (self.k,'CreateFileW',[W.LPCWSTR,D,D,P,D,D,H],H),
          (self.k,'CreateEventW',[P,B,B,W.LPCWSTR],H),
          (self.k,'CloseHandle',[H],B),
          (self.k,'ReadFile',[H,P,D,C.POINTER(D),C.POINTER(OVER)],B),
          (self.k,'WriteFile',[H,P,D,C.POINTER(D),C.POINTER(OVER)],B),
          (self.k,'GetOverlappedResult',[H,C.POINTER(OVER),C.POINTER(D),B],B),
          (self.k,'CancelIoEx',[H,C.POINTER(OVER)],B),
          (self.k,'WaitForSingleObject',[H,D],D)]:
            f=getattr(lib,name); f.argtypes=args; f.restype=ret
    def open(self):
        W=self.W; guid=self.GUID(); self.h.HidD_GetHidGuid(C.byref(guid)); invalid=C.c_void_p(-1).value
        devs=self.setup.SetupDiGetClassDevsW(C.byref(guid),None,None,0x12)
        if devs==invalid: raise C.WinError(C.get_last_error())
        matches=[]
        try:
            for i in range(1024):
                d=self.IFACE(); d.size=C.sizeof(d)
                if not self.setup.SetupDiEnumDeviceInterfaces(devs,None,C.byref(guid),i,C.byref(d)): break
                n=W.DWORD(); self.setup.SetupDiGetDeviceInterfaceDetailW(devs,C.byref(d),None,0,C.byref(n),None)
                if not 8<=n.value<=65536: continue
                buf=C.create_string_buffer(n.value); C.cast(buf,C.POINTER(W.DWORD))[0]=8 if C.sizeof(C.c_void_p)==8 else 6
                if not self.setup.SetupDiGetDeviceInterfaceDetailW(devs,C.byref(d),buf,n,None,None): continue
                path=C.wstring_at(C.addressof(buf)+4); lower=path.lower()
                if not all(v in lower for v in ('vid_1b1c','pid_2b0c','mi_01')): continue
                h=self.k.CreateFileW(path,0xc0000000,3,None,3,0x40000000,None)
                if h==invalid: continue
                keep=False
                try:
                    attr=self.ATTR(); attr.size=C.sizeof(attr); caps=self.CAPS(); data=C.c_void_p()
                    if not self.h.HidD_GetAttributes(h,C.byref(attr)) or (attr.vendor,attr.product)!=(0x1b1c,0x2b0c): continue
                    if not self.h.HidD_GetPreparsedData(h,C.byref(data)): continue
                    try: ok=self.h.HidP_GetCaps(data,C.byref(caps))==0x00110000
                    finally: self.h.HidD_FreePreparsedData(data)
                    if ok and (caps.page,caps.usage,caps.input,caps.output)==(0xff42,1,129,129): matches.append(h); keep=True
                finally:
                    if not keep: self.k.CloseHandle(h)
            if len(matches)!=1: raise RuntimeError('Expected exactly one GALLEON vendor interface (129-byte HID reports); found '+str(len(matches)))
            self.handle=matches.pop()
        finally:
            for h in matches: self.k.CloseHandle(h)
            self.setup.SetupDiDestroyDeviceInfoList(devs)
    def _begin(self,write=None):
        W=self.W; event=self.k.CreateEventW(None,True,False,None)
        if not event: raise C.WinError(C.get_last_error())
        ov=self.OVER(); ov.event=event; buf=C.create_string_buffer(write if write is not None else bytes(129),129); count=W.DWORD()
        f=self.k.WriteFile if write is not None else self.k.ReadFile
        if f(self.handle,buf,129,C.byref(count),C.byref(ov)): return (ov,buf,count.value)
        err=C.get_last_error()
        if err==997: return (ov,buf,None)
        self.k.CloseHandle(event); raise C.WinError(err)
    def _finish(self,op,ms):
        ov,buf,done=op
        if done is None:
            wait=self.k.WaitForSingleObject(ov.event,ms)
            if wait==258: return None
            if wait!=0: raise C.WinError(C.get_last_error())
            n=self.W.DWORD()
            if not self.k.GetOverlappedResult(self.handle,C.byref(ov),C.byref(n),False): raise C.WinError(C.get_last_error())
            done=n.value
        if done!=129: raise IOError('Short GALLEON HID report')
        return buf.raw
    def _dispose(self,op):
        if op is None: return
        ov,buf,done=op
        if done is None:
            self.k.CancelIoEx(self.handle,C.byref(ov)); n=self.W.DWORD(); self.k.GetOverlappedResult(self.handle,C.byref(ov),C.byref(n),True)
        self.k.CloseHandle(ov.event)
    def read(self,ms=0):
        if self.pending is None: self.pending=self._begin()
        result=self._finish(self.pending,ms)
        if result is not None:
            self._dispose(self.pending); self.pending=None
        return result
    def write(self,p):
        op=self._begin(p)
        try:
            if self._finish(op,250) is None: raise TimeoutError('GALLEON write timeout')
        finally: self._dispose(op)
    def close(self):
        if self.handle is not None:
            try: self._dispose(self.pending)
            finally: self.pending=None; self.k.CloseHandle(self.handle); self.handle=None

class Galleon:
    name='GALLEON Direct'
    def __init__(self,s,transport=None):
        self.s=s; self.io=transport; self.guard=GalleonGuard(); self.session=0; self.owned=False; self.yielded=False; self.last=None; self.last_frame=-1e9; self.last_poll=0; self.message=''; self.opened=False
    def _quiet(self,ms=0):
        if self.io.read(ms) is not None:
            self.yielded=True; raise GalleonConflict('Another HID controller is active; close GalleonCore and Web Hub, then restart FTL')
    def exchange(self,cmd,payload=b''):
        if self.yielded: raise GalleonConflict('Lighting control yielded')
        p=galleon_report(0 if cmd==0x1b else self.session,cmd,payload); self.guard.check(p)
        self._quiet(); self.io.write(p); reply=self.io.read(300)
        if reply is None: raise TimeoutError('GALLEON reply timeout')
        if len(reply)==129 and reply[0]==0: reply=reply[1:]
        if len(reply)!=128 or reply[3]!=cmd:
            self.yielded=True; raise GalleonConflict('Unexpected HID reply; yielded to avoid interfering')
        if reply[1]!=0 or reply[4]!=0: raise RuntimeError('GALLEON rejected live command')
        self.guard.confirm(p); return reply
    def mode(self): return int.from_bytes(self.exchange(2,b'\x03')[5:9],'little')
    def set_mode(self,n):
        if n not in (1,2): raise ValueError('Invalid mode')
        self.exchange(1,bytes((3,0,n,0)))
    def connect(self):
        if self.io is None: self.io=GalleonHID()
        self.io.open(); self.opened=True
        # Observe the interface for 3 seconds before the first write.
        self._quiet(3000)
        reply=self.exchange(0x1b,b'\x01'+os.urandom(4)); self.session=reply[9]
        if not self.session: raise RuntimeError('No session ID returned')
        if self.mode()!=1:
            self.yielded=True; raise GalleonConflict('Keyboard is not in onboard mode; turn off competing lighting or replug it')
        self.owned=True  # even if the set acknowledgement is lost, attempt release
        self.set_mode(2)
        if self.mode()!=2: self.yielded=True; raise GalleonConflict('Keyboard did not grant host lighting control')
        self.exchange(0x0d,b'\0\x22\0'); self.last_poll=time.monotonic(); self.message='GALLEON 100 SD: live keys active (experimental)'
    def frame(self,s,m):
        now=time.monotonic()
        self._quiet()
        if now-self.last_poll>=1:
            if self.mode()!=2:
                self.yielded=True; raise GalleonConflict('Keyboard lighting ownership changed; yielded')
            self.last_poll=now
        if now-self.last_frame<0.05: return
        colors=[effect(s,m,_GALLEON_X.get(i,i/145)) for i in range(146)]
        if self.last==colors: return
        self.last_frame=now
        for p in galleon_frames(self.session,colors):
            self.guard.check(p); self._quiet(); self.io.write(p); reply=self.io.read(300)
            if reply is None: raise TimeoutError('GALLEON frame timeout')
            if len(reply)==129 and reply[0]==0: reply=reply[1:]
            if len(reply)!=128 or reply[3]!=p[4]:
                self.yielded=True; raise GalleonConflict('Unexpected frame reply; yielded')
            if reply[1]!=0 or reply[4]!=0: raise RuntimeError('GALLEON rejected RGB frame')
            self.guard.confirm(p)
        self.last=colors
    def close(self):
        if not self.opened: return
        try:
            if self.owned and not self.yielded and self.session:
                # No further RGB writes after failure. Best-effort unbind and release.
                for cmd,payload in ((5,b'\x01'),(1,b'\x03\0\x01\0')):
                    try: self.exchange(cmd,payload)
                    except Exception: pass
                if not self.yielded:
                    try:
                        if self.mode()!=1: self.message='Release not confirmed; unplug/replug keyboard'
                        else: self.message='Onboard lighting restored'
                    except Exception: self.message='Release not confirmed; unplug/replug keyboard'
        finally:
            if self.yielded: self.message='Control yielded; no release attempted over another controller'
            try: self.io.close()
            except Exception: self.message='HID cleanup failed; unplug/replug keyboard if needed'
            finally: self.opened=False; self.owned=False

BACKENDS={'razer':Razer,'corsair':Corsair,'openrgb':OpenRGB,'galleon':Galleon}

class Worker:
    def __init__(self,owner,key):
        self.owner=owner; self.key=key; self.stop=threading.Event(); self.thread=threading.Thread(target=self.run,name='ftl-rgb-'+key,daemon=True); self.thread.start()
    def status(self,text): self.owner.set_status(self.key,text)
    def run(self):
        backend=None; signature=None; retry=0.; latched=False
        try:
            while not self.stop.is_set():
                s,m,testing=self.owner.snapshot()
                wanted=s['active'] and s[self.key] and any(s[k] for k in KINDS) and (m['playing'] or testing)
                if self.key=='galleon': wanted=wanted and s['keyboard']
                sig=tuple(s[k] for k in (*KINDS,'corsair_dll','openrgb_port','restore','razer','corsair','openrgb','galleon'))
                if self.key=='galleon' and latched:
                    self.stop.wait(.15); continue
                if backend and (not wanted or sig!=signature):
                    backend.close(); released=backend.message; backend=None; retry=0
                    if self.key=='galleon' and ('not confirmed' in released or 'cleanup failed' in released or 'yielded' in released):
                        latched=True; self.status(released+' | Restart FTL to retry'); continue
                if not wanted:
                    self.status('Standby' if s['active'] and s[self.key] else 'Disabled'); self.stop.wait(.15); continue
                if not backend and time.monotonic()>=retry:
                    try:
                        backend=BACKENDS[self.key](s); backend.connect(); signature=sig; self.status(backend.message)
                        if self.stop.is_set(): break
                    except Exception as e:
                        if backend: backend.close()
                        backend=None; retry=time.monotonic()+3; self.status(str(e)); self.owner.log(self.key+': '+str(e))
                        if self.key=='galleon': latched=True; self.status(str(e)+' | Restart FTL to retry')
                if backend:
                    try:
                        if testing: m={**m,'playing':True,'accent':None,'pulse':.8,'line_age':.6,'line_progress':.6,'singing':True,'duration':100,'position':65,'track_age':.4}; s={**s,'effect':'ambient','palette':'custom'}
                        backend.frame(s,m); self.status(backend.message)
                    except Exception as e:
                        self.status(str(e)); backend.close(); release=backend.message; backend=None; retry=time.monotonic()+3; self.owner.log(self.key+': '+str(e))
                        if self.key=='galleon': latched=True; self.status(str(e)+' | '+release+' | Restart FTL to retry')
                self.stop.wait(1/s['fps'] if backend else .15)
        finally:
            if backend: backend.close()

class Controller:
    def __init__(self,api):
        self.api=api; self.music=Music(); self.lock=threading.RLock(); self.settings=config(api.get_settings()); self.status={k:'Disabled' for k in BACKENDS}; self.test_until=0.; self.hooks=[]; self.closed=False
        self.workers=[Worker(self,k) for k in BACKENDS]
        self.hook_overlay()
    def log(self,msg): self.api.log(msg)
    def set_status(self,k,v):
        with self.lock: self.status[k]=v
    def snapshot(self):
        with self.lock: return dict(self.settings),self.music.snapshot(),time.monotonic()<self.test_until
    def update(self,values):
        with self.lock: self.settings=config(values)
    def hook_overlay(self):
        try:
            from followthelyrics.overlay.window import Overlay
            for name in ('on_beat','on_cover'):
                original=getattr(Overlay,name); owner=self
                if name=='on_beat':
                    def wrapped(obj,strength,*a,_original=original,**kw):
                        result=_original(obj,strength,*a,**kw)
                        if not owner.closed: owner.music.beat(strength)
                        return result
                else:
                    def wrapped(obj,*a,_original=original,**kw):
                        result=_original(obj,*a,**kw)
                        if not owner.closed and a and a[0]==getattr(obj,'track_key',None) and getattr(obj,'accent',None): owner.music.set_accent(obj.accent[0])
                        return result
                setattr(Overlay,name,wrapped); self.hooks.append((Overlay,name,original,wrapped))
        except Exception as e: self.log('Beat/artwork hook unavailable; HUD fallback: '+str(e))
    def close(self):
        self.closed=True
        for obj,name,old,new in reversed(self.hooks):
            if getattr(obj,name,None) is new: setattr(obj,name,old)
        for w in self.workers: w.stop.set()
        for w in self.workers: w.thread.join(timeout=3)

_controller=None

def on_enable(api):
    global _controller
    if _controller: _controller.close()
    _controller=Controller(api)

def on_disable():
    global _controller
    if _controller: _controller.close(); _controller=None

def on_track(track):
    if _controller: _controller.music.set_track(track)

def on_lyrics(key,lines):
    if _controller: _controller.music.set_lyrics(key,lines)

def on_settings_changed(values):
    if _controller: _controller.update(values)

def on_hud_active(context):
    # Observe the existing HUD context without causing any extra rendering.
    if _controller and context.get('playing'):
        if context.get('accent') is not None: _controller.music.set_accent(context['accent'])
        _controller.music.observe_pulse(context.get('pulse',0))
    return False

def tab_widgets(ui):
    from PyQt6.QtCore import QTimer, Qt
    from PyQt6.QtWidgets import QLabel,QWidget,QHBoxLayout,QVBoxLayout,QFormLayout,QCheckBox,QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit,QPushButton,QFileDialog,QColorDialog
    from PyQt6.QtGui import QColor
    owner=_controller
    if owner is None: return []
    card=ui.Card(); box=QWidget(); lay=QVBoxLayout(box); lay.setContentsMargins(0,0,0,0)
    heading=QLabel('RGB Sync'); heading.setStyleSheet('font-size: 24px; font-weight: bold;'); lay.addWidget(heading)
    info=QLabel('Synchronize supported keyboards, mice and mousepads. Hardware integrations are EXPERIMENTAL.'); info.setWordWrap(True); lay.addWidget(info)
    warning=QLabel('GALLEON: close GalleonCore, Web Hub and other RGB controllers first. Direct mode can leave keys frozen if FTL crashes; unplug/replug to recover. Windows only.'); warning.setWordWrap(True); lay.addWidget(warning)
    settings=owner.api.get_settings(); settings={**DEFAULTS,**settings}; fields={}
    form=QFormLayout(); lay.addLayout(form)
    for k,label in [('active','Enable hardware lighting'),('razer','Razer Chroma'),('corsair','Corsair iCUE (EXPERIMENTAL)'),('openrgb','OpenRGB (EXPERIMENTAL)'),('galleon','Corsair GALLEON Direct (EXPERIMENTAL)'),('keyboard','Keyboards'),('mouse','Mice'),('mousepad','Mousepads'),('restore','Restore OpenRGB LED colours when released')]:
        w=QCheckBox(); w.setChecked(settings[k]); form.addRow(label,w); fields[k]=w
    combo=QComboBox()
    for k,v in MODES.items(): combo.addItem(v,k)
    combo.setCurrentIndex(max(0,combo.findData(settings['effect']))); form.addRow('Effect',combo); fields['effect']=combo
    p=QComboBox(); p.addItem('Album / FTL accent','album'); p.addItem('Custom colours','custom'); p.setCurrentIndex(max(0,p.findData(settings['palette']))); form.addRow('Palette',p); fields['palette']=p
    for k,label in [('color','Primary colour'),('secondary','Secondary colour')]:
        row=QWidget(); h=QHBoxLayout(row); h.setContentsMargins(0,0,0,0); w=QLineEdit(settings[k]); b=QPushButton('Choose'); h.addWidget(w); h.addWidget(b)
        def pick(_checked=False,w=w):
            c=QColorDialog.getColor(QColor(w.text()),box)
            if c.isValid(): w.setText(c.name())
        b.clicked.connect(pick); form.addRow(label,row); fields[k]=w
    for k,label,lo,hi in [('brightness','Brightness (%)',1,100),('fps','Updates / second',5,30),('openrgb_port','OpenRGB local port',1,65535)]:
        w=QSpinBox(); w.setRange(lo,hi); w.setValue(int(number(settings[k],float(DEFAULTS[k]),lo,hi))); form.addRow(label,w); fields[k]=w
    sp=QDoubleSpinBox(); sp.setRange(.25,3); sp.setSingleStep(.25); sp.setValue(number(settings['speed'],1,.25,3)); form.addRow('Animation speed',sp); fields['speed']=sp
    row=QWidget(); h=QHBoxLayout(row); h.setContentsMargins(0,0,0,0); dll=QLineEdit(settings['corsair_dll']); browse=QPushButton('Browse'); h.addWidget(dll); h.addWidget(browse); fields['corsair_dll']=dll; form.addRow('Official iCUE SDK DLL',row)
    def choose():
        name,_=QFileDialog.getOpenFileName(box,'Select official iCUE SDK DLL','','DLL (*.dll)')
        if name: dll.setText(name)
    browse.clicked.connect(choose)
    status=QLabel(); status.setWordWrap(True); status.setTextFormat(Qt.TextFormat.PlainText); lay.addWidget(status)
    preview=QHBoxLayout(); swatches=[]
    for _ in range(16):
        sw=QLabel(); sw.setMinimumHeight(28); preview.addWidget(sw); swatches.append(sw)
    lay.addLayout(preview)
    msg=QLabel(); msg.setWordWrap(True); lay.addWidget(msg)
    def save():
        try:
            values={}
            for k,w in fields.items():
                values[k]=w.isChecked() if isinstance(w,QCheckBox) else w.currentData() if isinstance(w,QComboBox) else w.text() if isinstance(w,QLineEdit) else str(w.value())
            for k in ('color','secondary'):
                if not re.fullmatch(r'#[0-9a-fA-F]{6}',values[k]): raise ValueError('Colours must use #RRGGBB')
            owner.api._manager.set_settings(owner.api.addon_id,values); msg.setText('Settings saved.')
        except Exception as e: msg.setText(str(e))
    actions=QHBoxLayout(); save_btn=QPushButton('Apply settings'); test_btn=QPushButton('Test lighting (5 sec)'); stop_btn=QPushButton('Stop test'); actions.addWidget(save_btn); actions.addWidget(test_btn); actions.addWidget(stop_btn); lay.addLayout(actions)
    save_btn.clicked.connect(save)
    def test():
        with owner.lock:
            if not owner.settings['active']: msg.setText('Enable hardware lighting and apply settings first.'); return
            owner.test_until=time.monotonic()+5
        msg.setText('Testing ambient colours for five seconds.')
    def stop():
        with owner.lock: owner.test_until=0
        msg.setText('Test stopped.')
    test_btn.clicked.connect(test); stop_btn.clicked.connect(stop)
    def refresh():
        if owner.closed: timer.stop(); return
        s,m,testing=owner.snapshot()
        with owner.lock: values=dict(owner.status)
        status.setText('\n'.join(f'{k.capitalize()}: {v}' for k,v in values.items()))
        if not m['playing']: m={**m,'playing':True,'position':40,'duration':100,'pulse':.4,'line_age':.4,'line_progress':.6,'singing':True,'has_lyrics':True,'track_age':.5}
        for sw,c in zip(swatches,sample(s,m,len(swatches))): sw.setStyleSheet('background: #%02x%02x%02x; border-radius: 3px;'%c)
    timer=QTimer(box); timer.timeout.connect(refresh); timer.start(200); refresh()
    card.add(box); return [card]
