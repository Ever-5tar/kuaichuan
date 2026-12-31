"""构建后用应用自带 Python 检查实际打包内容。"""
import plistlib
import runpy
import sys
from pathlib import Path

app = Path(sys.argv[1]).resolve() / "Contents"
resources = app / "Resources"
backend = resources / "backend"
info = plistlib.loads((app / "Info.plist").read_bytes())
assert sys.version_info[:2] == (3, 12)
assert Path(sys.executable).resolve() == resources / "runtime/bin/python3.12"
assert info["LSMinimumSystemVersion"] == "13.0"
assert b"runtime/bin/python3.12" in (app / "MacOS/kuaichuan").read_bytes()
server = runpy.run_path(str(backend / "kuaichuan-server.py"))
engine = server["load_engine"](backend / "kuaichuan-mac.py")
assert engine.APP_VERSION == info["CFBundleVersion"] == info["CFBundleShortVersionString"]
for name in ("kuaichuan-mac.py", "kuaichuan-server.py", "kuaichuan-web/app.js",
             "kuaichuan-web/native.js", "kuaichuan-web/index.html", "kuaichuan-web/styles.css"):
    assert (backend / name).read_bytes() == (Path(__file__).resolve().parents[1] / "src" / name).read_bytes()
print("内置运行时与打包源码检查通过", engine.APP_VERSION)
