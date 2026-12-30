"""Draws Headroom's window with made-up samples on a hidden desktop and saves pictures of it."""
import ctypes as C, sys, os, tempfile, random, struct, zlib
u=C.WinDLL("user32",use_last_error=True); u.CreateDesktopW.restype=C.c_void_p
hd=u.CreateDesktopW("HeadroomShot",None,None,0,0x10000000,None); assert hd and u.SetThreadDesktop(C.c_void_p(hd)), C.get_last_error()
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE); out=sys.argv[1]
from tests.fake import *; from tests.test_ghelper import MODES; from app import ui, session
g=C.WinDLL("gdi32"); u.GetWindowDC.restype=C.c_void_p; g.CreateCompatibleDC.restype=C.c_void_p; g.CreateCompatibleBitmap.restype=C.c_void_p
def shot(root,name):
    for _ in range(8): root.update()
    root.update_idletasks()
    h=C.c_void_p(int(root.wm_frame(),16)); r=(C.c_long*4)(); u.GetWindowRect(h,r); w,ht=r[2]-r[0],r[3]-r[1]
    dc=C.c_void_p(u.GetWindowDC(h)); m=C.c_void_p(g.CreateCompatibleDC(dc)); b=C.c_void_p(g.CreateCompatibleBitmap(dc,w,ht)); g.SelectObject(m,b)
    u.PrintWindow(h,m,0)
    bi=struct.pack("<IiiHHIIiiII",40,w,-ht,1,32,0,0,0,0,0,0)+bytes(16); px=C.create_string_buffer(w*ht*4); g.GetDIBits(m,b,0,ht,px,bi,0)
    raw=px.raw; rows=[]
    for y in range(ht):
        l=bytearray(raw[y*w*4:(y+1)*w*4]); rgb=bytearray(w*3); rgb[0::3]=l[2::4]; rgb[1::3]=l[1::4]; rgb[2::3]=l[0::4]; rows.append(b"\0"+bytes(rgb))
    ch=lambda t,d: struct.pack(">I",len(d))+t+d+struct.pack(">I",zlib.crc32(t+d))
    with open(os.path.join(out,name),"wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n"+ch(b"IHDR",struct.pack(">IIBBBBB",w,ht,8,2,0,0,0))+ch(b"IDAT",zlib.compress(b"".join(rows)))+ch(b"IEND",b""))
    g.DeleteObject(b); g.DeleteDC(m); u.ReleaseDC(h,dc)
    print(name,w,ht)
random.seed(4); d=tempfile.mkdtemp(); a=ui.App(d,start=False); a.root.iconbitmap(os.path.join(HERE,"headroom.ico"))  # no sampler: samples are fed by hand
F=dict(FACTS,refresh=(2560,1440,240,360),ghelper=MODES); T=a.tracker; B=dict(mode="Balanced",boost=0,cpu_top=2650)
def feed(ss):
    for s in ss: T.add(s,F)
feed(run(30,0,game=False,**B,cpu=31.0,gpu=22,vram=6.2e9,apps=[app("HandBrake",cpu=3.8),app("brave",cpu=.4,gpu=18,vram=2.1e9,ram=5e9),app("OneDrive",cpu=.3)])); a.tick(); shot(a.root,"pre.png"); a.show("programs"); shot(a.root,"programs.png"); a.show("now")
feed(run(150,30,mode="Turbo",gpu_w=lambda i:118+random.uniform(-6,9),held={"power":.95},gpu_c=lambda i:60+i/8,cpu_c=lambda i:70+i/9,g=lambda i:{"name":"Overwatch","fps":210+random.uniform(-20,20)})); a.tick(); shot(a.root,"power.png")
feed(run(140,180,**B,gpu=lambda i:60+random.randint(-6,6),gpu_w=74.0,cpu=44.0,cpu_w=55.0,apps=[app("MsMpEng",cpu=2.4)],g=lambda i:{"name":"Overwatch","thread":.97,"fps":(60 if 60<i<65 else 160)+random.uniform(-15,15)})); a.tick(); shot(a.root,"cpu.png"); a.below="also"; a.later(); shot(a.root,"also.png"); a.below="recent"; a.metric=1; a.config.d["theme"]="light"; a.tick(); shot(a.root,"light.png")
a.root.geometry("600x760"); shot(a.root,"narrow.png"); a.root.geometry("1060x760"); a.config.d["theme"]="dark"; a.show("settings"); a.tick(); shot(a.root,"settings.png"); a.show("hardware"); shot(a.root,"hardware.png")
feed(run(4,320,game=False)); a.tick(); shot(a.root,"reports.png")
import shutil; r=session.sessions(a.records)[0]; shutil.copy(r["report"],os.path.join(out,"report.html")); a.tracker.close(); a.root.destroy(); shutil.rmtree(d)
