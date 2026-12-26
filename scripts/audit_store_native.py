"""Verify the final Store archive against isolated build inputs."""
import ast
import csv
from xml.etree import ElementTree
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile

from scripts.download_llm import engine_archives
from scripts.store_notices import verify as verify_notices
from scripts.store_tray_license import audit as audit_tray


def python_origin(source: Path, venv: Path, base: Path) -> str:
    path = source.resolve()
    if path.is_relative_to(venv):
        return "Store venv"
    if path.is_relative_to(base) and "site-packages" not in path.parts:
        return "CPython"
    raise ValueError(f"Unapproved native dependency: {source.name}")


def check_framework(manifest: bytes, names) -> None:
    dependency = ElementTree.fromstring(manifest).find(
        "./{*}Dependencies/{*}PackageDependency[@Name='Microsoft.VCLibs.140.00.UWPDesktop']")
    publisher = "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US"
    if (dependency is None or dependency.get("Publisher") != publisher
            or dependency.get("MinVersion") != "14.0.33728.0"):
        raise ValueError("Missing or incorrect Microsoft desktop VC framework")
    for name in names:
        leaf = Path(name).name.lower()
        if leaf.endswith(".dll") and leaf.startswith(("msvcp14", "vcruntime14", "concrt14", "vcomp14")):
            raise ValueError(f"Unexpected app-local VC runtime: {name}")


def check_dpi(xml: bytes) -> None:
    root = ElementTree.fromstring(xml)
    settings = root.find("./{*}application/{*}windowsSettings")
    tag = "{http://schemas.microsoft.com/SMI/2016/WindowsSettings}dpiAwareness"
    if settings is None or settings.findtext(tag) != "PerMonitorV2":
        raise ValueError("Missing PerMonitorV2 in TxtSense.exe")


def check_launcher(data: bytes) -> None:
    import pefile
    with pefile.PE(data=data, fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        manifests = [lang.data.struct for kind in pe.DIRECTORY_ENTRY_RESOURCE.entries if kind.id == 24
                     for item in kind.directory.entries if item.id == 1 for lang in item.directory.entries]
        if not manifests:
            raise ValueError("Missing launcher manifest")
        for entry in manifests:
            check_dpi(pe.get_data(entry.OffsetToData, entry.Size))


def audit(package: Path, work: Path) -> None:
    venv = Path(sys.prefix).resolve()
    base = Path(sys.base_prefix).resolve()
    if (venv != Path(".cache/msix-build").resolve() or venv == base
            or (base / "conda-meta").exists() or sys.version_info[:2] != (3, 13)
            or sys.maxsize <= 2**32):
        raise ValueError("Use the dedicated x64 CPython 3.13 Store environment")
    toc = work / "build/TxtSense/COLLECT-00.toc"
    entries = ast.literal_eval(toc.read_text(encoding="utf-8"))[0]
    sources = {Path(name).as_posix().lower(): Path(path) for name, path, kind in entries}
    archive, _, expected = next(engine_archives("vulkan"))
    upstream = Path(".cache") / archive
    if sha256(upstream.read_bytes()).hexdigest() != expected:
        raise ValueError("Engine archive changed")
    audit_tray(package, work)
    rows = []
    with ZipFile(package) as msix, ZipFile(upstream) as engine:
        verify_notices(msix, work / "payload/TxtSense")
        check_framework(msix.read("AppxManifest.xml"), msix.namelist())
        required = {"_internal/_tkinter.pyd", "_internal/tcl86t.dll", "_internal/tk86t.dll",
                    "_internal/_tcl_data/init.tcl", "_internal/_tk_data/tk.tcl"}
        missing = required.difference(msix.namelist())
        if missing:
            raise ValueError(f"Missing Tk runtime files: {sorted(missing)}")
        for name in sorted(msix.namelist()):
            if not name.lower().endswith((".dll", ".pyd", ".exe")):
                continue
            leaf = Path(name).name
            if name == "TxtSense.exe":
                check_launcher(msix.read(name))
                origin = "PyInstaller output"
                data = (work / "payload/TxtSense/TxtSense.exe").read_bytes()
            elif name.startswith("_internal/engines/"):
                origin = archive
                data = engine.read(leaf)
            else:
                source = sources[name.removeprefix("_internal/").lower()]
                origin = python_origin(source, venv, base)
                data = source.read_bytes()
            if data != msix.read(name):
                raise ValueError(f"Native file differs from source: {name}")
            rows.append((name, origin, sha256(data).hexdigest()))
    with (work / "native-sources.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("file", "origin", "sha256"))
        writer.writerows(rows)
    print(f"Verified {len(rows)} native files in the MSIX.")


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
