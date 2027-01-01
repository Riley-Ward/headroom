"""Read installed memory sticks from Windows' SMBIOS table (Type 16 and Type 17).

Read-only and without admin rights. Only numeric layout fields are read: the
string table and every identifying field (manufacturer, serial number, asset
tag, part number, firmware version, module IDs) are skipped completely.
"""
import ctypes as C
import ctypes.wintypes as W
import struct

from .pc import winapi

_RSMB = int.from_bytes(b"RSMB", "big")
_MAX_TABLE = 1 << 20

_SYSTEM_MEMORY = 3
_SOLDERED_FORMS = {0x05, 0x0A, 0x0B, 0x10}            # Chip, TSOP, Row of chips, Die
_REMOVABLE_FORMS = {0x09, 0x0D, 0x11, 0x12, 0x13}     # DIMM, SODIMM, CAMM, CUDIMM, CSODIMM
_SOLDERED_TYPES = {0x1B, 0x1C, 0x1D, 0x1E, 0x20, 0x21, 0x23, 0x24}
_SLOTTED_TYPES = {"DDR", "DDR2", "DDR3", "DDR4", "DDR5"}

TYPES = {
    0x03: "DRAM",
    0x0F: "SDRAM",
    0x12: "DDR",
    0x13: "DDR2",
    0x14: "DDR2 FB-DIMM",
    0x18: "DDR3",
    0x1A: "DDR4",
    0x1B: "LPDDR",
    0x1C: "LPDDR2",
    0x1D: "LPDDR3",
    0x1E: "LPDDR4",
    0x1F: "Logical NVDIMM",
    0x20: "HBM",
    0x21: "HBM2",
    0x22: "DDR5",
    0x23: "LPDDR5",
    0x24: "HBM3",
    0x25: "MRDIMM",
}

_kernel32 = getattr(winapi, "kernel32", None)           # not on Linux
try:
    _kernel32.GetSystemFirmwareTable.argtypes = [W.DWORD, W.DWORD, C.c_void_p, W.DWORD]
    _kernel32.GetSystemFirmwareTable.restype = W.UINT
except AttributeError:
    pass


def _raw():
    """Raw bytes from GetSystemFirmwareTable('RSMB'), or b'' if unavailable."""
    try:
        fn = _kernel32.GetSystemFirmwareTable
        need = fn(_RSMB, 0, None, 0)
        if not 8 <= need <= _MAX_TABLE:
            return b""
        buf = C.create_string_buffer(need)
        got = fn(_RSMB, 0, buf, need)
        if not 8 <= got <= need:
            return b""
        return buf.raw[:got]
    except (AttributeError, OSError):
        return b""


def _walk(table):
    """([(type, body), ...], damaged) for the SMBIOS table after its 8-byte RSMB header."""
    if not isinstance(table, (bytes, bytearray, memoryview)) or len(table) < 8:
        return [], True
    raw = bytes(table)
    table_len = struct.unpack_from("<I", raw, 4)[0]
    if table_len == 0:
        return [], True
    end = min(len(raw), 8 + table_len)
    damaged = 8 + table_len > len(raw)
    out, off = [], 8
    while off < end:
        if off + 4 > end:
            damaged = True
            break
        kind, length = raw[off], raw[off + 1]
        if length < 4 or off + length > end:
            damaged = True
            break
        body = raw[off:off + length]
        if kind == 127:
            break
        out.append((kind, body))
        # Skip the unformatted string section by finding its double-null terminator only.
        j = off + length
        while j + 1 < end and (raw[j] or raw[j + 1]):
            j += 1
        if j + 1 >= end:
            damaged = True
            break
        off = j + 2
    return out, damaged


def _speed(body, off, ext_off):
    if len(body) < off + 2:
        return None
    val = struct.unpack_from("<H", body, off)[0]
    if val == 0xFFFF:
        if len(body) >= ext_off + 4:
            ext = struct.unpack_from("<I", body, ext_off)[0] & 0x7FFFFFFF
            return ext or None
        return None
    return val or None


def _size_gb(body):
    """(present, gb, uncertain) for a Type 17 body with len >= 14."""
    raw_size = struct.unpack_from("<H", body, 12)[0]
    if raw_size == 0:
        return False, None, False
    if raw_size == 0xFFFF:
        return False, None, True
    if raw_size == 0x7FFF:
        if len(body) >= 32:
            mb = struct.unpack_from("<I", body, 28)[0] & 0x7FFFFFFF
            if mb:
                return True, mb / 1024, False
        return True, None, True
    if raw_size & 0x8000:
        kb = raw_size & 0x7FFF
        if kb == 0:
            return False, None, True
        return True, kb / 1048576, False
    return True, raw_size / 1024, False


def _soldered(form, mem_code):
    if form in _SOLDERED_FORMS:
        return True
    if form == 0x11:                                  # CAMM/LPCAMM2 is removable even with LPDDR5
        return False
    if mem_code in _SOLDERED_TYPES:
        return True
    if form in _REMOVABLE_FORMS:
        return False
    return None


def _device(body):
    """(present, stick_or_None, uncertain) for a Type 17 body with len >= 14."""
    present, gb, uncertain = _size_gb(body)
    if not present:
        return False, None, uncertain
    raw_w = struct.unpack_from("<H", body, 10)[0]
    width = None if raw_w in (0, 0xFFFF) else raw_w
    form = body[14] if len(body) >= 15 else None
    mem_code = body[18] if len(body) >= 19 else None
    return True, {
        "gb": gb,
        "soldered": _soldered(form, mem_code),
        "type": TYPES.get(mem_code, ""),
        "rated": _speed(body, 21, 84),
        "runs": _speed(body, 32, 88),
        "width": width,
    }, uncertain


def layout(table):
    """(sticks, slots) from a raw RSMB table; never raises. `slots` is None when uncertain."""
    try:
        items, damaged = _walk(table)
    except (TypeError, ValueError, struct.error):
        return [], None
    if not items:
        return [], None

    system_arrays = {}                                # handle -> declared slot count (or None)
    other_arrays = set()
    uncertain = damaged

    for kind, body in items:
        if kind != 16:
            continue
        handle = struct.unpack_from("<H", body, 2)[0]
        if handle in system_arrays or handle in other_arrays:
            uncertain = True
            continue
        if len(body) < 6:
            other_arrays.add(handle)
            uncertain = True
            continue
        if body[5] != _SYSTEM_MEMORY:
            other_arrays.add(handle)
            continue
        ndev = struct.unpack_from("<H", body, 13)[0] if len(body) >= 15 else None
        if ndev in (None, 0, 0xFFFF):
            system_arrays[handle] = None
            uncertain = True
        else:
            system_arrays[handle] = ndev

    arrays_seen = bool(system_arrays or other_arrays)
    if arrays_seen and not system_arrays:
        return [], None

    sticks, seen = [], {}
    for kind, body in items:
        if kind != 17:
            continue
        if len(body) < 14:
            if len(body) < 6 or not arrays_seen or struct.unpack_from("<H", body, 4)[0] in system_arrays:
                uncertain = True
            continue
        array_handle = struct.unpack_from("<H", body, 4)[0]
        if array_handle in other_arrays:
            continue
        if arrays_seen and array_handle not in system_arrays:
            uncertain = True                          # it belongs to nothing that is listed, so it may well be the PC's memory
            continue
        seen[array_handle] = seen.get(array_handle, 0) + 1
        present, stick, bad = _device(body)
        if bad:
            uncertain = True
        if present:
            sticks.append(stick)

    if not arrays_seen or uncertain:
        return sticks, None
    for handle, count in seen.items():
        declared = system_arrays.get(handle)
        if declared is None or count > declared:
            return sticks, None
    return sticks, sum(system_arrays.values())


def parse(table):
    """[{"gb", "soldered", "type", "rated", "runs", "width"}, ...] for the memory that is in place."""
    return layout(table)[0]


def read():
    """The memory in place in this PC, as parse() gives it; [] if the system tells nothing."""
    return read_layout()[0]


def read_layout():
    """layout() of this PC's own table; ([], None) if the system tells nothing."""
    return winapi.memory_sticks() if winapi.LINUX else layout(_raw())


def summary(sticks, slots, seen=0):
    """{"sticks", "slots", "gb", "soldered", "alone"}, or None if it isn't certain.
    `seen` is how many bytes Windows has: more than the sticks hold means that the table leaves some of the memory out."""
    if not sticks or not isinstance(slots, int) or isinstance(slots, bool):
        return None
    if slots < len(sticks):
        return None
    if any(s.get("gb") is None or s["gb"] <= 0 for s in sticks):
        return None
    if seen > sum(s["gb"] for s in sticks) * 2 ** 30:
        return None
    states = {s.get("soldered") for s in sticks}
    if states == {True}:
        soldered = True
    elif states == {False}:
        soldered = False
    elif {True, False} <= states:
        soldered = "mixed"
    else:
        soldered = None
    one = sticks[0] if len(sticks) == 1 else None
    alone = bool(
        one is not None
        and slots >= 2
        and one.get("soldered") is False
        and one.get("type") in _SLOTTED_TYPES
        and one.get("width") == 64
    )
    return {
        "sticks": len(sticks),
        "slots": slots,
        "gb": sum(s["gb"] for s in sticks),
        "soldered": soldered,
        "alone": alone,
    }
