"""Stage and audit the unmodified LGPL library separately from the app PYZ."""
import ast
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path("packaging/msix")


def files():
    dist = distribution("pystray")
    if dist.version != "0.19.5":
        raise ValueError("Review pystray notices and relinking before upgrading")
    yield "Notices/PYSTRAY.txt", (ROOT / "PYSTRAY.txt").read_bytes()
    for item in dist.files:
        if item.parts[0] == "pystray" and item.suffix == ".py":
            name = "_internal/" + item.as_posix()
        elif item.name in ("COPYING", "COPYING.LGPL"):
            name = "Notices/" + item.name
        else:
            continue
        data = dist.locate_file(item).read_bytes()
        import base64
        if (not item.hash or item.hash.mode != "sha256" or
                base64.urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=") != item.hash.value):
            raise ValueError(f"Unexpected pystray file: {item.name}")
        yield name, data


def validate(entries, modules):
    if any(name.split(".")[0] == "pystray" for name in modules):
        raise ValueError("Embedded pystray would shadow the replaceable source")
    required = {"Notices/COPYING", "Notices/COPYING.LGPL", "Notices/PYSTRAY.txt",
                "_internal/pystray/__init__.py", "_internal/pystray/_win32.py",
                "_internal/pystray/_util/win32.py"}
    if not required.issubset(entries):
        raise ValueError("Missing tray notices or source files")


def audit(package, work):
    toc = ast.literal_eval((work / "build/TxtSense/PYZ-00.toc").read_text(encoding="utf8"))
    with ZipFile(package) as archive:
        validate(archive.namelist(), (entry[0] for entry in toc[1]))
        for name, data in files():
            if archive.read(name) != data:
                raise ValueError(f"Incorrect source or license: {name}")


if __name__ == "__main__":
    stage = Path(sys.argv[1])
    entries = dict(files())
    validate(entries, ())
    for name, data in entries.items():
        destination = stage / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
