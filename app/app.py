"""What the AppImage runs: the launcher, as it is in launcher/, with the parts of dist/ next to it."""
import os
import runpy
import subprocess
import sys
from pathlib import Path

# The programs that the launcher opens (Blender, Lutris, the browser) must not get the libraries of this package.
OURS = ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QTWEBENGINE_DISABLE_SANDBOX")
start = subprocess.Popen.__init__


def outside(self, *args, env=None, **options):
    env = {name: value for name, value in (os.environ if env is None else env).items() if not name.startswith("_PYI_")}
    for name in OURS:
        env.pop(name, None)
        before = env.pop(name + "_ORIG", None)
        if before:
            env[name] = before
    start(self, *args, env=env, **options)


subprocess.Popen.__init__ = outside

# Ubuntu does not let the browser part of Qt make its sandbox from an AppImage. It only opens the launcher's own page.
try:
    if Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() == "1":
        os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
except OSError:
    pass

file = str(Path(sys._MEIPASS) / "launcher" / "launcher.py")
sys.argv[0] = file
runpy.run_path(file, run_name="__main__")
