"""Gather local license texts from the EXE build environment and offline engine bundle."""

from importlib.metadata import distribution
from pathlib import Path
import sys
from zipfile import ZipFile

from src.gpu_check import BUNDLE


def sources():
    for path in Path("assets/licenses").glob("*.txt"):
        yield path.name, path.read_bytes()
    for name in ("LICENSE.md", "NOTICE.txt", "WNDB_License.txt"):
        yield "WordNet-" + name, (Path("assets/wordnet") / name).read_bytes()
    with ZipFile(BUNDLE) as archive:
        for name in ("LICENSE-llama.cpp", "LICENSE-LLVM-OpenMP"):
            yield name.removeprefix("LICENSE-") + ".txt", archive.read(name)
    for package in ("pystray", "Pillow", "six", "comtypes", "PyInstaller", "packaging"):
        dist = distribution(package)
        licenses = [item for item in dist.files if item.name.startswith(("LICENSE", "COPYING"))]
        if not licenses:
            raise ValueError(f"Missing license for {package}")
        for item in licenses:
            suffix = "" if len(licenses) == 1 else "-" + item.name
            yield package + suffix + ".txt", dist.locate_file(item).read_bytes()
    base = Path(sys.base_prefix)
    for name, paths in {
        "Python": ("LICENSE.txt", "LICENSE_PYTHON.txt"),
        "Tk": ("tcl/tk8.6/license.terms", "Library/lib/tk8.6/license.terms"),
    }.items():
        path = next(base / p for p in paths if (base / p).is_file())
        yield name + ".txt", path.read_bytes()


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    for name, content in sources():
        if not content:
            raise ValueError(f"Empty notice {name}")
        (output / name).write_bytes(content)
