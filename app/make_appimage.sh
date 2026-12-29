#!/usr/bin/env bash
# Makes dist/KKBP-Plus-x86_64.AppImage, with the parts of dist/ inside: run tools/make_release.py first.
# It is built in Ubuntu 22.04 (podman or docker), so that it also opens on systems that are not new.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
if [ "${1:-}" != inside ]; then
    [ -f "$root/dist/catalog.json" ] || { echo "Run tools/make_release.py first"; exit 1; }
    engine=$(command -v podman || command -v docker) || { echo "It needs podman or docker"; exit 1; }
    exec "$engine" run --rm -v "$root":/src:ro -v "$root/dist":/out -v kkbp-plus-build:/root/.cache docker.io/library/ubuntu:22.04 bash /src/app/make_appimage.sh inside
fi

export DEBIAN_FRONTEND=noninteractive UV_LINK_MODE=copy
apt-get -qq update
apt-get -qq install -y --no-install-recommends python3-pip binutils ca-certificates curl file desktop-file-utils \
    libgl1 libegl1 libglib2.0-0 libfontconfig1 libfreetype6 libdbus-1-3 libnss3 libnspr4 libasound2 libxkbcommon-x11-0 libxkbfile1 \
    libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-shm0 \
    libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxcomposite1 libxdamage1 libxrandr2 libxrender1 libxtst6 libxi6 \
    libwayland-client0 libwayland-cursor0 libwayland-egl1 > /dev/null
pip3 -q install uv==0.13.10
uv -q python install 3.13
uv -q venv --python 3.13 /venv
VIRTUAL_ENV=/venv uv -q pip install pyinstaller==6.22.3 pywebview==6.2.1 QtPy==2.4.3 PySide6==6.11.2

# The whole standard library goes in, because a newer launcher, which comes without this package, may ask for more of it.
mapfile -t library < <(/venv/bin/python -c "
import importlib.util, sys
out = {'test', 'idlelib', 'tkinter', 'turtle', 'turtledemo', 'lib2to3', 'antigravity', 'this', 'ensurepip'}
print(*(m for m in sorted(sys.stdlib_module_names - out) if not m.startswith('_') and importlib.util.find_spec(m)), sep='\n')")
cd /tmp
/venv/bin/pyinstaller --noconfirm --log-level WARN --onedir --name kkbp-plus --paths /src/launcher --hidden-import launcher "${library[@]/#/--hidden-import=}" \
    --exclude-module tkinter --add-data /src/launcher:launcher /src/app/app.py
app=/tmp/KKBP-Plus.AppDir
mkdir -p $app/usr/lib
mv dist/kkbp-plus $app/usr/lib/
inside=$app/usr/lib/kkbp-plus/_internal
rm -rf "$inside/launcher/__pycache__"
mkdir "$inside/dist"
/venv/bin/python - "$inside/dist" <<'P'
import json, shutil, sys
catalog = json.load(open('/src/dist/catalog.json', encoding='utf-8'))
for name in ('catalog.json', catalog['launcher']['file'], *(part['file'] for part in catalog['parts'])):
    shutil.copy('/src/dist/' + name, sys.argv[1])
P
# Of Qt only what the launcher's window needs stays: PyInstaller brings its 3D, its sound, its keyboards...
/venv/bin/python - "$inside/PySide6" <<'P'
import re, shutil, subprocess, sys
from pathlib import Path
qt = Path(sys.argv[1])
modules = {"QtCore", "QtDBus", "QtGui", "QtNetwork", "QtOpenGL", "QtPositioning", "QtPrintSupport", "QtQml", "QtQuick", "QtQuickWidgets", "QtWebChannel", "QtWebEngineCore", "QtWebEngineWidgets", "QtWidgets"}
plugins = {"iconengines", "imageformats", "platforminputcontexts", "platforms", "tls", "wayland-decoration-client", "wayland-graphics-integration-client", "wayland-shell-integration", "xcbglintegrations", "egldeviceintegrations"}
shutil.rmtree(qt / "Qt" / "qml", ignore_errors=True)
for folder in (qt / "Qt" / "plugins").iterdir():
    if folder.name not in plugins:
        shutil.rmtree(folder)
for file in [*(qt / "Qt" / "plugins").rglob("*[vV]irtualkeyboard*"), *(qt / "Qt" / "plugins").rglob("*qpdf*"), *(f for f in qt.glob("*.abi3.so") if f.name.split(".")[0] not in modules),
             *(f for f in qt.rglob("*") if f.is_file() and ("devtools_resources" in f.name or ".debug." in f.name or "translations" in f.parts and f.name != "en-US.pak"))]:
    file.unlink()
libraries = {f.name: f for f in (qt / "Qt" / "lib").iterdir()}
used, look = set(), [f for f in qt.rglob("*") if f.is_file() and f.parent != qt / "Qt" / "lib" and (".so" in f.name or f.name == "QtWebEngineProcess")]
while look:
    for name in re.findall(r"NEEDED +(\S+)", subprocess.run(["objdump", "-p", look.pop()], capture_output=True, text=True).stdout):
        if name in libraries and name not in used:
            used.add(name)
            look.append(libraries[name])
for name, file in libraries.items():
    if name not in used and ".so" in name:
        file.unlink()
P
# These have to be the system's, because its graphics drivers need them as new as they are:
# https://github.com/AppImageCommunity/pkg2appimage/blob/master/excludelist
rm "$inside"/lib{asound.so.2,expat.so.1,fontconfig.so.1,freetype.so.6,gbm.so.1,gcc_s.so.1,stdc++.so.6,uuid.so.1,X11.so.6,X11-xcb.so.1,z.so.1}
find -L "$inside" -maxdepth 1 -type l -delete          # links to what is gone
cp /src/LICENSE /src/CREDITS.md $app/usr/lib/kkbp-plus/
cp /src/app/kkbp-plus.desktop $app/
cp /src/app/icon.svg $app/kkbp-plus.svg
ln -s kkbp-plus.svg $app/.DirIcon
cat > $app/AppRun <<'P'
#!/bin/sh
for name in QT_PLUGIN_PATH QML2_IMPORT_PATH; do
    eval "[ -z \"\${$name:-}\" ] || export ${name}_ORIG=\"\$$name\""
done
exec "$(dirname "$(readlink -f "$0")")/usr/lib/kkbp-plus/kkbp-plus" "$@"
P
chmod +x $app/AppRun

get() { curl -sSfL -o "$1" "$2"; echo "$3  $1" | sha256sum -c --quiet; }
get tool https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage e8c1169c4af66c3184d7ee110713d4be04befe671fa358e2c1591ee840553b03
get runtime https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46
chmod +x tool
ARCH=x86_64 ./tool --appimage-extract-and-run --no-appstream --runtime-file runtime $app /out/KKBP-Plus-x86_64.AppImage > tool.log 2>&1 || { cat tool.log; exit 1; }
du -sh $app /out/KKBP-Plus-x86_64.AppImage
# The newest GNU C library that it asks for: it opens on systems that have at least that one.
find $app -name '*.so*' -type f -exec objdump -T {} + 2>/dev/null | grep -o 'GLIBC_2\.[0-9]*' | sort -Vu | tail -1
