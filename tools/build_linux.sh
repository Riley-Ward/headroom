#!/bin/bash
# Builds dist/Headroom-linux-x64.tar.gz with the Python that runs PyInstaller. GitHub does it on Ubuntu 24.04, see .github/workflows/ci.yml.
# Before that: python -m pip install --require-hashes --only-binary=:all: -r tools/build-requirements.txt
set -euo pipefail
cd "$(dirname "$0")/.."
fail() { echo "build_linux.sh: $*" >&2; exit 1; }
out=dist/Headroom inside=dist/Headroom/_internal
rm -rf build/headroom dist/headroom "$out" dist/Headroom-linux-x64.tar.gz

# What Headroom never uses stays out, above all encryption. Python's sockets have to stay: they also lead to the X server and the desktop.
unused=(ssl _ssl _hashlib _wmi lzma _lzma bz2 _bz2 uuid _uuid)
python -m PyInstaller "${unused[@]/#/--exclude-module=}" --onedir --strip --noupx --noconfirm --clean --log-level WARN \
  --name headroom --add-data app/report.html:app --add-data headroom.ico:. headroom.pyw
mv dist/headroom "$out"
rm -rf "$inside/_tcl_data/http1.0" "$inside"/_tcl_data/tcl8/http-*.tm "$inside"/_tcl_data/tcl8/tcltest-*.tm

# PyInstaller takes along every library that it finds. Only those stay that a desktop can lack; older copies of the others could get in the way of
# the system's own ones that need them, such as Cairo, which draws the charts.
own=(libXft.so.2 libXss.so.1 libffi.so.8 libpython3.13.so.1.0 libtcl8.6.so libtk8.6.so)
for path in "$inside"/*.so*; do
  [[ " ${own[*]} " == *" ${path##*/} "* ]] || rm "$path"
done
for name in "${own[@]}"; do [ -f "$inside/$name" ] || fail "$name is missing"; done

# Every one that is now left to the system is named here, so that no other can be needed without anybody noticing
system=" libX11.so.6 libXext.so.6 libXrender.so.1 libfontconfig.so.1 libfreetype.so.6 libz.so.1 libc.so.6 libm.so.6 libdl.so.2 libpthread.so.0 ld-linux-x86-64.so.2 "
needed=$(find "$out" -type f \( -name "*.so*" -o -name headroom \) -exec objdump -p {} + | awk '$1 == "NEEDED" {print $2}' | sort -u)
for name in $needed; do
  [[ "$system ${own[*]} " == *" $name "* ]] || fail "it needs $name"
done
odd=$(find "$out" -iname "*ssl*" -o -iname "*crypto*" -o -iname "*hashlib*" -o -iname "http*" -o -name data)
[ -z "$odd" ] || fail "unexpected in the bundle: $odd"
for name in app/report.html headroom.ico _tcl_data/init.tcl _tk_data/tk.tcl; do [ -f "$inside/$name" ] || fail "$name is missing"; done

cp README.md LICENSE SECURITY.md "$out"
cp "$(python -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')/LICENSE.txt" "$out/PYTHON-LICENSE.txt"
mkdir "$out/licenses"                                   # of the other parts that come along, as Ubuntu words them
for package in libtcl8.6 libtk8.6 libxft2 libxss1 libffi8; do cp "/usr/share/doc/$package/copyright" "$out/licenses/$package.txt"; done

chmod -R u=rwX,go=rX "$out"
tar --sort=name --owner=0 --group=0 --numeric-owner -C dist -czf dist/Headroom-linux-x64.tar.gz Headroom
echo "It needs glibc $(find "$out" -type f \( -name "*.so*" -o -name headroom \) -exec objdump -T {} + 2>/dev/null | grep -o 'GLIBC_2\.[0-9]*' | sort -Vu | tail -1 | cut -c7-) or newer."
du -h dist/Headroom-linux-x64.tar.gz; du -sh "$out"
