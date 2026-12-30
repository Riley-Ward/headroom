"""Made-up samples in the sampler's format, for tests and for looking at the window."""
import random

FACTS = {"refresh": (2560, 1440, 360, 360), "gpu_name": "RTX 5080 Laptop GPU", "gpu_max_w": 130.0, "ghelper": None,
         "gpu_max_mhz": 3090, "power_mode": "Balanced", "memory_integrity": True, "background_recording": False,
         "cpu_name": "Intel(R) Core(TM) Ultra 9 285H", "cores": 16, "display": "D", "display_card": "x"}


def app(name, cpu=0.0, gpu=0.0, vram=0, ram=0, io=0):
    return {"name": name, "cpu": cpu, "gpu": gpu, "vram": int(vram), "ram": int(ram), "io": int(io), "n": 1}


def sample(t, game=True, **kw):
    s = {"t": 1.79e9 + t, "dt": 1.0, "cores": 16, "apps": [], "own_cpu": 0.01, "cpu": 6.0, "cpu_w": 12.0, "cpu_c": 55.0,
         "zone_reason": 0, "zone_passive": 100, "cpu_mhz": 2900, "cpu_perf": 100, "cpu_limit": 100, "cpu_flags": 0,
         "dpc": 0.4, "gpu": 2, "gpu_w": 20.0, "gpu_lim": 130.0, "gpu_c": 45, "gpu_mhz": 800, "vram": 2_500_000_000,
         "vram_total": 17_094_934_528, "reasons": 0, "held": {"power": 0.0, "swtherm": 0.0, "hwtherm": 0.0, "brake": 0.0},
         "ram_total": 33_752_915_968, "ram_free": 19_000_000_000, "commit": 60.0, "ac": True, "batt": 82, "saver": False,
         "gpu_target": 87, "mode": None, "eco": False, "cpu_lim": None, "cpu_burst": None, "gpu_cap": None, "boost": 2, "cpu_top": 4800, "cpu_base": 2900,
         "batt_w": 0.0, "pages_in": 10, "disk": 2.0, "disk_ms": 0.5, "disk_bps": 1e6, "game": None}
    if game:
        s.update(gpu=97, gpu_w=100.0, gpu_c=70, gpu_mhz=2400, cpu=30.0, cpu_w=35.0, cpu_c=75.0, vram=9_000_000_000)
        s["game"] = {"pid": 4242, "exe": "Game.exe", "name": "Test Game", "fg": True, "covers": True, "cpu": 4.0, "gpu": 95.0,
                     "igpu": 0.0, "vram": 7_000_000_000, "shared": 200_000_000, "ram": 6_000_000_000, "thread": 0.6,
                     "fps": 110 + random.uniform(-9, 9)}
    g = kw.pop("g", None)
    h = kw.pop("held", None)
    s.update(kw)
    if h:
        s["held"].update(h)
    if g and s["game"]:
        s["game"].update(g)
    return s


def run(n=25, start=100, **kw):
    """n seconds; a callable value is asked anew for every second."""
    out = []
    for i in range(n):
        now = {k: (v(i) if callable(v) else v) for k, v in kw.items()}
        out.append(sample(start + i, **now))
    return out
