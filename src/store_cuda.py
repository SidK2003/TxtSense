"""Install the optional CUDA engine only after explicit setup consent."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts.download_llm import download_file, engine_archives
from .gpu_check import BUNDLE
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


def ready(folder: Path, *, staged: bool = False) -> bool:
    try:
        # Older EXE installations also contain llama.cpp tools and may use a flat layout.
        if staged and {p.name for p in folder.iterdir()} != set(FILES).union(SUPPORT):
            return False
        return all(_hash(folder / name) == digest for name, digest in FILES.items())
    except OSError:
        return False


def installed(root: Path) -> Path | None:
    runtime = root / "runtime" / "llama"
    for folder in (runtime / "cuda", runtime):
        if (folder / "ggml-cuda.dll").is_file() and ready(folder):
            return folder
    return None


def install(report, root: Path) -> None:
    if installed(root):
        return
    target = root / "runtime" / "llama" / "cuda"
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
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
        with ZipFile(BUNDLE) as bundle:
            for name in SUPPORT:
                bundle.extract(name, stage)
        report("Checking CUDA files")
        if not ready(stage, staged=True):
            raise ValueError("CUDA verification failed. Try downloading again or use Vulkan.")
        report("Installing CUDA support")
        previous = Path(tmp) / "previous"
        if target.exists():
            target.rename(previous)
        try:
            stage.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise
