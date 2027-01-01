"""Tests for SMBIOS memory stick parsing and single-stick detection."""
import struct
import unittest

from app import sticks


def _strings(items=()):
    if not items:
        return b"\x00\x00"
    return b"".join(s.encode("ascii") + b"\x00" for s in items) + b"\x00"


def _rsmb(body, major=3, minor=8, table_len=None):
    if table_len is None:
        table_len = len(body)
    return struct.pack("<BBBBI", 0, major, minor, 0, table_len) + body


def _end():
    return struct.pack("<BBH", 127, 4, 0xFFFF) + b"\x00\x00"


def _type16(handle=1, use=3, slots=2, length=23):
    buf = bytearray(length)
    struct.pack_into("<BBH", buf, 0, 16, length, handle)
    if length >= 6:
        buf[4] = 3                                    # system board
        buf[5] = use
    if length >= 15:
        struct.pack_into("<H", buf, 13, slots)
    return bytes(buf) + _strings()


def _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x22, width=64,
            rated=5600, runs=5600, ext_size=0, ext_speed=0, ext_runs=0,
            length=92, strings=()):
    buf = bytearray(length)
    struct.pack_into("<BBH", buf, 0, 17, length, handle)
    if length >= 6:
        struct.pack_into("<H", buf, 4, array)
    if length >= 12:
        struct.pack_into("<HH", buf, 8, width, width)
    if length >= 14:
        struct.pack_into("<H", buf, 12, size)
    if length >= 15:
        buf[14] = form
    if length >= 19:
        buf[18] = mem_type
    if length >= 23:
        struct.pack_into("<H", buf, 21, rated)
    if length >= 27 and len(strings) >= 3:
        buf[24] = 1                                   # serial string index
        buf[25] = 2                                   # asset tag string index
        buf[26] = 3                                   # part number string index
    if length >= 32:
        struct.pack_into("<I", buf, 28, ext_size)
    if length >= 34:
        struct.pack_into("<H", buf, 32, runs)
    if length >= 88:
        struct.pack_into("<I", buf, 84, ext_speed)
    if length >= 92:
        struct.pack_into("<I", buf, 88, ext_runs)
    return bytes(buf) + _strings(strings)


class Sticks(unittest.TestCase):
    def test_one_sodimm_of_two_slots(self):
        table = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x22, width=64,
                      rated=5600, runs=4800, strings=("SECRET-SERIAL", "SECRET-ASSET", "SECRET-PART"))
            + _type17(handle=3, array=1, size=0, form=0x02, mem_type=0x02, width=0xFFFF, rated=0, runs=0)
            + _end()
        )
        found, slots = sticks.layout(table)
        self.assertEqual(slots, 2)
        self.assertEqual(found, [{"gb": 16.0, "soldered": False, "type": "DDR5",
                                  "rated": 5600, "runs": 4800, "width": 64}])
        self.assertEqual(found, sticks.parse(table))
        self.assertEqual(sticks.summary(found, slots), {
            "sticks": 1, "slots": 2, "gb": 16.0, "soldered": False, "alone": True,
        })
        text = repr(found) + repr(sticks.summary(found, slots))
        for secret in ("SECRET-SERIAL", "SECRET-ASSET", "SECRET-PART"):
            self.assertNotIn(secret, text)

    def test_two_sticks(self):
        table = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x1A, width=64, rated=3200, runs=3200)
            + _type17(handle=3, array=1, size=16384, form=0x0D, mem_type=0x1A, width=64, rated=3200, runs=3200)
            + _end()
        )
        found, slots = sticks.layout(table)
        self.assertEqual(len(found), 2)
        self.assertEqual(sticks.summary(found, slots), {
            "sticks": 2, "slots": 2, "gb": 32.0, "soldered": False, "alone": False,
        })

    def test_soldered_only(self):
        # As a real laptop tells it: 8x 4096 MB Row of chips, LPDDR5 (35), 7500/7467, 16-bit.
        devs = b"".join(
            _type17(handle=19 + i, array=18, size=4096, form=11, mem_type=35, width=16, rated=7500, runs=7467)
            for i in range(8)
        )
        table = _rsmb(_type16(handle=18, slots=8) + devs + _end())
        found, slots = sticks.layout(table)
        self.assertEqual(len(found), 8)
        self.assertEqual(found[0], {"gb": 4.0, "soldered": True, "type": "LPDDR5",
                                    "rated": 7500, "runs": 7467, "width": 16})
        self.assertEqual(sticks.summary(found, slots), {
            "sticks": 8, "slots": 8, "gb": 32.0, "soldered": True, "alone": False,
        })

    def test_soldered_plus_one_stick(self):
        table = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=8192, form=0x0B, mem_type=0x1A, width=64, rated=3200, runs=3200)
            + _type17(handle=3, array=1, size=8192, form=0x0D, mem_type=0x1A, width=64, rated=3200, runs=3200)
            + _end()
        )
        found, slots = sticks.layout(table)
        self.assertEqual([s["soldered"] for s in found], [True, False])
        self.assertEqual(sticks.summary(found, slots), {
            "sticks": 2, "slots": 2, "gb": 16.0, "soldered": "mixed", "alone": False,
        })

    def test_soldered_mislabeled_as_sodimm_and_camm(self):
        lpddr_sodimm = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x23, width=64, rated=6400, runs=6400)
            + _type17(handle=3, array=1, size=0, form=0x02, mem_type=0x02, width=0xFFFF, rated=0, runs=0)
            + _end()
        )
        found, slots = sticks.layout(lpddr_sodimm)
        self.assertTrue(found[0]["soldered"])
        self.assertFalse(sticks.summary(found, slots)["alone"])

        camm = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=0x7FFF, ext_size=32768, form=0x11, mem_type=0x23, width=128, rated=7500, runs=7500)
            + _type17(handle=3, array=1, size=0, form=0x02, mem_type=0x02, width=0xFFFF, rated=0, runs=0)
            + _end()
        )
        found, slots = sticks.layout(camm)
        self.assertFalse(found[0]["soldered"])
        self.assertFalse(sticks.summary(found, slots)["alone"])

        unknown_width = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=8192, form=0x0D, mem_type=0x1A, width=0xFFFF, rated=3200, runs=3200)
            + _type17(handle=3, array=1, size=0, form=0x02, mem_type=0x02, width=0xFFFF, rated=0, runs=0)
            + _end()
        )
        found, slots = sticks.layout(unknown_width)
        self.assertFalse(sticks.summary(found, slots)["alone"])

        one_slot = _rsmb(
            _type16(handle=1, slots=1)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x22, width=64, rated=5600, runs=5600)
            + _end()
        )
        found, slots = sticks.layout(one_slot)
        self.assertFalse(sticks.summary(found, slots)["alone"])

    def test_skips_non_system_array(self):
        table = _rsmb(
            _type16(handle=1, use=3, slots=2)
            + _type16(handle=2, use=4, slots=1)          # video memory
            + _type17(handle=3, array=1, size=8192, form=0x0D, mem_type=0x1A, width=64, rated=3200, runs=3200)
            + _type17(handle=4, array=1, size=0, form=0x02, mem_type=0x02, width=0xFFFF, rated=0, runs=0)
            + _type17(handle=5, array=2, size=8192, form=0x0B, mem_type=0x22, width=64, rated=6400, runs=6400)
            + _end()
        )
        found, slots = sticks.layout(table)
        self.assertEqual(len(found), 1)
        self.assertEqual(slots, 2)
        self.assertTrue(sticks.summary(found, slots)["alone"])

        only_other = _rsmb(
            _type16(handle=2, use=5, slots=1)
            + _type17(handle=5, array=2, size=1024, form=0x05, mem_type=0x09, width=8, rated=0, runs=0)
            + _end()
        )
        self.assertEqual(sticks.layout(only_other), ([], None))

    def test_extended_size_kb_size_and_extended_speeds(self):
        table = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=0x7FFF, ext_size=65536, form=0x09, mem_type=0x22,
                      width=64, rated=0xFFFF, runs=0xFFFF, ext_speed=72000, ext_runs=68000)
            + _type17(handle=3, array=1, size=0x8000 | 512, form=0x0D, mem_type=0x18, width=64, rated=1600, runs=1600)
            + _end()
        )
        found, slots = sticks.layout(table)
        self.assertEqual(found[0]["gb"], 64.0)
        self.assertEqual(found[0]["rated"], 72000)
        self.assertEqual(found[0]["runs"], 68000)
        self.assertEqual(found[1]["gb"], 512 / 1048576)
        self.assertEqual(slots, 2)
        self.assertFalse(sticks.summary(found, slots)["alone"])

        unknown_slot = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x22, width=64, rated=5600, runs=5600)
            + _type17(handle=3, array=1, size=0xFFFF, form=0x0D, mem_type=0x22, width=64, rated=0, runs=0)
            + _end()
        )
        found, slots = sticks.layout(unknown_slot)
        self.assertEqual(len(found), 1)
        self.assertIsNone(slots)
        self.assertIsNone(sticks.summary(found, slots))

        zero_ext = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=0x7FFF, ext_size=0, form=0x0D, mem_type=0x22, width=64,
                      rated=0xFFFF, runs=0xFFFF, length=40)
            + _end()
        )
        found, slots = sticks.layout(zero_ext)
        self.assertEqual(found, [{"gb": None, "soldered": False, "type": "DDR5",
                                  "rated": None, "runs": None, "width": 64}])
        self.assertIsNone(slots)
        self.assertIsNone(sticks.summary(found, slots))

        zero_kb = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x22, width=64)
            + _type17(handle=3, array=1, size=0x8000, form=0x0D, mem_type=0x22, width=64)
            + _end()
        )
        found, slots = sticks.layout(zero_kb)
        self.assertEqual(len(found), 1)
        self.assertIsNone(slots)

    def test_order_and_trailing_bytes_after_end(self):
        table = _rsmb(
            _type17(handle=2, array=1, size=8192, form=0x0D, mem_type=0x1A, width=64, rated=3200, runs=3200)
            + _type16(handle=1, slots=2)
            + _end()
            + b"\xff\xff\x00\x00"
        )
        found, slots = sticks.layout(table)
        self.assertEqual(len(found), 1)
        self.assertEqual(slots, 2)
        self.assertTrue(sticks.summary(found, slots)["alone"])

    def test_old_short_table(self):
        # SMBIOS 2.1: Type 16 is 15 bytes, Type 17 is 21 bytes (no speed or extended fields).
        table = _rsmb(
            _type16(handle=1, slots=2, length=15)
            + _type17(handle=2, array=1, size=4096, form=0x0D, mem_type=0x18, width=64, length=21)
            + _type17(handle=3, array=1, size=0, form=0x02, mem_type=0x02, width=0xFFFF, length=21)
            + _end(),
            major=2, minor=1,
        )
        found, slots = sticks.layout(table)
        self.assertEqual(slots, 2)
        self.assertEqual(found, [{"gb": 4.0, "soldered": False, "type": "DDR3",
                                  "rated": None, "runs": None, "width": 64}])
        self.assertTrue(sticks.summary(found, slots)["alone"])

    def test_damaged_tables_never_raise(self):
        zero_len = _rsmb(struct.pack("<BBH", 17, 0, 1) + b"\x00\x00")
        truncated_after_one = _rsmb(
            _type16(handle=1, slots=2)
            + _type17(handle=2, array=1, size=16384, form=0x0D, mem_type=0x22, width=64)
            + b"\x11\x5c\x03\x00"                    # cut off mid-structure
        )
        bad_header_len = _rsmb(_type16(handle=1, slots=2), table_len=9999)
        truncated_strings = _rsmb(_type16(handle=1, slots=2) + _type17(handle=2, array=1, size=8192)[:-1])
        too_many_devices = _rsmb(
            _type16(handle=1, slots=1)
            + _type17(handle=2, array=1, size=8192)
            + _type17(handle=3, array=1, size=8192)
            + _end()
        )
        short_type17 = _rsmb(_type16(handle=1, slots=2) + _type17(handle=2, array=1, length=10) + _end())
        no_type16 = _rsmb(_type17(handle=2, array=1, size=8192) + _end())

        for raw in (b"", b"1234", _rsmb(b""), _rsmb(b"", table_len=0), zero_len,
                    bad_header_len, short_type17, None, 123, "bad"):
            found, slots = sticks.layout(raw)
            self.assertIsNone(slots)
            self.assertIsNone(sticks.summary(found, slots))

        for raw in (truncated_after_one, truncated_strings, too_many_devices, no_type16):
            found, slots = sticks.layout(raw)
            self.assertIsNone(slots)
            self.assertIsNone(sticks.summary(found, slots))

        self.assertEqual(len(sticks.parse(truncated_after_one)), 1)

    def test_memory_that_belongs_to_no_list_is_not_passed_over(self):
        lost = _rsmb(_type16(handle=1, slots=2) + _type17(handle=2, array=9, size=8192, form=0x0B, mem_type=0x1A)
                     + _type17(handle=3, array=1, size=8192, form=0x0D, mem_type=0x1A) + _end())
        found, slots = sticks.layout(lost)
        self.assertIsNone(sticks.summary(found, slots))

    def test_windows_sees_more_than_the_table_tells(self):
        one = [{"gb": 8.0, "soldered": False, "type": "DDR4", "width": 64}]
        self.assertTrue(sticks.summary(one, 2, int(7.4 * 2 ** 30))["alone"])         # built-in graphics keep some of it
        self.assertTrue(sticks.summary(one, 2, 8 * 2 ** 30)["alone"])
        self.assertIsNone(sticks.summary(one, 2, int(15.7 * 2 ** 30)))               # 8 GB more are soldered, and the table is silent on them

    def test_empty_table_and_summary_guards(self):
        empty = _rsmb(_end())
        self.assertEqual(sticks.parse(empty), [])
        self.assertEqual(sticks.layout(empty), ([], None))
        self.assertIsNone(sticks.summary([], 2))
        self.assertIsNone(sticks.summary([{"gb": None, "soldered": False, "type": "DDR5", "width": 64}], 2))
        self.assertIsNone(sticks.summary([{"gb": 16.0, "soldered": False, "type": "DDR5", "width": 64}], None))
        self.assertIsNone(sticks.summary([{"gb": 16.0, "soldered": False, "type": "DDR5", "width": 64}], True))

    def test_this_pc(self):
        found, slots = sticks.read_layout()
        if not found:
            self.skipTest("the system tells nothing about its memory here")
        self.assertEqual(found, sticks.read())
        for stick in found:
            self.assertEqual(set(stick.keys()), {"gb", "soldered", "type", "rated", "runs", "width"})
            self.assertTrue(stick["gb"] is None or stick["gb"] > 0)
        info = sticks.summary(found, slots)
        if info is not None:
            self.assertEqual(info["sticks"], len(found))
            self.assertEqual(info["slots"], slots)
            self.assertIsInstance(info["alone"], bool)


if __name__ == "__main__":
    unittest.main()
