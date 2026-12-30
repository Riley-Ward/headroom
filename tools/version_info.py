"""Writes what Windows shows about Headroom.exe (Properties > Details, Task Manager), for PyInstaller's --version-file.
`python tools/version_info.py <file>`"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import __version__


def text(version=__version__):
    four = tuple(map(int, (re.findall(r"\d+", version.partition("-")[0]) + [0] * 4)[:4]))          # 0.2.0-rc1 counts as 0.2.0.0
    shown = {"CompanyName": "Riley Ward", "FileDescription": "Headroom", "FileVersion": version, "InternalName": "Headroom",
             "LegalCopyright": "Copyright (c) 2026 Riley Ward. MIT License.", "OriginalFilename": "Headroom.exe",
             "ProductName": "Headroom", "ProductVersion": version}
    return """VSVersionInfo(
  ffi=FixedFileInfo(filevers=%r, prodvers=%r, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable("040904B0", [%s])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])])
""" % (four, four, ", ".join("StringStruct(%r, %r)" % x for x in shown.items()))


if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        f.write(text())
