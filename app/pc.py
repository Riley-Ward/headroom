"""The part that reads this PC: winapi.py on Windows, linux.py on Linux.

Both have the same functions, which answer in the same units, so the rest of Headroom needn't know which one it has.
It's called winapi either way, because that's the older one."""
import sys

if sys.platform == "win32":
    from . import winapi                                # noqa: F401
else:
    from . import linux as winapi                       # noqa: F401
