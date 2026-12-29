"""One cancellable AI preparation per tray process. No widget ownership here."""

from dataclasses import dataclass, replace
import errno
from pathlib import Path
import shutil
from threading import Event, Thread
from time import monotonic
from urllib.error import URLError

from scripts.download_llm import MODEL_PRESETS, QWEN_9B
from .ai_setup import EngineDependencyError, prepare_ai
from .config import APP_ROOT, AppConfig, is_gguf
from .gpu_check import GPU, default_gpu, detect_gpus, match_gpu

RECOMMENDED_MODEL = "qwen3.5-4b"
SIZES_GB = {RECOMMENDED_MODEL: 2.74, "qwen3.5-2b": 1.28, QWEN_9B: 7.46}


@dataclass(frozen=True)
class Choice:
    preset: str
    path: Path = Path()
    automatic: bool = True
    gpu: GPU | None = None
    cuda: bool = False
    cache: bool = False
    relocate: Path | None = None
    manual: bool = False
    offer_cuda: bool = False
    cuda_upgrade: bool = False


def cuda_target(devices: list[GPU], selected: GPU | None) -> GPU | None:
    """Prefer the NVIDIA card already chosen for Vulkan on multi-GPU PCs."""
    if selected and selected.backend == "cuda":
        return None
    cards = [gpu for gpu in devices if gpu.backend == "cuda" and "nvidia" in gpu.name.casefold()]
    if not cards:
        return None
    return next((gpu for gpu in cards if selected and gpu.name == selected.name), cards[0])


@dataclass(frozen=True)
class Progress:
    phase: str
    message: str
    done: int = 0
    total: int = 0

    @property
    def fraction(self):
        return min(100, 100 * self.done / self.total) if self.total else 0

    @property
    def detail(self):
        if self.total >= 1_000_000_000:
            return f"{self.done / 1e9:.2f} of {self.total / 1e9:.2f} GB · {self.fraction:.0f}%"
        if self.total:
            return f"{self.done / 1e6:,.1f} of {self.total / 1e6:,.1f} MB · {self.fraction:.0f}%"
        return f"{self.done / 1e6:,.1f} MB" if self.done else ""


def failure_text(error):
    if isinstance(error, URLError) or isinstance(error, (TimeoutError, ConnectionError)):
        return "Download interrupted. Check your connection and try again."
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "Not enough disk space. Free some space or choose a local GGUF."
    if isinstance(error, EngineDependencyError):
        return str(error)
    if isinstance(error, ValueError):
        return "File verification failed. Check the GGUF or choose another model."
    return "AI setup failed. Check your connection and model or try CPU processing."


class SetupJob:
    """Progress is an immutable snapshot. Cancellation and final commit share the app lock."""

    def __init__(self, choice: Choice, config: AppConfig, activate, finished):
        self.choice = choice
        self.config = replace(config, cache_enabled=config.cache_enabled if choice.cuda_upgrade else choice.cache)
        self.activate = activate
        self.finished = finished
        self.cuda_offer: GPU | None = None
        self.cuda_queued = False
        self.cancelled = Event()
        self.progress = Progress("working", "Preparing local AI…")
        self.thread = Thread(target=self._run, name="AISetup")
        self._last_report = 0.0

    def report(self, message, done=0, total=0):
        if self.cancelled.is_set():
            raise InterruptedError()
        now = monotonic()
        if done and self.progress.done and done != total and now - self._last_report < 0.15:
            return
        self._last_report = now
        if message.endswith(".gguf"):
            message = "Downloading " + MODEL_PRESETS[self.choice.preset]["name"]
        elif message.endswith(".zip"):
            message = "Downloading CUDA support"
        self.progress = Progress("working", message, done, total)

    def _run(self):
        choice = self.choice
        try:
            self.report("Checking free space")
            required = 2_000_000_000 if choice.cuda else 0
            if choice.preset in SIZES_GB:
                path = APP_ROOT / "models" / MODEL_PRESETS[choice.preset]["filename"]
                if not is_gguf(path):
                    required += int(SIZES_GB[choice.preset] * 1e9) + 100_000_000
            if required and shutil.disk_usage(APP_ROOT).free < required:
                raise OSError(errno.ENOSPC, "Insufficient disk space")
            self.report("Checking processing devices")
            devices = detect_gpus()
            gpu = default_gpu(devices) if choice.automatic else choice.gpu
            if choice.offer_cuda and not choice.cuda:
                from . import store_cuda
                target = cuda_target(devices, gpu)
                if target and not store_cuda.installed(APP_ROOT):
                    self.cuda_offer = target
            if choice.cuda:
                from . import store_cuda
                if choice.cuda_upgrade:
                    gpu = match_gpu(devices, gpu.name, gpu.device) if gpu else None
                    if not gpu or gpu.backend != "cuda":
                        raise RuntimeError("NVIDIA device unavailable")
                self.report("Preparing CUDA support")
                store_cuda.install(self.report, APP_ROOT)
            self.report("Preparing model")
            prepare_ai(
                self.config, APP_ROOT, choice.preset, choice.path, gpu, self.report, self.cancelled,
                relocate=choice.relocate, manually_added=choice.manual,
                validate=lambda candidate, root, cancel: self.activate(self, candidate, devices),
            )
            message = "Local AI is ready with NVIDIA CUDA" if choice.cuda_upgrade else "Local AI is ready"
            self.progress = Progress("ready", message)
        except Exception as error:
            if choice.cuda_upgrade:
                cancelled = self.cancelled.is_set()
                reason = "CUDA setup cancelled." if cancelled else "Couldn’t set up CUDA."
                if isinstance(error, OSError) and error.errno == errno.ENOSPC:
                    reason = "Not enough disk space for CUDA."
                self.progress = Progress("cancelled" if cancelled else "failed",
                                         reason + " Your previous AI settings are unchanged.")
            elif self.cancelled.is_set():
                self.progress = Progress("cancelled", "Setup cancelled. Your dictionary is ready.")
            else:
                self.progress = Progress("failed", failure_text(error))
        finally:
            self.finished(self)
