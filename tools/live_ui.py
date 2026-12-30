"""The whole app with its real sampler on a hidden desktop, 9 seconds, then a normal close."""
import ctypes as C, os, sys, tempfile, time, shutil, threading
u=C.WinDLL("user32",use_last_error=True); u.CreateDesktopW.restype=C.c_void_p
hd=u.CreateDesktopW("HeadroomLive",None,None,0,0x10000000,None); assert u.SetThreadDesktop(C.c_void_p(hd))
HERE=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,HERE); from app import ui
errs=[]; d=tempfile.mkdtemp(); a=ui.App(d); a.root.report_callback_exception=lambda *e: errs.append(e)
t0=time.process_time(); w0=time.monotonic()
a.root.after(9000,a.quit); a.run()
print("closed after",round(time.monotonic()-w0,1),"s; cpu",round((time.process_time()-t0)/(time.monotonic()-w0)*100/(os.cpu_count() or 1),2),"% of the PC; errors",errs,"| error text:",repr(a.error))
print(a.tracker.view["mode"],a.tracker.view["check"]["title"],len(a.tracker.idle),"samples; threads left",[t.name for t in threading.enumerate()]); shutil.rmtree(d)
