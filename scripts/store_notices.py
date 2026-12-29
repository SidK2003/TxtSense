"""Collect matching Store runtime notices and verify them inside the MSIX."""
from hashlib import sha256
from importlib.metadata import distribution
import json
from pathlib import Path
import sys

from scripts.download_llm import MODEL_PRESETS, SETUP_MODEL_PRESETS, STORE_MODELS
from src.gpu_check import VERSION

ROOT = Path("packaging/msix")
PINNED = {
    "comtypes": ("1.4.8", {"LICENSE.txt": "comtypes.txt"}),
    "six": ("1.17.0", {"LICENSE": "six.txt"}),
    "pillow": ("11.1.0", {"LICENSE": "Pillow.txt"}),
    "packaging": ("26.4", {"LICENSE": "packaging.txt", "LICENSE.APACHE": "packaging-APACHE.txt",
                            "LICENSE.BSD": "packaging-BSD.txt"}),
    "pyinstaller": ("6.22.3", {"COPYING.txt": "PyInstaller.txt"}),
}


def sources(stage):
    if sys.version_info[:3] != (3, 13, 2) or VERSION != "b13171":
        raise ValueError("Refresh the Store notices for the new Python or llama.cpp version")
    base = Path(sys.base_prefix)
    wordnet = Path("assets/wordnet")
    engine = stage / "_internal/engines/cpu"
    paths = {
        "Python.txt": base / "LICENSE.txt", "Tk.txt": base / "tcl/tk8.6/license.terms",
        "WordNet-NOTICE.txt": wordnet / "NOTICE.txt", "WordNet-LICENSE.txt": wordnet / "LICENSE.md",
        "WNDB_License.txt": wordnet / "WNDB_License.txt",
        "llama.cpp.txt": engine / "LICENSE-llama.cpp", "LLVM-OpenMP.txt": engine / "LICENSE-LLVM-OpenMP",
    }
    for name, (version, mapping) in PINNED.items():
        dist = distribution(name)
        if dist.version != version:
            raise ValueError(f"Review Store notices for {name}")
        for original, target in mapping.items():
            item, = [entry for entry in dist.files if entry.name == original]
            paths[target] = dist.locate_file(item)
    for name, path in paths.items():
        yield name, path.read_bytes()
    for name, digest in json.loads((ROOT / "licenses.json").read_text()).items():
        data = (ROOT / "licenses" / name).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"License text changed: {name}")
        yield name, data
    index = (ROOT / "THIRD-PARTY.txt").read_text(encoding="utf-8")
    for key in SETUP_MODEL_PRESETS:
        revision, _ = STORE_MODELS[key]
        model = MODEL_PRESETS[key]
        index += f"\n{model['filename']}\nhttps://huggingface.co/{model['repo']}/tree/{revision}\n"
    yield "00-READ-ME.txt", index.encode("utf-8-sig")


def verify(archive, stage):
    for name, expected in sources(stage):
        if not expected or archive.read("Notices/" + name) != expected:
            raise ValueError(f"Invalid third-party notice: {name}")


if __name__ == "__main__":
    stage = Path(sys.argv[1])
    for name, data in sources(stage):
        (stage / "Notices" / name).write_bytes(data)
