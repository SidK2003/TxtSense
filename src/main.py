"""
main.py — Entry point for TxtSense (Phase 3).

Run this file via:
    .\\.venv\\Scripts\\python.exe -m src.main

Phase 3 adds daily-driver polish:
- Local SQLite definition cache (`data/cache.db`) for < 5 ms repeat lookups
  (without waking llama-server or using VRAM on cache hits!)
- Native tray quick actions and a single Settings window
- Single-instance lock (`Local\\QuickMeaningFinder_SingleInstance`)
- Offline dictionary lookup and a Retry with AI button for a fresh explanation
"""

# ==============================================================================
# USER SETTINGS — Customize these directly here!
# (Note: If you open Settings from the system tray to create `data/config.json`,
# values in `data/config.json` take priority and persist across restarts.)
# ==============================================================================
IDLE_UNLOAD_SECONDS = 240  # Unload after 240 seconds of inactivity (0 = stay loaded)
HOTKEY = "Ctrl+Shift+Space"  # Manual shortcut to explain highlighted text anytime
AUTO_FLOAT_BUTTON = (
    True  # Show the floating "Explain" button automatically after highlighting text
)
INSTANT_EXPLAIN_MODE = (
    False  # Skip the "Explain" button and open explanations directly on selection
)
FLOAT_BUTTON_TIMEOUT_MS = (
    3500  # Auto-hide the floating button after 3.5 seconds if ignored
)
REQUIRE_IBEAM_CURSOR = (
    True  # Only trigger auto-button when cursor looks like text selection (IDC_IBEAM)
)
GPU_LAYERS = 99  # 99 = GPU acceleration, 0 = CPU-only (0 MB VRAM)
CONTEXT_SIZE = 4096
MODEL_PATH = "models/Qwen3.5-2B-Q4_K_M.gguf"
# ==============================================================================

import argparse
import atexit
import ctypes
from dataclasses import replace
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
from typing import Callable

from scripts.download_llm import MODEL_PRESETS

from .branding import APP_NAME, LEGACY_NAME
from .ai_setup import prepare_ai, probe_model, select_engine
from .setup_job import Choice, SetupJob
from .setup_ui import show_progress
from .autostart import is_autostart_enabled, set_autostart
from .cache_db import DefinitionCache
from .capture import (
    SelectionRequest, capture_selected_text, get_cursor_pos, is_meaningful_selection,
    selection_request, wait_for_copy_cleanup,
)
from .config import (
    APP_ROOT,
    AppConfig,
    ai_preferences,
    DATA_DIR,
    IS_FROZEN,
    is_msix,
    RUNTIME_DIR,
    MODELS_DIR,
    REGISTERED_INSTALL_FOLDER,
    USER_CONFIG_FILE,
    load_config,
    save_user_config,
    update_user_config,
)
from .dictionary import lookup_definition
from . import diagnostics
from .gpu_check import GPU, detect_gpus, engine_backend, list_devices, match_gpu, preferred_gpu
from .language_ui import choose_language
from .hotkey import GlobalHotkeyListener, parse_hotkey
from . import store_safety as safety
from .llm_client import (
    prompt_key, FollowUpHistory, LlamaClient, ReplyTruncated, SelectionTooLong, app_status_reply,
)
from .llm_server import LlamaServerManager
from .mouse_hook import MouseSelectionMonitor
from .popup_ui import MeaningPopupManager
from .protected_storage import ProtectedCache, ProtectedTerms
from .single_instance import ShutdownSignal, SingleInstanceLock
from .tray import TrayController
from .settings_ui import show_settings, refresh_settings


class QuickMeaningApp:
    """Connects capture hooks, SQLite cache, local LLM server, popup UI, and tray."""

    setup_job: SetupJob | None = None
    setup_active = False

    def __init__(self, enable_tray: bool = True) -> None:
        self.config = load_config(
            defaults={
                "idle_unload_seconds": IDLE_UNLOAD_SECONDS,
                "hotkey": HOTKEY,
                "auto_float_button": AUTO_FLOAT_BUTTON,
                "instant_explain_mode": INSTANT_EXPLAIN_MODE,
                "float_button_timeout_ms": FLOAT_BUTTON_TIMEOUT_MS,
                "require_ibeam_cursor": REQUIRE_IBEAM_CURSOR,
                "gpu_layers": GPU_LAYERS,
                "context_size": CONTEXT_SIZE,
                "model_path": ("models/" + MODEL_PRESETS["qwen3.5-4b"]["filename"]
                               if is_msix else MODEL_PATH),
            }
        )
        self._enable_tray = enable_tray
        self._auto_float_enabled = self.config.auto_float_button
        self._instant_explain_enabled = self.config.instant_explain_mode

        self._gpus = detect_gpus() if self.config.ai_enabled else []
        self._gpu_fallback_notice: str | None = None
        if self.config.ai_enabled:
            self._restore_processing_mode()

        self._cache_factory = ProtectedCache
        self._storage_warning = False
        self._cache_lock = threading.Lock()
        self._cache_open_failed = False
        self._cleared_through = 0
        self.cache = None
        if self.config.cache_enabled or self.config.cache_path.is_file():
            try:
                cache = ProtectedCache(self.config.cache_path)
                if self.config.cache_enabled:
                    self.cache = cache
                else:
                    cache.close()  # Protect pre-upgrade data even with caching off.
            except (OSError, sqlite3.Error):
                self._storage_warning = True
                print("Protected cache unavailable. Continuing without caching.")
        saved_terms = ProtectedTerms(DATA_DIR / "saved_terms.db")
        if saved_terms.path.is_file():
            try:
                saved_terms.prepare()
            except (OSError, sqlite3.Error):
                # Retry on access. Dictionary lookups must still work.
                self._storage_warning = True
                print("Could not prepare protected Saved Terms.")
        self.tray: TrayController | None = None
        self.server = LlamaServerManager(
            self.config,
            on_state_change=self._refresh_tray,
            on_idle_unload=self._on_idle_unload,
        )
        self.client = LlamaClient(self.config)

        self._stream_lock = threading.Lock()
        self._capture_lock = threading.Lock()
        self._capture_request: SelectionRequest | None = None
        self._request_counter = 0
        self._requests: dict[int, threading.Event] = {}
        self._generation_lock = threading.Lock()
        self._shutdown_lock = threading.Lock()
        self._model_lock = threading.Lock()
        self._is_shutting_down = False
        self._model_switch_status: str | None = None
        self._switch_cancel = threading.Event()

        self.popup = MeaningPopupManager(
            on_close_request=self._cancel_card,
            on_float_click=self._on_float_button_clicked,
            on_retry_request=self._handle_retry_request,
            on_setup_ai=self._request_ai_setup,
            ai_action=self._ai_action,
            ai_miss_message=self._ai_miss_message,
            on_follow_up=self._handle_follow_up,
            saved_terms=saved_terms,
            float_timeout_ms=self.config.float_button_timeout_ms,
        )
        self.hotkey_listener = GlobalHotkeyListener(
            hotkey_str=self.config.hotkey,
            callback=self._on_hotkey_triggered,
            on_key_down=self.popup.post_dismiss_on_key,
            ask_hotkey=self._ask_shortcut(),
            additional_hotkey=self._selection_shortcut(),
            on_conflicts=lambda failed: self.popup.post_callback(
                lambda: self._shortcut_status_changed(failed)),
        )
        self.mouse_monitor = MouseSelectionMonitor(
            on_selection_candidate=self._on_selection_candidate,
            on_dismiss=self._dismiss_capture,
            on_button_down=self.popup.post_dismiss_on_input,
            is_selection_enabled=lambda: self._auto_float_enabled,
            require_ibeam=self.config.require_ibeam_cursor,
        )

        if self._enable_tray:
            self.tray = TrayController(
                get_mode=self.selection_mode,
                select_mode=self._set_selection_mode,
                ai_status=self._tray_ai_status,
                open_settings=lambda: self.popup.post_callback(lambda: show_settings(self)),
                open_saved_terms=self.popup.post_open_saved_terms,
                on_exit=lambda: self.popup.post_callback(self._exit_requested),
            )

    def start(self, test_term: str | None = None, *, onboarding: Choice | None = None) -> None:
        """Start watchdog, hotkey/mouse hooks, tray icon, and enter UI loop."""
        self.server.start_watchdog()
        hotkey_active = True
        try:
            self.hotkey_listener.start()
        except RuntimeError as err:
            hotkey_active = False
            print(f"[warning] {err} Auto floating button will still run normally.")
        self.mouse_monitor.start()
        if self.tray is not None:
            self.tray.start()

        print("=" * 64)
        print(f"{APP_NAME} — Running")
        print(
            f"  Auto Selection    : {'ON' if self._auto_float_enabled else 'PAUSED'} "
            f"(IBEAM filter={'ON' if self.config.require_ibeam_cursor else 'OFF'})"
        )
        print(
            f"  Instant Explain    : {'ON (direct popup)' if self._instant_explain_enabled else 'OFF (manual lookup)'}"
        )
        print(
            f"  Manual Hotkey     : {self.config.hotkey if hotkey_active else 'DISABLED (conflict)'}"
        )
        print(
            f"  SQLite Cache      : {'ON' if self.cache else 'OFF'} "
            f"({self.cache.count() if self.cache else 0} saved)"
        )
        print(f"  Model             : {self.config.model_path.name}")
        if self._gpu_fallback_notice:
            print(f"  Compute Mode      : CPU-only ({self._gpu_fallback_notice})")
        elif self.config.gpu_layers > 0:
            gpu_label = self.config.gpu_name
            print(
                f"  Compute Mode      : GPU ({gpu_label}, ngl={self.config.gpu_layers})"
            )
        else:
            print("  Compute Mode      : CPU-only (0 MB VRAM)")
        print(f"  Idle VRAM Unload  : {self.config.idle_unload_seconds}s")
        if not is_msix:
            print(f"  Windows Auto-Start: {'ON' if is_autostart_enabled() else 'OFF'}")
        print("  System Tray       : Right-click tray icon for controls & exit.")
        print("=" * 64)

        # Keep normal launches silent. A failed data migration still needs attention.
        if self._storage_warning and self.tray is not None and self.config.tray_notifications:
            self.tray.notify("Could not protect some local data. Older entries may still be "
                             "unencrypted. Restart TxtSense to retry.")

        if onboarding is not None:
            if onboarding.preset != "skip":
                self._start_setup(onboarding)
            show_progress(self, welcome=True)

        if test_term:
            x, y = get_cursor_pos()
            self._start_lookup(test_term, x, y)

        try:
            self.popup.run_mainloop()
        finally:
            self.shutdown()

    def _exit_requested(self):
        if self.setup_active:
            from tkinter import messagebox
            if not messagebox.askokcancel(
                "Quit TxtSense?", "Quitting stops AI setup. Retry from Local AI in Settings. "
                "Incomplete downloads will start over.", parent=self.popup.root,
            ):
                return
        threading.Thread(target=self.shutdown, name="TrayExit").start()

    def shutdown(self) -> None:
        """Cleanly stop tray, hooks, streams, SQLite cache, and llama-server."""
        with self._shutdown_lock:
            if self._is_shutting_down:
                return
            self._is_shutting_down = True
            self._switch_cancel.set()
            if self.setup_active:
                self.setup_job.cancelled.set()

        self._dismiss_capture()
        self._cancel_active_stream()
        self.mouse_monitor.stop()
        self.hotkey_listener.stop()
        if not wait_for_copy_cleanup():
            print("[capture] Timed out waiting for clipboard cleanup during shutdown.")
        if self.tray is not None:
            self.tray.stop()
        if self.setup_job is not None:
            self.setup_job.thread.join()
        self.server.shutdown()
        with self._cache_lock:
            if self.cache is not None:
                self.cache.close()
        self.popup.stop()

    # -----------------------------------------------------------------------
    # Tray actions
    # -----------------------------------------------------------------------
    def _choose_language(self) -> None:
        def save(code: str) -> None:
            with self._model_lock:
                update_user_config({"explanation_language": code})
                self.config.explanation_language = code
            self._refresh_tray()

        choose_language(self.popup.root, self.config.explanation_language, save)

    def _check_updates(self) -> None:
        if is_msix:
            return
        from .updates import check_updates

        threading.Thread(target=check_updates, args=(self.popup,), daemon=True).start()

    def _on_idle_unload(self, idle_elapsed: float) -> None:
        if self.tray is not None and self.config.tray_notifications:
            target = "GPU VRAM" if self.config.gpu_layers > 0 else "memory"
            self.tray.notify(
                f"Model unloaded after {int(idle_elapsed)}s idle to free {target}."
            )

    def selection_mode(self) -> str:
        if not self._auto_float_enabled:
            return "paused"
        return "instant" if self._instant_explain_enabled else "float_button"

    def _shortcut_status_changed(self, failed: tuple[str, ...]) -> None:
        if self._is_shutting_down or failed != self.hotkey_listener.conflicts:
            return
        if failed and self.tray and self.config.tray_notifications:
            self.tray.notify("Unavailable shortcuts: " + ", ".join(failed) +
                             ". Open Settings → General → Advanced settings to change them.")
        self._refresh_tray()

    def _tray_ai_status(self) -> str:
        if self.hotkey_listener.conflicts:
            return "Shortcut unavailable · Open settings"
        if self.setup_active:
            progress = self.setup_job.progress
            if progress.total:
                return f"AI download {progress.fraction:.0f}%"
            return "Setting up AI…"
        if self._model_switch_status:
            return "AI busy"
        if not self.config.ai_enabled:
            return "AI off"
        if self._ai_action():
            return "AI needs setup"
        return "Model loaded" if self.server.is_running() else "Model unloaded"

    def _refresh_tray(self) -> None:
        if self.tray is not None:
            self.tray.refresh()
            self.popup.post_callback(lambda: refresh_settings(self.popup.root))

    def _set_selection_mode(self, mode: str) -> None:
        """Switch between 'float_button', 'instant', and 'paused' selection modes."""
        if mode == "float_button":
            self._auto_float_enabled = True
            self._instant_explain_enabled = False
            print("[tray] Selection mode: Show buttons on text selection.")
            if self.tray is not None and self.config.tray_notifications:
                self.tray.notify("Selection buttons on. Highlight text to see them.")
        elif mode == "instant":
            self._auto_float_enabled = True
            self._instant_explain_enabled = True
            print("[tray] Selection mode: Instant Explain ON (direct popup).")
            if self.tray is not None and self.config.tray_notifications:
                self.tray.notify(
                    "Instant Explain Mode ON — selecting text opens explanations directly."
                )
        elif mode == "paused":
            self._auto_float_enabled = False
            self._instant_explain_enabled = False
            print(
                f"[tray] Selection mode: Paused (hotkey {self.config.hotkey} still active)."
            )
            if self.tray is not None and self.config.tray_notifications:
                self.tray.notify(
                    "Keyboard shortcuts only. Check unavailable shortcuts in Settings."
                    if self.hotkey_listener.conflicts else
                    f"Keyboard shortcuts only. Press {self.config.hotkey} to explain selected text."
                )
        else:
            return

        self._dismiss_capture()
        self.config.auto_float_button = self._auto_float_enabled
        self.config.instant_explain_mode = self._instant_explain_enabled
        try:
            with self._model_lock:
                update_user_config({"auto_float_button": self._auto_float_enabled,
                                    "instant_explain_mode": self._instant_explain_enabled})
        except (OSError, ValueError):
            if self.tray is not None:
                self.tray.notify("Could not save the selection mode. It will apply until you exit.")
        self._refresh_tray()

    def _selection_shortcut(self) -> tuple[str, Callable[[], None]] | None:
        key = self.config.selection_toggle_hotkey
        if not key:
            return None
        try:
            toggle = parse_hotkey(key)
        except ValueError as error:
            print(f"[warning] {error}")
            return None
        # Reserve custom lookup shortcuts even when Ask is temporarily disabled.
        for binding in (self.config.hotkey, self.config.ask_hotkey):
            try:
                if toggle == parse_hotkey(binding):
                    print(f"[warning] Selection toggle '{key}' conflicts with a lookup shortcut.")
                    return None
            except ValueError:
                continue
        return key, self._toggle_selection_buttons

    def _toggle_selection_buttons(self) -> None:
        # Either mouse mode pauses immediately. Resume with buttons, never Instant Explain.
        self._set_selection_mode("paused" if self._auto_float_enabled else "float_button")

    def _ai_action(self) -> str | None:
        """Return the recovery action for the popup and tray, or None when ready."""
        if not self.config.ai_enabled:
            return "View progress" if self.setup_active else "Set up AI"
        if not self.config.model_path.is_file():
            return "Locate model"
        if not self.config.server_exe.is_file():
            return "Set up AI"
        return None

    def _ai_miss_message(self, language: str = "en") -> str:
        if self.config.ai_enabled:
            if not self.config.model_path.is_file():
                return "Model missing. Locate the file or choose another model."
            return "The AI engine is missing. Open setup to restore it."
        if self.setup_active:
            return "Local AI is being set up. Try again when it’s ready."
        if language != "en":
            return "Enable local AI for other explanation languages. The offline dictionary is English only."
        message = "No dictionary entry found."
        with self._model_lock:
            if not self.config.ai_hint_seen:
                self.config.ai_hint_seen = True
                message += "\n\nSet up AI to explain unfamiliar words and sentences."
                try:
                    update_user_config({"ai_hint_seen": True})
                except (OSError, ValueError) as error:
                    print(f"Could not save AI hint preference: {error}")
        return message

    def _request_ai_setup(
        self, *, enable_gpu: GPU | None = None, add_model: bool = False, locate: Path | None = None,
    ) -> None:
        if self.setup_active:
            self.popup.post_callback(lambda: show_progress(self))
            return
        with self._shutdown_lock:
            if self._is_shutting_down or self._model_switch_status is not None:
                return
            self._model_switch_status = "Choosing model…"
        self._refresh_tray()
        self.popup.post_setup_ai(lambda: self._open_ai_setup(enable_gpu, add_model, locate))

    def _open_ai_setup(self, enable_gpu: GPU | None, add_model: bool, locate: Path | None) -> None:
        from .first_run import run_first_setup

        try:
            initial = load_config(prepare_environment=False).cache_enabled
            choice = run_first_setup(
                replace(self.config, cache_enabled=initial), parent=self.popup.root,
                enable_gpu=enable_gpu, add_model=add_model, locate=locate, devices=self._gpus or None,
            )
        finally:
            self._model_switch_status = None
            self._refresh_tray()
        if choice is not None:
            # Leave the options window completely before starting the transfer.
            self.popup.post_callback(lambda: self._start_setup(choice, initial, display=True))

    def _request_cuda(self, job: SetupJob, *, queue=True):
        """A completion-screen request belongs to this model, even if the window closes."""
        with self._shutdown_lock:
            if (self._is_shutting_down or job is not self.setup_job or not job.cuda_offer
                    or job.cancelled.is_set()):
                return
            if self.setup_active or job.progress.phase == "working":
                job.cuda_queued = queue
                return
            if not queue or job.progress.phase != "ready" or self._model_switch_status:
                return
            choice = Choice("local", self.config.model_path, automatic=False, gpu=job.cuda_offer,
                            cuda=True, cuda_upgrade=True)
        self._start_setup(choice)

    def _start_setup(self, choice: Choice, initial_cache=None, *, display=False):
        if initial_cache is None and not choice.cuda_upgrade:
            initial_cache = self.config.cache_enabled

        def validate(job, candidate, devices):
            # Leave the old model usable throughout download. Wait for its last token
            # before freeing VRAM. The dictionary never takes this lock.
            with self._generation_lock:
                job.report("Checking the model on this PC…")
                self.server.unload("Checking a new model")
                probe_model(candidate, APP_ROOT, job.cancelled)
                job.report("Activating local AI…")
                self._apply_ai(candidate, setup_cache=initial_cache, job=job, devices=devices)

        with self._shutdown_lock:
            if self._is_shutting_down or self._model_switch_status:
                return
            if choice.cuda_upgrade and (not self.config.ai_enabled or choice.path != self.config.model_path
                                        or (self.config.gpu_layers and self.config.gpu_device.startswith("CUDA"))):
                return
            self._model_switch_status = "Setting up AI…"
            job = SetupJob(choice, self.config, validate, self._setup_finished)
            self.setup_job = job
            self.setup_active = True
            job.thread.start()
        self._refresh_tray()
        self.popup.post_callback(self.popup.refresh_ai_actions)
        if display:
            show_progress(self)

        def tick():
            if self.setup_job is job and self.setup_active and not self._is_shutting_down:
                if self.tray:
                    self.tray.refresh()
                window = self.popup.root.children.get("settings")
                if window is not None and window.index == 1:
                    window.refresh()
                self.popup.root.after(500, tick)

        self.popup.post_callback(tick)

    def cancel_setup(self):
        with self._shutdown_lock:
            if self.setup_active:
                self.setup_job.cancelled.set()

    def _setup_finished(self, job):
        with self._shutdown_lock:
            if job is not self.setup_job:
                return
            self.setup_active = False
            self._model_switch_status = None
            if self._is_shutting_down:
                return
        if job.cuda_queued and job.progress.phase == "ready":
            self._request_cuda(job)
            if self.setup_job is not job:
                return
        self._refresh_tray()
        self.popup.post_callback(self.popup.refresh_ai_actions)
        if self.tray and self.config.tray_notifications:
            self.tray.notify(job.progress.message)

    def _apply_ai(self, candidate: AppConfig, *, setup_cache: bool | None = None,
                  job: SetupJob | None = None, devices=None) -> None:
        """Commit only AI preferences, preserving tray edits made during setup."""
        with self._model_lock, self._shutdown_lock:
            if job is not None:
                if self._is_shutting_down or self.setup_job is not job or job.cancelled.is_set():
                    raise InterruptedError()
            elif self._is_shutting_down:
                return
            else:
                self._cancel_active_stream()
                self.popup.post_close_streams(self._request_counter)
            self.server.unload("AI settings changed")
            changes = ai_preferences(candidate)
            if setup_cache is not None:
                current = load_config(prepare_environment=False).cache_enabled
                if current == setup_cache:
                    changes["cache_enabled"] = candidate.cache_enabled
            update_user_config(changes)
            if "cache_enabled" in changes:
                self.config.cache_enabled = candidate.cache_enabled
                self._cache_open_failed = False
            self.config.ai_enabled = candidate.ai_enabled
            self.config.model_path = candidate.model_path
            self.config.known_models = candidate.known_models
            self.config.manual_models = candidate.manual_models
            self.config.server_exe = candidate.server_exe
            self.config.gpu_layers = candidate.gpu_layers
            self.config.gpu_name = candidate.gpu_name
            self.config.gpu_device = candidate.gpu_device
            self.server.gpu_verified = False
            self._gpu_fallback_notice = None
            if job is not None:
                self._gpus = devices
                self.setup_active = False
            elif candidate.ai_enabled and (not self._gpus or (candidate.gpu_layers and self._selected_gpu() is None)):
                self._gpus = detect_gpus()
        self.hotkey_listener.set_ask_hotkey(self._ask_shortcut())
        self._refresh_tray()

    def _disable_ai(self) -> None:
        self._run_model_action("Disabling AI…", lambda: self._apply_ai(
            replace(self.config, ai_enabled=False, gpu_layers=0),
        ))

    def unload_model(self) -> None:
        def unload():
            # A manual unload must also wait for in-flight answers and Ask warm-up.
            with self._generation_lock:
                self.server.unload("manual")

        self._run_model_action("Unloading model…", unload)

    def _run_model_action(self, status: str, action: Callable[[], None]) -> None:
        with self._shutdown_lock:
            if self._is_shutting_down or self._model_switch_status:
                return
            self._model_switch_status = status
        self._refresh_tray()

        def run():
            try:
                action()
            except (OSError, ValueError, subprocess.TimeoutExpired):
                if self.tray is not None:
                    self.tray.notify("Could not change local AI settings. Please try again.")
            finally:
                self._model_switch_status = None
                self._refresh_tray()

        threading.Thread(target=run, name="ModelAction").start()

    def _restore_processing_mode(self) -> None:
        server = self.config.server_exe
        if not self.config.gpu_layers:
            if engine_backend(server) != "cpu":
                self._use_cpu_fallback()
            return

        gpu = preferred_gpu(self.config, self._gpus)
        if gpu and gpu.backend == "cuda" and (is_msix or server.parent in (RUNTIME_DIR / "cuda", RUNTIME_DIR)):
            from . import store_cuda
            if not store_cuda.ready(server.parent):
                self._use_cpu_fallback()
                return
        if gpu and server.is_file() and engine_backend(server) == gpu.backend:
            try:
                actual = match_gpu(list_devices(server), gpu.name, gpu.device)
            except (OSError, subprocess.TimeoutExpired):
                actual = None
            if actual:
                self.config.gpu_name, self.config.gpu_device = actual.name, actual.device
                return
        diagnostics.record_failure(self.config, "device")
        self._use_cpu_fallback()

    def _selected_gpu(self) -> GPU | None:
        return preferred_gpu(self.config, self._gpus) if self.config.gpu_layers else None

    def _use_cpu_fallback(self) -> None:
        # A temporary failure must not overwrite the user's saved GPU preference.
        if self.config.gpu_layers:
            self._gpu_fallback_notice = "GPU unavailable. Using CPU for now"
        self.config.gpu_layers = 0
        try:
            cpu = select_engine(self.config, APP_ROOT, None, print)
            self.config.server_exe = cpu.server_exe
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            print(f"Could not restore CPU engine: {error}")
            self.config.server_exe = RUNTIME_DIR / "cpu" / "llama-server.exe"
            self._gpu_fallback_notice = "Set up AI to restore the CPU engine"

    def _switch_mode(self, gpu: GPU | None) -> None:
        if self._ai_action() or self._model_switch_status:
            return
        if gpu == self._selected_gpu() and not self._gpu_fallback_notice:
            return
        if gpu and gpu.backend == "cuda":
            from . import store_cuda
            if not store_cuda.installed(APP_ROOT):
                self._request_ai_setup(enable_gpu=gpu)
                return
        self._start_switch(self.config.model_path, gpu, mode_only=True)

    def autostart_enabled(self) -> bool:
        if is_msix:
            from . import store_startup
            return store_startup.enabled()
        return is_autostart_enabled()

    def _toggle_autostart(self) -> None:
        if is_msix:
            from . import store_startup
            message = store_startup.toggle_message()
            if self.tray is not None:
                self.tray.notify(message)
            return
        new_state = not is_autostart_enabled()
        try:
            set_autostart(new_state)
        except OSError as err:
            print(f"[tray] Could not update Windows Auto-Start: {err}")
            if self.tray is not None and self.config.tray_notifications:
                self.tray.notify(f"Could not update Windows Auto-Start: {err}")
            return
        print(f"[tray] Windows Auto-Start {'ENABLED' if new_state else 'DISABLED'}.")
        if self.tray is not None and self.config.tray_notifications:
            if new_state:
                self.tray.notify(
                    "Windows Auto-Start enabled (starts quietly in tray on boot)."
                )
            else:
                self.tray.notify("Windows Auto-Start disabled.")

    def _open_config_file(self) -> None:
        if is_msix:
            return
        if not USER_CONFIG_FILE.exists():
            with self._model_lock:
                save_user_config(self.config)
        os.startfile(str(USER_CONFIG_FILE))

    def _switch_model(self, model_path: Path) -> None:
        if not model_path.is_file():
            self._request_ai_setup(locate=model_path)
            return
        self._start_switch(model_path, self._selected_gpu(), mode_only=False)

    def _start_switch(self, model_path: Path, gpu: GPU | None, *, mode_only: bool) -> None:
        with self._shutdown_lock:
            if self._is_shutting_down or self._model_switch_status is not None:
                return
            if not mode_only and model_path == self.config.model_path and not self._ai_action():
                return
            self._model_switch_status = "Changing mode…" if mode_only else f"Preparing {model_path.name}…"
        self._refresh_tray()
        threading.Thread(
            target=self._prepare_model_switch, args=(model_path, gpu, mode_only), name="ModelSwitch",
        ).start()

    def _prepare_model_switch(self, model_path: Path, gpu: GPU | None, mode_only: bool) -> None:
        def report(_message: str, *_progress: int) -> None:
            if self._switch_cancel.is_set():
                raise InterruptedError("The app is closing.")

        try:
            if mode_only:
                candidate = select_engine(self.config, APP_ROOT, gpu, report)
            else:
                self._cancel_active_stream()
                self.popup.post_close_streams(self._request_counter)
                self.server.unload("model switch")
                candidate = prepare_ai(
                    self.config, APP_ROOT, "local", model_path, gpu, report, self._switch_cancel,
                )
            self._apply_ai(candidate)
        except Exception as error:
            if not self._is_shutting_down:
                print(f"[model] Could not switch to {model_path}: {error}")
                if self.tray is not None:
                    self.tray.notify("Could not change processing mode. Check Settings → Local AI." if mode_only
                                     else f"Could not load {model_path.name}. Check the file in Settings → Local AI.")
        finally:
            self._model_switch_status = None
            self._refresh_tray()

    # -----------------------------------------------------------------------
    # Lookup, streaming, and cache orchestration
    # -----------------------------------------------------------------------
    def _cancel_card(self, card_id: int) -> None:
        with self._stream_lock:
            event = self._requests.pop(card_id, None)
            if event:
                event.set()

    def _cancel_active_stream(self) -> None:
        with self._stream_lock:
            for event in self._requests.values():
                event.set()
            self._requests.clear()

    def _next_request(self, previous: int | None = None) -> tuple[int, threading.Event]:
        with self._stream_lock:
            if previous is not None:
                event = self._requests.pop(previous, None)
                if event:
                    event.set()
            self._request_counter += 1
            event = threading.Event()
            self._requests[self._request_counter] = event
            return self._request_counter, event

    def _dismiss_capture(self) -> None:
        with self._capture_lock:
            if self._capture_request is not None:
                self._capture_request.cancelled.set()
            self.popup.post_hide_float_button()

    def _on_selection_candidate(self, x: int, y: int, hwnd: int) -> None:
        if self._auto_float_enabled and not self.popup.setup_open:
            self._start_capture(hwnd, x, y, automatic=True)

    def _ask_shortcut(self):
        return (self.config.ask_hotkey, self._on_ask_hotkey) if self.config.ai_enabled else None

    def _warm_model(self) -> None:
        # Independent of the card request so submitting mid-load never restarts the server.
        try:
            with self._generation_lock, self._model_lock:
                if not self._is_shutting_down and not self._ai_action():
                    with self.server.use():
                        self.server.ensure_running(cancelled=self._switch_cancel)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            # Submission uses the regular startup recovery and CPU fallback path.
            print(f"[ask] Warm-up failed: {error}")

    def _on_ask_hotkey(self, hwnd: int) -> None:
        if self.popup.setup_open or self._ai_action():
            return
        x, y = get_cursor_pos()
        if self.popup.ask_from_active(hwnd, self._open_ask):
            threading.Thread(target=self._warm_model, daemon=True).start()
        else:
            self._start_capture(hwnd, x, y, automatic=False, ask=True)

    def _open_ask(self, term: str, x: int, y: int, original: str) -> None:
        req_id, _ = self._next_request()
        self.popup.post_open_card(req_id, term, x, y, "", original, self.config.explanation_language, ask=True)

    def _on_float_button_clicked(self, request: SelectionRequest, x: int, y: int, ask: bool = False) -> None:
        with self._capture_lock:
            if (
                request is not self._capture_request or request.started
                or self._is_shutting_down or not self._auto_float_enabled
                or self._instant_explain_enabled or not request.still_current()
            ):
                return
            if ask and self._ai_action():
                self._request_ai_setup()
                return
            self._launch_capture(request, x, y, automatic=True, ask=ask)

    def _on_hotkey_triggered(self, hwnd: int) -> None:
        if self.popup.setup_open or self.popup.post_dismiss_on_input():
            return
        x, y = get_cursor_pos()
        self._start_capture(hwnd, x, y, automatic=False)

    def _start_capture(self, hwnd: int, x: int, y: int, *, automatic: bool, ask: bool = False) -> None:
        request = selection_request(hwnd, self.config.excluded_processes)
        if request is None:
            return
        with self._capture_lock:
            if (
                self._is_shutting_down or (automatic and not self._auto_float_enabled)
                or not request.still_current()
            ):
                return
            if self._capture_request is not None:
                self._capture_request.cancelled.set()
            self._capture_request = request
            if automatic and not self._instant_explain_enabled:
                self.popup.post_show_float_button(request, x, y)
            else:
                self.popup.post_hide_float_button()
                self._launch_capture(request, x, y, automatic, ask)

    def _launch_capture(self, request: SelectionRequest, x: int, y: int, automatic: bool, ask: bool = False) -> None:
        """Start capture while the caller holds the request lock."""
        request.started = True
        if ask:
            threading.Thread(target=self._warm_model, daemon=True).start()
        threading.Thread(
            target=self._capture_selection, args=(request, x, y, automatic, ask),
            name="SelectionCapture", daemon=True,
        ).start()

    def _capture_selection(self, request: SelectionRequest, x: int, y: int, automatic: bool, ask: bool = False) -> None:
        selection, reason = capture_selected_text(
            self.config.excluded_processes, request=request,
            clipboard_hwnd=self.popup.clipboard_hwnd,
        )
        with self._capture_lock:
            if request is not self._capture_request or not request.still_current():
                return
            if not selection:
                if reason == "no_selection" and (not automatic or not self._instant_explain_enabled):
                    req_id, _ = self._next_request()
                    self.popup.post_notice(req_id, APP_NAME, "No highlighted text detected.", x, y)
                return
            if automatic and not self._auto_float_enabled:
                return
            if automatic and self._instant_explain_enabled and not is_meaningful_selection(selection.lookup_text):
                return
            if ask:
                self._open_ask(selection.lookup_text, x, y, selection.original_text)
                return
            self._start_lookup(selection.lookup_text, x, y, selection.original_text)

    def _handle_retry_request(self, term: str, previous: int | None = None,
                              language: str = "en") -> int | None:
        if self._ai_action():
            self._request_ai_setup()
            return None
        req_id, cancel_event = self._next_request(previous)
        threading.Thread(
            target=self._run_stream_worker,
            args=(req_id, term, cancel_event),
            kwargs={"retry_with_ai": True, "language": language},
            daemon=True,
        ).start()
        return req_id

    def _handle_follow_up(
        self, req_id: int, term: str, answer: str, question: str, history: FollowUpHistory, language: str,
        initial_question: str = "",
    ) -> int | None:
        if self._ai_action():
            self._request_ai_setup()
            return None
        request_id, cancel_event = self._next_request(req_id)
        threading.Thread(
            target=self._run_stream_worker,
            args=(request_id, term, cancel_event),
            kwargs={"follow_up": (answer, question), "initial_question": initial_question,
                    "history": history, "language": language},
            daemon=True,
        ).start()
        return request_id

    def _start_lookup(self, term: str, x: int, y: int, original_text: str | None = None) -> None:
        req_id, cancel_event = self._next_request()
        language = self.config.explanation_language
        self.popup.post_open_card(req_id, term, x, y, "Looking up...", original_text, language)
        threading.Thread(
            target=self._run_stream_worker,
            args=(req_id, term, cancel_event),
            kwargs={"language": language},
            daemon=True,
        ).start()

    def _lookup_cache(self):
        # Called on a worker. AI setup can enable caching without a restart.
        with self._cache_lock:
            if not self.config.cache_enabled or self._is_shutting_down or self._cache_open_failed:
                return None
            if self.cache is None:
                try:
                    self.cache = self._cache_factory(self.config.cache_path)
                except (OSError, sqlite3.Error):
                    self._cache_open_failed = True
                    return None
            return self.cache

    def cache_storage(self, *, clear=False) -> tuple[int, int]:
        """Inspect or clear retained entries independently of the lookup preference."""
        with self._cache_lock:
            if self.cache is None:
                stats = DefinitionCache.stored_entries(self.config.cache_path, clear=clear)
            else:
                if clear:
                    self.cache.clear()
                stats = self.cache.count(), self.cache.size_bytes()
            if clear:
                # Include requests already queued but not yet generating.
                with self._stream_lock:
                    self._cleared_through = self._request_counter
            self._cache_open_failed = False
            return stats

    def _run_stream_worker(
        self,
        req_id: int,
        term: str,
        cancel_event: threading.Event,
        *,
        language: str | None = None,
        retry_with_ai: bool = False,
        follow_up: tuple[str, str] | None = None,
        history: FollowUpHistory = (),
        initial_question: str = "",
    ) -> None:
        """Check the dictionary and AI cache before starting the local model."""
        try:
            if cancel_event.is_set():
                return
            use_lookup_sources = not retry_with_ai and follow_up is None
            language = language or self.config.explanation_language
            if use_lookup_sources and language == "en":
                definition = lookup_definition(term)
                if cancel_event.is_set():
                    return
                if definition:
                    self.popup.post_lookup_result(req_id, definition, "Dictionary", source="Dictionary")
                    return

            with self._model_lock:
                model_path = self.config.model_path
            # Keep legacy keys for managed models and distinguish external files with identical names.
            model_name = model_path.name
            cache_key = model_name if model_path.parent == MODELS_DIR else os.path.normcase(str(model_path))
            cache_key += "|" + prompt_key(term, language)
            prompt = term if follow_up is None else follow_up[1]
            source = next(
                (
                    preset["name"] for preset in MODEL_PRESETS.values()
                    if MODELS_DIR / preset["filename"] == model_path
                ),
                model_path.stem,
            )
            status_reply = app_status_reply(prompt)
            if status_reply is not None:
                source = APP_NAME
            cache = self._lookup_cache() if follow_up is None else None
            if cache is not None and use_lookup_sources:
                cached = cache.get(term, cache_key)
                if cancel_event.is_set():
                    return
                if cached and not safety.flagged(cached):
                    # Update only our old built-in status message, never user or model text.
                    if status_reply and cached == status_reply.replace(APP_NAME, LEGACY_NAME):
                        cached = status_reply
                    self.popup.post_lookup_result(req_id, cached, "Cached AI", source=source)
                    return

            if self._ai_action():
                self.popup.post_ai_miss(req_id)
                return

            collected: list[str] = []

            def restart_reply() -> None:
                collected.clear()
                self.popup.post_begin_stream(req_id)
                self.popup.post_status(req_id, "Retrying...")

            if self._generation_lock.locked():
                self.popup.post_status(req_id, "Waiting for AI...")
            with self._generation_lock, self.server.use():
                with self._model_lock:
                    if cancel_event.is_set():
                        return
                    if model_path != self.config.model_path:
                        self.popup.post_lookup_result(req_id, "Model changed. Please try again.", "TxtSense")
                        return

                    def start_server() -> None:
                        self.server.ensure_running(
                            status_callback=lambda msg: self.popup.post_status(req_id, msg),
                            cancelled=cancel_event,
                        )

                    try:
                        start_server()
                    except (OSError, RuntimeError, subprocess.TimeoutExpired):
                        if cancel_event.is_set() or not self.config.gpu_layers:
                            raise
                        self.server.unload("GPU startup failed")
                        self._use_cpu_fallback()
                        self._refresh_tray()
                        if self.tray and self.config.tray_notifications:
                            self.tray.notify(self._gpu_fallback_notice)
                        start_server()
                if cancel_event.is_set():
                    return

                if use_lookup_sources:
                    self.popup.post_begin_stream(req_id)
                self.popup.post_status(req_id, "Streaming...")
                if follow_up is None:
                    tokens = self.client.stream_explanation(term, cancel_event, language=language, on_retry=restart_reply)
                else:
                    answer, question = follow_up
                    tokens = self.client.stream_follow_up(
                        term, answer, question, cancel_event, initial_question=initial_question,
                        history=history, language=language, on_retry=restart_reply,
                    )
                for token in tokens:
                    if cancel_event.is_set():
                        return
                    collected.append(token)
                    self.popup.post_token(req_id, token)

            if not cancel_event.is_set():
                full_answer = "".join(collected).strip()
                if not full_answer:
                    raise RuntimeError("The model returned an empty answer.")
                if cache is not None:
                    with self._cache_lock:
                        if (req_id > self._cleared_through and self.config.cache_enabled
                                and not cancel_event.is_set()):
                            cache.put(term, cache_key, full_answer)
                    self._refresh_tray()
                self.popup.post_done(req_id, source=source)

        except safety.AnswerWithheld:
            if not cancel_event.is_set():
                self.popup.post_error(req_id, "TxtSense stopped this answer because it matched "
                                      "a safety filter. Try rephrasing your question.")
                self.popup.post_status(req_id, "Answer withheld")
        except ReplyTruncated:
            if not cancel_event.is_set():
                message = "Incomplete answer. The AI reached its reply limit."
                self.popup.post_error(req_id, message)
                self.popup.post_status(req_id, "Incomplete answer")
        except SelectionTooLong as err:
            if not cancel_event.is_set():
                self.popup.post_error(req_id, str(err))
        except Exception:
            if not cancel_event.is_set():
                self.popup.post_error(req_id, "Local AI could not complete this request. Check your model and try again.")


def _prepare_background_logs(data: Path) -> None:
    """Discard background output and clean up old or interrupted sessions."""
    for name in ("app.log", "llama-server.log", "ai-setup.log"):
        try:
            (data / name).unlink(missing_ok=True)
        except OSError:
            pass
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _launch_process(command: list[str], folder: Path) -> None:
    subprocess.Popen(
        command,
        cwd=folder,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"} if IS_FROZEN else None,
    )


def main() -> int:
    if is_msix:
        raise RuntimeError("Use the MSIX launcher.")
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument(
        "--test-term",
        type=str,
        default=None,
        help="Optional word/phrase to open and explain immediately on startup",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="Run without the Windows system tray icon",
    )
    parser.add_argument(
        "--autostart",
        action="store_true",
        help="Launched automatically on Windows boot (starts silently in tray; model unloaded)",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Suppress the already-running message",
    )
    args = parser.parse_args()

    if IS_FROZEN and REGISTERED_INSTALL_FOLDER and USER_CONFIG_FILE.is_file():
        from .install_location import installed_executable
        from .updates import offer_upgrade

        running = Path(sys.executable).resolve()
        try:
            target = installed_executable(REGISTERED_INSTALL_FOLDER).resolve()
        except OSError as error:
            if not args.autostart:
                ctypes.windll.user32.MessageBoxW(None, str(error), APP_NAME, 0x10)
            return 1
        if running != target:
            if args.autostart:
                return 0
            app_file = offer_upgrade(running, REGISTERED_INSTALL_FOLDER, SingleInstanceLock(None))
            if app_file:
                _launch_process([str(app_file)], app_file.parent)
            return 0

    try:
        cfg_preview = load_config(prepare_environment=not IS_FROZEN)
    except (OSError, TypeError, ValueError, AttributeError):
        if not args.autostart:
            ctypes.windll.user32.MessageBoxW(None, "Could not read settings. Check data/config.json "
                                            "in your installation folder. Your files have been kept.", APP_NAME, 0x10)
        return 1
    has_saved_settings = USER_CONFIG_FILE.is_file()
    # A missing external drive or engine should still allow dictionary lookups.
    needs_setup = IS_FROZEN and not has_saved_settings
    if (needs_setup or cfg_preview.onboarding_pending) and args.autostart:
        return 0

    instance_lock = SingleInstanceLock(None if needs_setup else cfg_preview.pid_path)
    if not instance_lock.acquire():
        msg = f"{APP_NAME} is already running in your system tray."
        print(msg)
        if not args.autostart and not args.no_notify and sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(
                None,
                msg,
                APP_NAME,
                0x00000040,  # MB_ICONINFORMATION | MB_OK
            )
        return 0

    atexit.register(instance_lock.release)
    if not needs_setup:
        _prepare_background_logs(DATA_DIR)

    if REGISTERED_INSTALL_FOLDER is not None and has_saved_settings:
        from .install_location import UNINSTALLER_NAME, install_executable

        uninstaller = REGISTERED_INSTALL_FOLDER / UNINSTALLER_NAME
        if not uninstaller.exists():
            try:
                install_executable(Path(sys.executable), uninstaller)
            except OSError as error:
                print(f"Could not restore {UNINSTALLER_NAME}: {error}")

    if needs_setup:
        from .first_run import run_first_setup
        from .install_location import installed_executable

        folder = run_first_setup(cfg_preview, choose_folder=True)
        instance_lock.release()
        if folder is not None:
            _launch_process([str(installed_executable(folder)), *sys.argv[1:]], folder)
        return 0

    onboarding = None
    if IS_FROZEN and cfg_preview.onboarding_pending:
        from .first_run import first_choice
        onboarding = first_choice(cfg_preview)
        if onboarding is None:
            return 0

    shutdown_signal = ShutdownSignal()
    shutdown_signal.create()

    app = QuickMeaningApp(enable_tray=not args.no_tray)

    def _watch_shutdown_event() -> None:
        if shutdown_signal.wait_for_signal():
            print("[app] Clean shutdown requested via stop signal.")
            app.shutdown()

    threading.Thread(
        target=_watch_shutdown_event,
        name="ShutdownSignalWatcher",
        daemon=True,
    ).start()

    def _cleanup() -> None:
        shutdown_signal.close()
        app.shutdown()

    atexit.register(_cleanup)

    def _sigint_handler(_sig, _frame):
        print("\n[app] Shutting down cleanly...")
        _cleanup()

    signal.signal(signal.SIGINT, _sigint_handler)
    app.start(test_term=args.test_term, onboarding=onboarding)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
