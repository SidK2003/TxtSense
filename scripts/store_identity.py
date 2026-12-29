"""Build-time package metadata and frozen entry point validation."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile

IDENTITIES = {
    "Preview": ("TxtSense.DictionaryPreview", "CN=TxtSense Development", "TxtSense Development"),
    "Release": ("SiddharthKhodke.TxtSense", "CN=166BD97C-B28D-4810-BBF0-78D2A916C38E", "Siddharth Khodke"),
}


def validate(data, target, version):
    root = ET.fromstring(data)
    identity = root.find("{*}Identity")
    extensions = root.findall(".//{*}Extension[@Category='windows.startupTask']")
    if len(extensions) != 1:
        raise ValueError("Expected one startup task")
    extension = extensions[0]
    task = extension.find("{*}StartupTask")
    if (extension.get("Executable") != "TxtSense.exe" or
            extension.get("EntryPoint") != "Windows.FullTrustApplication" or
            task is None or task.get("Enabled") != "false" or task.get("TaskId") != "TxtSenseStartup"):
        raise ValueError("Invalid startup task or startup enabled by default")
    actual = (identity.get("Name"), identity.get("Publisher"),
              root.findtext("{*}Properties/{*}PublisherDisplayName"))
    if (actual != IDENTITIES[target] or identity.get("Version") != version
            or identity.get("ProcessorArchitecture") != "x64"):
        raise ValueError(f"Unexpected {target} package identity")


def render(target, version):
    template = Path("packaging/msix/AppxManifest.xml").read_text(encoding="utf8")
    validate(template, "Preview", "@VERSION@")
    root = ET.fromstring(template)
    name, publisher, display = IDENTITIES[target]
    root.find("{*}Identity").attrib.update(Name=name, Publisher=publisher, Version=version)
    root.find("{*}Properties/{*}PublisherDisplayName").text = display
    for _, (prefix, uri) in ET.iterparse("packaging/msix/AppxManifest.xml", events=["start-ns"]):
        ET.register_namespace(prefix, uri)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def audit(work, target, version):
    from PyInstaller.archive.readers import CArchiveReader
    with ZipFile(work / "candidate.msix") as package:
        validate(package.read("AppxManifest.xml"), target, version)
        if package.testzip() is not None:
            raise ValueError("Corrupt MSIX")
    archive = CArchiveReader(str(work / "payload/TxtSense/TxtSense.exe"))
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    if {"src.updates", "src.uninstall", "scripts.windows_app"}.intersection(modules):
        raise ValueError("Standalone install or update module found in MSIX")
    preview = target == "Preview"
    if (("scripts.check_store" in modules) != preview
            or ("store_preview" in archive.toc) != preview
            or ("store_app" in archive.toc) == preview
            or "scripts.store_preview" in modules):
        raise ValueError("Unexpected test code or entry point")
    print(f"{target} identity, archive integrity and frozen entry point verified.")


if __name__ == "__main__":
    action, folder, target, version = sys.argv[1:]
    work = Path(folder)
    if action == "render":
        (work / "payload/TxtSense/AppxManifest.xml").write_bytes(render(target, version))
    elif action == "audit":
        audit(work, target, version)
    else:
        raise ValueError(action)
