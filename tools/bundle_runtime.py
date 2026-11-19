"""Build a relocatable, offline Python runtime without machine/user packages."""
from pathlib import Path
import argparse
import shutil
import sys
import zipfile

root = Path(__file__).resolve().parents[1]
source = Path(sys.base_prefix)
parser = argparse.ArgumentParser(description="Build a relocatable Python runtime.")
parser.add_argument("--target", type=Path, default=root / ".runtime",
                    help="Target runtime directory (default: project .runtime)")
args = parser.parse_args()
target = args.target.resolve()
target.mkdir(exist_ok=True)
(target / "Lib").mkdir(exist_ok=True)
version = f"{sys.version_info.major}{sys.version_info.minor}"
for pattern in ("python*.dll", "python.exe", "pythonw.exe", "vcruntime*.dll", "LICENSE.txt"):
    for path in source.glob(pattern):
        shutil.copy2(path, target / path.name)
shutil.copytree(source / "DLLs", target / "DLLs", dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", "*.pdb"))
# The standalone Python executable normally discovers extension dependencies
# through its installation layout. A native host that embeds pythonXY.dll does
# not reliably search the DLLs child directory, so retain the normal DLLs tree
# and mirror its dependency DLLs beside pythonXY.dll as well.
for path in (source / "DLLs").glob("*.dll"):
    shutil.copy2(path, target / path.name)
with zipfile.ZipFile(target / f"python{version}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for path in (source / "Lib").rglob("*"):
        relative = path.relative_to(source / "Lib")
        if relative.as_posix() == "ssl.py" or (path.is_file() and path.suffix == ".pem" and len(relative.parts) == 1):
            # SSL can open adjacent CA files by real filesystem path.
            shutil.copy2(path, target / "Lib" / path.name)
            continue
        if path.is_file() and not ({"site-packages", "__pycache__", "test", "tests"} & set(relative.parts)):
            if path.suffix != ".pyc":
                archive.write(path, relative.as_posix())
(target / "python-dll.txt").write_text(f"python{version}.dll", encoding="ascii")
print("Bundled Python", version, "in", target)
