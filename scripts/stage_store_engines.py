"""Stage Store engines directly from verified inputs, without system DLLs."""
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

from scripts.download_llm import engine_archives
from scripts.prepare_engines import verified_file
from src.gpu_check import SERVER_NAME, VERSION, engine_backend


def stage_engines(target: Path) -> None:
    archive = verified_file(*next(engine_archives("vulkan")))
    license_file = verified_file(
        f"llama-{VERSION}-LICENSE", f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{VERSION}/LICENSE",
        "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    )
    with ZipFile(archive) as source:
        for backend in ("cpu", "vulkan"):
            folder = target / backend
            folder.mkdir(parents=True, exist_ok=True)
            for name in source.namelist():
                if name.endswith("-impl.dll") and name != "llama-server-impl.dll":
                    continue
                if backend == "cpu" and name == "ggml-vulkan.dll":
                    continue
                if name.endswith(".dll") or name.startswith("LICENSE") or name == SERVER_NAME:
                    source.extract(name, folder)
            shutil.copyfile(license_file, folder / "LICENSE-llama.cpp")
            server = folder / SERVER_NAME
            if not server.is_file() or engine_backend(server) != backend:
                raise RuntimeError(f"Invalid {backend} package contents")


if __name__ == "__main__":
    stage_engines(Path(sys.argv[1]))
