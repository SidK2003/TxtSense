"""Standalone installation and shared local AI choices for both launchers."""

import gc
import json
from dataclasses import replace
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from scripts.download_llm import MODEL_PRESETS, QWEN_9B
from .branding import APP_NAME
from . import __version__
from .app_icon import set_window_icon
from .autostart import set_autostart
from .config import (
    APP_ROOT, is_msix, DEFAULT_INSTALL_FOLDER, MODELS_DIR, REGISTERED_INSTALL_FOLDER,
    AppConfig, is_gguf, save_user_config, update_user_config,
)
from .gpu_check import GPU, detect_gpus, preferred_gpu
from .install_location import (
    RETAINED_CONFIG, UNINSTALLER_NAME, create_desktop_shortcut, has_retained_data,
    install_executable, installed_executable,
    remember_install_folder, setup_destination,
)
from .setup_job import Choice, RECOMMENDED_MODEL
from .setup_ui import Surface
from .ui_style import BODY_FONT, HINT_FONT, SEMIBOLD
from .windows_theme import high_contrast_enabled


def retained_preferences(root: Path) -> dict:
    """Validate a retained profile before installing binaries or replacing settings."""
    from .updates import version

    path = root / RETAINED_CONFIG
    if path.resolve() != path or (root / "data" / "config.json").exists():
        raise OSError("Check the installation folder. Its settings are redirected or already active.")
    settings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(settings, dict) or not isinstance(settings.get("installed_version"), str):
        raise ValueError("Cannot restore these settings. The saved file has been left in place.")
    if version(settings["installed_version"]) > version(__version__):
        raise ValueError("These settings need a newer installer.")
    return settings


def restore_preferences(root: Path) -> None:
    settings = retained_preferences(root)
    retained = root / RETAINED_CONFIG
    active = root / "data" / "config.json"
    if settings["installed_version"] != __version__:
        update_user_config({"installed_version": __version__}, config_file=retained)
    retained.rename(active)
    try:
        remember_install_folder(root)
    except OSError:
        active.rename(retained)
        raise


def cuda_prompt(parent: tk.Misc, fallback: str) -> bool | None:
    """True requests a download, False uses the alternative, closing cancels."""
    dialog = tk.Toplevel(parent)
    dialog.withdraw()
    dialog.title("Download NVIDIA CUDA support?")
    dialog.transient(parent)
    dialog.resizable(False, False)
    set_window_icon(dialog)
    frame = ttk.Frame(dialog, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Download NVIDIA CUDA support?", font=(SEMIBOLD, 13)).pack(anchor="w")
    ttk.Label(frame, wraplength=dialog.winfo_pixels("4i"), text=(
        f"CUDA is optional on supported NVIDIA GPUs. You can also use {fallback} without this download.\n\n"
        "CUDA requires a download of about 770 MB from the official llama.cpp GitHub repository."
    )).pack(anchor="w", pady=(10, 16))
    buttons = ttk.Frame(frame)
    buttons.pack(anchor="e")
    answer = None

    def finish(value):
        nonlocal answer
        answer = value
        dialog.destroy()

    def open_cuda_terms():
        if is_msix:
            from . import store_notices
            return store_notices.open_cuda_terms()
        import os
        from .config import IS_FROZEN, PROJECT_ROOT
        folder = PROJECT_ROOT / "Notices" if IS_FROZEN else PROJECT_ROOT / "assets" / "licenses"
        try:
            os.startfile(str(folder / "NVIDIA-CUDA-12.4.txt"))
        except OSError:
            messagebox.showerror("CUDA terms", "Could not open the CUDA terms.", parent=dialog)

    ttk.Button(buttons, text="CUDA terms", command=open_cuda_terms).pack(side="left", padx=(0, 8))
    ttk.Button(buttons, text="Download CUDA", command=lambda: finish(True)).pack(side="left")
    alternative = ttk.Button(buttons, text=f"Use {fallback} instead", command=lambda: finish(False))
    alternative.pack(side="left", padx=(8, 0))
    dialog.bind("<Escape>", lambda _: finish(None))
    dialog.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - dialog.winfo_reqwidth()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - dialog.winfo_reqheight()) // 2
    dialog.geometry(f"+{x}+{y}")
    dialog.deiconify()
    dialog.grab_set()
    alternative.focus_set()
    parent.wait_window(dialog)
    return answer


def install(config: AppConfig) -> Path | None:
    if is_msix:
        raise RuntimeError("Windows manages the MSIX installation.")
    view = Surface(None, "Install TxtSense")
    window, content, text_wrap = view.window, view.body, view.wrap
    view.line("Install TxtSense", "SetupTitle.TLabel")
    recovering_installation = REGISTERED_INSTALL_FOLDER is not None
    installation = ttk.Frame(content)
    installation.grid(sticky="ew")
    instructions = "Choose where to install TxtSense. You can add local AI in the next step."
    if recovering_installation:
        instructions = "Setup couldn’t find the previous installation’s settings. Review the installation folder and options below."
    setup_hint = ttk.Label(
        installation,
        text=instructions,
        wraplength=text_wrap,
        style="SetupHint.TLabel",
    )
    setup_hint.grid(sticky="w", pady=(4, 16))

    suggested_folder = DEFAULT_INSTALL_FOLDER if recovering_installation and not APP_ROOT.is_dir() else APP_ROOT
    legacy_root = DEFAULT_INSTALL_FOLDER.parent / "QuickMeaningFinder"
    if (not recovering_installation and not DEFAULT_INSTALL_FOLDER.exists()
            and has_retained_data(legacy_root)
            and not (legacy_root / "data" / "config.json").exists()):
        suggested_folder = legacy_root
    install_folder = tk.StringVar(window, str(suggested_folder))
    storage = ttk.LabelFrame(installation, text="Installation location", padding=(12, 8))
    storage.grid(sticky="ew", pady=(0, 12))
    storage.columnconfigure(0, weight=1)
    ttk.Label(
        storage,
        text=f"Choose a parent for the {APP_NAME} folder, or select a previous folder to reuse settings and Saved Terms.",
        wraplength=text_wrap,
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
    folder_entry = ttk.Entry(storage, textvariable=install_folder, state="readonly", width=44)
    folder_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))

    def browse() -> None:
        folder = filedialog.askdirectory(
            parent=window, title="Choose an installation location",
            initialdir=Path(install_folder.get()).parent, mustexist=False,
        )
        if folder:
            install_folder.set(str(setup_destination(Path(folder))))

    browse_button = ttk.Button(storage, text="Browse…", command=browse)
    browse_button.grid(row=1, column=1)

    def show_restore_options(*_args):
        restore = (Path(install_folder.get()) / RETAINED_CONFIG).is_file()
        setup_hint.configure(text="Restore previous settings and models from this folder." if restore else instructions)

    install_folder.trace_add("write", show_restore_options)
    show_restore_options()
    startup = tk.BooleanVar(window, False)
    desktop = tk.BooleanVar(window, False)
    ttk.Checkbutton(installation, text="Start TxtSense when I sign in", variable=startup).grid(sticky="w")
    ttk.Checkbutton(installation, text="Create a desktop shortcut", variable=desktop).grid(sticky="w")
    result = None

    def submit():
        nonlocal result
        root = Path(install_folder.get())
        restore = (root / RETAINED_CONFIG).is_file()
        if restore and not messagebox.askokcancel(
            "Restore previous settings", f"Reinstall TxtSense in this folder?\n\n{root}\n\n"
            "Only continue if you trust these settings and models. The startup and desktop "
            "shortcut choices on this screen will apply.", parent=window,
        ):
            return
        primary.configure(state="disabled", text="Installing…")
        window.update_idletasks()
        try:
            root.mkdir(parents=True, exist_ok=True)
            if (root / "data/config.json").exists():
                raise FileExistsError("This folder already contains settings. Choose another folder.")
            if restore:
                retained_preferences(root)
            elif (root / RETAINED_CONFIG).exists():
                raise FileExistsError("Check the retained profile before continuing.")
            target = installed_executable(root)
            install_executable(Path(sys.executable), target)
            install_executable(Path(sys.executable), root / UNINSTALLER_NAME)
            if restore:
                restore_preferences(root)
            else:
                pending = replace(config, ai_enabled=False, gpu_layers=0, cache_enabled=False,
                                  model_path=root / "models" / MODEL_PRESETS[RECOMMENDED_MODEL]["filename"],
                                  server_exe=root / "runtime/llama/llama-server.exe",
                                  auto_float_button=True, instant_explain_mode=False, onboarding_pending=True)
                saved = save_user_config(pending, root=root)
                try:
                    remember_install_folder(root)
                except OSError:
                    saved.unlink(missing_ok=True)
                    raise
        except (OSError, ValueError) as error:
            messagebox.showerror("Installation failed", str(error), parent=window)
            primary.configure(state="normal", text="Try again")
            return
        try:
            set_autostart(startup.get(), executable=target)
        except OSError:
            messagebox.showwarning(APP_NAME, "Check Windows startup in Settings.", parent=window)
        if desktop.get():
            try:
                create_desktop_shortcut(target)
            except (OSError, ImportError):
                messagebox.showwarning(APP_NAME, "Couldn’t create the desktop shortcut.", parent=window)
        result = root
        window.destroy()

    primary = ttk.Button(view.footer, text="Install & continue", command=submit, style="SetupPrimary.TButton")
    primary.pack(side="right")
    ttk.Button(view.footer, text="Cancel", command=window.destroy).pack(side="right", padx=8)
    view.present(primary)
    window.mainloop()
    return result


def first_choice(config: AppConfig) -> Choice | None:
    choice = run_first_setup(config)
    # Dispose of the first Tk interpreter on the main thread before starting workers.
    gc.collect()
    return choice


def run_first_setup(
    config: AppConfig, *, choose_folder: bool = False, parent: tk.Tk | None = None,
    enable_gpu: GPU | None = None, add_model: bool = False, locate: Path | None = None,
    devices: list[GPU] | None = None,
) -> Choice | Path | None:
    """Collect consent only. The tray process owns all AI work after this closes."""
    if choose_folder:
        return install(config)
    from .about_ui import show_licenses

    first = parent is None
    view = Surface(parent, "Set up TxtSense" if first else "Set up AI", contrast=high_contrast_enabled())
    window, content, text_wrap = view.window, view.body, view.wrap
    if first:
        view.line("Understand what you read,\nright where you read it.", "SetupTitle.TLabel")
        view.line("Select a word for an offline English definition. Add local AI to explain passages, "
                  "translate and ask questions.")
    else:
        view.line("Set up local AI", "SetupTitle.TLabel")
    panel = ttk.Frame(content, style="ModelPanel.TFrame", padding=(12, 10))
    panel.grid(sticky="ew", pady=(6, 4))
    summary = ttk.Label(panel, style="PanelTitle.TLabel", font=(SEMIBOLD, 12), wraplength=text_wrap - 24)
    summary.pack(anchor="w")
    hint = ttk.Label(panel, style="PanelHint.TLabel", font=HINT_FONT, wraplength=text_wrap - 24)
    hint.pack(anchor="w", pady=(3, 0))
    advanced = ttk.Frame(content)
    advanced.columnconfigure(0, weight=1)
    expanded = not first
    initialized = False

    def customize():
        nonlocal expanded
        expanded = not expanded
        if expanded:
            advanced.grid()
            load_devices()
        else:
            advanced.grid_remove()
        customize_button.configure(text="Hide options" if expanded else "Customize AI setup…")
        change()

    customize_button = ttk.Button(content, text="Customize AI setup…", style="Link.TButton", command=customize)
    if first:
        customize_button.grid(sticky="w", pady=(2, 8))
    advanced.grid(sticky="ew")
    ai_page = advanced
    models = ttk.LabelFrame(ai_page, text="Set up AI", padding=(12, 8))
    models.grid(sticky="ew", pady=(10, 8))
    models.columnconfigure(0, weight=1)
    preset_labels = {
        RECOMMENDED_MODEL: "Qwen3.5 4B · Recommended · 2.74 GB",
        "qwen3.5-2b": "Qwen3.5 2B · Lightweight · 1.28 GB",
        QWEN_9B: "Qwen3.5 9B · Requires more resources · 7.46 GB",
    }
    paths = {key: MODELS_DIR / MODEL_PRESETS[key]["filename"] for key in preset_labels}
    installed = {key for key, path in paths.items() if add_model and is_gguf(path)}
    all_installed = len(installed) == len(paths)
    if add_model:
        selected = next((key for key in paths if key not in installed), None)
    elif first or (not config.ai_enabled and not config.known_models):
        selected = RECOMMENDED_MODEL
    else:
        selected = next((key for key, path in paths.items() if path == config.model_path), None)
        if locate is None and config.ai_enabled and not config.has_model():
            locate = config.model_path

    use_local = locate is not None or enable_gpu is not None or selected is None
    method = tk.StringVar(window, "local" if use_local else "download")
    model = tk.StringVar(window, "" if all_installed else selected or RECOMMENDED_MODEL)
    current_file = locate or config.model_path
    local_file = tk.StringVar(window, str(current_file) if use_local and not add_model else "")

    status = tk.StringVar(window)
    missing_message = tk.StringVar(window)

    picked_file = False

    def browse_model() -> None:
        nonlocal picked_file
        path = filedialog.askopenfilename(
            parent=window, title="Choose a local AI model", filetypes=[("GGUF models", "*.gguf")],
        )
        if path:
            if add_model and Path(path).resolve().parent == MODELS_DIR.resolve() and is_gguf(Path(path)):
                local_file.set("")
                status.set(f"This model is already in {APP_NAME}. Choose it in Manage models.")
                return
            status.set("")
            missing_message.set("")
            picked_file = True
            local_file.set(path)
            location.xview_moveto(1)


    def change(*args):
        local_mode = method.get() == "local"
        reuse = not local_mode and is_gguf(paths[model.get()])
        summary.configure(text="Existing GGUF model" if local_mode else preset_labels[model.get()])
        if local_mode:
            note = "TxtSense reads your file in place."
        elif reuse:
            note = "Model found. TxtSense will verify it on this PC."
        else:
            note = "Download from Hugging Face\nYou can use the dictionary while the model downloads."
        device = backend_choice.get() if initialized else "Automatic processing"
        hint.configure(text=f"{device} · {note}")
        if first:
            primary.configure(text="Use model & continue" if local_mode or reuse else "Download & continue")
        for name, frame in panels.items():
            if method.get() == name or (name == "download" and all_installed):
                frame.grid()
            else:
                frame.grid_remove()

    panels = {}
    choices = [("download", "Choose a preset"), ("local", "Use an existing GGUF model")]
    for index, (key, label) in enumerate(choices):
        button = ttk.Radiobutton(models, text=label, value=key, variable=method, command=change)
        button.grid(row=index * 2, column=0, sticky="w", pady=4)
        if key == "download" and all_installed:
            button.state(["disabled"])

        panels[key] = ttk.Frame(models)
        panels[key].grid(row=index * 2 + 1, column=0, sticky="ew", padx=(22, 0), pady=(0, 6))

    for key, label in preset_labels.items():
        choice = ttk.Radiobutton(panels["download"], text=label, value=key, variable=model, command=change)
        choice.grid(sticky="w", pady=2)
        if key in installed:
            choice.state(["disabled"])

    download_hint = f"{APP_NAME} downloads each model once. Keep the file to avoid downloading it again."
    if installed:
        download_hint = f"Models already in your {APP_NAME} models folder are grayed out."
    ttk.Label(
        panels["download"], text=download_hint,
        style="SetupHint.TLabel", wraplength=text_wrap,
    ).grid(sticky="w")
    local = panels["local"]
    local.columnconfigure(0, weight=1)
    location = ttk.Entry(local, textvariable=local_file, state="readonly", width=42)
    location.grid(row=0, column=0, sticky="ew", padx=(0, 8))
    browse_file = ttk.Button(local, text="Browse…", command=browse_model)
    browse_file.grid(row=0, column=1)

    ttk.Label(
        local, text=f"Choose a chat or instruction-tuned GGUF. {APP_NAME} reads it in place. Response quality varies by model.",
        style="SetupHint.TLabel", wraplength=text_wrap,
    ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 0))
    if locate is not None:
        missing_message.set("Model missing. Browse to locate it or choose another file.")
        ttk.Label(local, textvariable=missing_message, wraplength=text_wrap).grid(
            row=2, column=0, columnspan=2, sticky="w",
        )

    acceleration = ttk.Frame(ai_page)
    acceleration.grid(sticky="ew", pady=(0, 8))
    acceleration.columnconfigure(0, weight=1)
    ttk.Label(acceleration, text="AI processing").grid(sticky="w")
    backend_choice = ttk.Combobox(acceleration, name="processing", style="Setup.TCombobox",
                                  font=BODY_FONT, state="readonly", width=38)
    backend_choice.grid(sticky="ew", pady=(4, 0))
    backend_choice.bind("<<ComboboxSelected>>", change)

    def load_devices():
        nonlocal initialized, devices
        if initialized:
            return
        devices = devices if devices is not None else detect_gpus()
        preferred = enable_gpu or preferred_gpu(config, devices)
        options = ["CPU"] + [f"{card.device} · {card.name}" for card in devices]
        backend_choice.configure(values=options)
        use_gpu = enable_gpu or config.gpu_layers or not config.ai_enabled
        backend_choice.current(devices.index(preferred) + 1 if use_gpu and preferred in devices else 0)
        initialized = True

    if expanded:
        load_devices()
    cache_choice = tk.BooleanVar(window, config.cache_enabled)
    cache_button = ttk.Checkbutton(
        acceleration, name="cache_enabled", variable=cache_choice,
        text="Keep AI explanations on this PC for faster lookups",
    )
    cache_button.grid(sticky="w", pady=(8, 2))

    ttk.Label(
        acceleration, text=("Windows protects the cache. Ask and follow-ups are excluded. "
                            "Clear entries in Settings → Storage."),
        style="SetupHint.TLabel", wraplength=text_wrap,
    ).grid(sticky="w")

    if first:
        view.line("TxtSense watches for selections and shortcuts. If it needs Ctrl+C, it tries to restore "
                  "your clipboard. Restoration can fail. AI answers can be inaccurate.", "SetupHint.TLabel")
        view.line("Tray menu by pystray 0.19.5 (LGPL v3 or later). See licenses for source instructions.",
                  "SetupHint.TLabel")
        links = ttk.Frame(content)
        links.grid(sticky="w")
        ttk.Button(links, text="Privacy", style="Link.TButton", command=lambda: webbrowser.open(
            "https://sidk2003.github.io/TxtSense/privacy.html")).pack(side="left")
        ttk.Button(links, text="Third-party licenses", style="Link.TButton", command=lambda: show_licenses(window)).pack(side="left", padx=6)
    else:
        view.line("Downloads from Hugging Face stay in your models folder. AI can make mistakes.", "SetupHint.TLabel")
    error = ttk.Label(content, textvariable=status, wraplength=text_wrap)
    status.trace_add("write", lambda *_: error.grid(sticky="w") if status.get() else error.grid_remove())
    result = None

    def accept(choice):
        nonlocal result
        if first:
            try:
                update_user_config({"onboarding_pending": False, "auto_float_button": True,
                                    "instant_explain_mode": False, "ai_enabled": False,
                                    "cache_enabled": False, "gpu_layers": 0,
                                    "model_path": "models/" + MODEL_PRESETS[RECOMMENDED_MODEL]["filename"]})
            except (OSError, ValueError):
                status.set("Could not save settings. Check folder permissions and try again.")
                return
        result = choice
        window.destroy()

    def submit():
        preset = model.get() if method.get() == "download" else "local"
        if preset == "local" and not local_file.get():
            browse_model()
            if not local_file.get():
                return
        index = backend_choice.current() if initialized else 0
        selected_gpu = devices[index - 1] if index > 0 else None
        root = APP_ROOT
        download_cuda = False
        if selected_gpu and selected_gpu.backend == "cuda":
            from . import store_cuda
            if not store_cuda.installed(root):
                fallback = next((card for card in devices if card.backend == "vulkan"
                                 and card.name == selected_gpu.name), None)
                choice = cuda_prompt(window, "Vulkan" if fallback else "CPU")
                if choice is None:
                    return
                if choice:
                    download_cuda = True
                else:
                    selected_gpu = fallback
                    backend_choice.current(devices.index(fallback) + 1 if fallback else 0)

        accept(Choice(preset, Path(local_file.get()), not initialized, selected_gpu, download_cuda,
                      cache_choice.get(), locate if preset == "local" else None, picked_file and preset == "local"))

    primary = ttk.Button(view.footer, text="Set up AI", command=submit, style="SetupPrimary.TButton")
    primary.pack(side="right")
    ttk.Button(view.footer, text="Continue without AI" if first else "Cancel",
               command=(lambda: accept(Choice("skip"))) if first else window.destroy).pack(side="right", padx=8)
    change()
    if first:
        advanced.grid_remove()
    view.present(primary)
    if first:
        window.mainloop()
    else:
        parent.wait_window(window)
    return result
