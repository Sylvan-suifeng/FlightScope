"""Create a Windows venv or build distributions from Windows or WSL."""
import os, sys, shutil, subprocess, struct, time, uuid
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if os.name != "nt":
    raise SystemExit("In WSL use bash scripts/build-windows.sh")
if len(sys.argv) != 2 or sys.argv[1] not in ("setup", "build"):
    raise SystemExit("python scripts/windows.py setup|build")
base = Path(os.environ["LOCALAPPDATA"])
if sys.version_info[:2] not in [(3, 10), (3, 11), (3, 12)] or struct.calcsize("P") != 8:
    for minor in (10, 11, 12):
        path = base / f"Programs/Python/Python3{minor}/python.exe"
        if path.exists() and not os.environ.get("FS_REEXEC"):
            sys.exit(subprocess.call([path, *sys.argv], env=dict(os.environ, FS_REEXEC="1")))
    raise SystemExit("Use Windows Python 3.10 to 3.12 x64.")
os.environ["PYTHONUTF8"] = "1"
for key in ("PYTHONPATH","PYTHONHOME","VIRTUAL_ENV","FS_CONSOLE"):
    os.environ.pop(key, None)

def prepare(venv, requirements):
    py = venv / "Scripts/python.exe"
    if not py.exists():
        subprocess.run([sys.executable,"-m","venv",venv],check=True)
    subprocess.run([py,"-m","pip","install","--disable-pip-version-check","-r",requirements],check=True)
    return py

if sys.argv[1] == "setup":
    if (root/".venv/bin").exists():
        raise SystemExit("Use WSL for this checkout or make a separate Windows checkout.")
    prepare(root/".venv", root/"requirements.txt")
    raise SystemExit(0)
cache = Path(os.environ.get("FS_BUILD_ROOT",base/"HYSONIX/FlightScopeBuilder")).resolve()
tag = time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6]
work = cache / tag[-6:]  # Leave room for long Qt resource names on Windows.
work.mkdir(parents=True)
for name in ("src","assets","templates"):
    shutil.copytree(root/name,work/name,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
for name in ("FlightScope.spec","requirements.txt","requirements-build.txt"):
    shutil.copy2(root/name,work/name)
os.chdir(work)
py=prepare(cache/("venv-"+sys.version[:4]),work/"requirements-build.txt")
subprocess.run([py,"-m","PyInstaller","FlightScope.spec"],check=True)
for entry in ("FlightScope_Single.exe","FlightScope_Portable/FlightScope.exe"):
    app=work/"dist"/entry
    report=work/(app.stem+".txt")
    subprocess.run([app,"--self-test",report],check=True,timeout=100,env=dict(os.environ,QT_QPA_PLATFORM="offscreen",FLIGHTSCOPE_HOME=str(work/"smoke")))
    if not report.read_text("utf8").startswith("PASS"):
        raise RuntimeError("Self-test failed: "+entry)
    print(entry,report.read_text("utf8"))
out=root/"dist"/tag
# Use extended-length paths when exporting to deeply nested Windows folders.
def long_path(path):
    name=str(path)
    if name.startswith("\\\\"):
        return "\\\\?\\UNC\\" + name[2:]
    return "\\\\?\\" + name
shutil.copytree(long_path(work/"dist"),long_path(out))
print("Windows packages:",out)

