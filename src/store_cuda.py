"""Install the optional Store CUDA engine only after explicit setup consent."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts.download_llm import download_file, engine_archives
from .config import CUDA_DIR, RUNTIME_DIR
from .store_cuda_files import FILES

SUPPORT = ("LICENSE-llama.cpp",)


@lru_cache(maxsize=128)
def _digest(path: Path, size: int, modified: int, created: int) -> str:
    # Cache unchanged files for the lifetime of this process.
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash(path: Path) -> str:
    info = path.stat()
    return _digest(path, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def ready(folder: Path | None = None) -> bool:
    folder = folder or CUDA_DIR
    try:
        if {p.name for p in folder.iterdir()} != set(FILES).union(SUPPORT):
            return False
        return (all(_hash(folder / name) == digest for name, digest in FILES.items())
                and all(_hash(folder / name) == _hash(RUNTIME_DIR / "cpu" / name) for name in SUPPORT))
    except OSError:
        return False


def install(report) -> None:
    if ready():
        return
    CUDA_DIR.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=CUDA_DIR.parent) as tmp:
        stage = Path(tmp) / "engine"
        stage.mkdir()
        for name, url, digest in engine_archives("cuda"):
            archive = Path(tmp) / name
            download_file(url, archive, progress=report, expected_digest=digest)
            report("Unpacking NVIDIA CUDA support")
            with ZipFile(archive) as bundle:
                for member in bundle.namelist():
                    if member in FILES:
                        bundle.extract(member, stage)
            archive.unlink()
        for name in SUPPORT:
            shutil.copyfile(RUNTIME_DIR / "cpu" / name, stage / name)
        report("Checking CUDA files")
        if not ready(stage):
            raise ValueError("CUDA verification failed. Try downloading again or use Vulkan.")
        report("Installing CUDA support")
        previous = Path(tmp) / "previous"
        if CUDA_DIR.exists():
            CUDA_DIR.rename(previous)
        try:
            stage.rename(CUDA_DIR)
        except OSError:
            if previous.exists():
                previous.rename(CUDA_DIR)
            raise
