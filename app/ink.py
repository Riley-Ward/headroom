"""Smooth lines for the window's chart. Tk draws slanted lines jagged, so GDI+, a part of Windows, draws them into a picture."""
import ctypes as C

from .winapi import system

_g = system("gdiplus")
_RGB24, _PIXEL, _SMOOTH, _HALF, _ROUND = 0x21808, 2, 4, 4, 2


class _Start(C.Structure):
    _fields_ = [("version", C.c_uint32), ("debug", C.c_void_p), ("no_thread", C.c_int), ("no_codecs", C.c_int)]


class _Point(C.Structure):
    _fields_ = [("x", C.c_float), ("y", C.c_float)]


_P, _F, _I, _U = C.c_void_p, C.c_float, C.c_int, C.c_uint32
for _name, _args in {
        "GdiplusStartup": (_P, _P, _P), "GdipCreateBitmapFromScan0": (_I, _I, _I, _I, _P, _P), "GdipGetImageGraphicsContext": (_P, _P),
        "GdipSetSmoothingMode": (_P, _I), "GdipSetPixelOffsetMode": (_P, _I), "GdipGraphicsClear": (_P, _U),
        "GdipCreatePen1": (_U, _F, _I, _P), "GdipSetPenLineJoin": (_P, _I), "GdipSetPenDashArray": (_P, _P, _I),
        "GdipDrawLines": (_P, _P, _P, _I), "GdipDeletePen": (_P,), "GdipDeleteGraphics": (_P,), "GdipDisposeImage": (_P,)}.items():
    getattr(_g, _name).argtypes = _args
_token = C.c_size_t()
_g.GdiplusStartup(C.byref(_token), C.byref(_Start(1)), None)      # if this fails, so does every picture


def _color(hexa):
    """GDI+ stores blue first and Tk wants red first, so the two are swapped here instead of in every pixel."""
    r, g, b = (int(hexa[i:i + 2], 16) for i in (1, 3, 5))
    return 0xFF000000 | b << 16 | g << 8 | r


def picture(w, h, ground, lines):
    """(width, PPM bytes for tk.PhotoImage). lines: [(colour, width, dash or None, [(x, y), …]), …], drawn in this order."""
    w = max(4, w // 4 * 4)                              # rows of whole 4 bytes, so the picture has no padding
    h = max(1, h)
    pixels = C.create_string_buffer(w * h * 3)
    image, area = C.c_void_p(), C.c_void_p()
    if _g.GdipCreateBitmapFromScan0(w, h, w * 3, _RGB24, pixels, C.byref(image)):
        raise OSError("GDI+ made no picture")
    try:
        _g.GdipGetImageGraphicsContext(image, C.byref(area))
        _g.GdipSetSmoothingMode(area, _SMOOTH)
        _g.GdipSetPixelOffsetMode(area, _HALF)
        _g.GdipGraphicsClear(area, _color(ground))
        for color, width, dash, points in lines:
            if len(points) < 2:
                continue
            pen = C.c_void_p()
            _g.GdipCreatePen1(_color(color), width, _PIXEL, C.byref(pen))
            _g.GdipSetPenLineJoin(pen, _ROUND)
            if dash:
                _g.GdipSetPenDashArray(pen, (C.c_float * len(dash))(*(d / width for d in dash)), len(dash))
            _g.GdipDrawLines(area, pen, (_Point * len(points))(*points), len(points))
            _g.GdipDeletePen(pen)
    finally:
        _g.GdipDeleteGraphics(area)
        _g.GdipDisposeImage(image)
    return w, b"P6 %d %d 255\n" % (w, h) + pixels.raw
