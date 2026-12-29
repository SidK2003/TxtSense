<p align="center">
  <img src="assets/new symbol.png" width="72" height="72" alt="">
</p>

<h1 align="center">TxtSense</h1>

<p align="center">
  <strong>Highlight a passage. Get an answer right beside it.</strong>
</p>

<p align="center">
  Look up words offline in PDFs, browsers and documents.<br>
  Add a local AI model to explain a passage, translate a message or ask a follow-up.
</p>

<p align="center">
  <strong><a href="https://github.com/SidK2003/TxtSense/releases/latest/download/installTxtSense.exe">Download for Windows</a></strong>
  &nbsp; · &nbsp; <a href="https://sidk2003.github.io/TxtSense/">Website</a>
  &nbsp; · &nbsp; <a href="#updating-txtsense">Upgrade from QMF</a>
  &nbsp; · &nbsp; <a href="CHANGELOG.md">Release notes</a>
</p>

<p align="center">
  Windows 10 &amp; 11 (x64) &nbsp; · &nbsp; Free and open source &nbsp; · &nbsp; No account required
</p>

<p align="center">
  <a href="https://sidk2003.github.io/TxtSense/media/txtsense.mp4">
    <img src="docs/media/explain.webp" width="100%" alt="Watch the TxtSense demo. A PDF reader highlights “The proposal is contingent upon approval” and sees “The plan will only happen if it gets approved.”">
  </a>
  <br>
  <a href="https://sidk2003.github.io/TxtSense/media/txtsense.mp4">▶ Watch the 48-second demo</a>
</p>

## Try it on a selection

| Shortcut                                              | What it does                                                                                                           |
| ----------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Space</kbd> | **Explain** a word or passage. With English selected, local AI can also translate a short foreign phrase into English. |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd>   | **[Ask](#quick-ask)** a question about the selection using local AI.                                                   |
| <kbd>Ctrl</kbd> + <kbd>Space</kbd>                    | **Switch** between selection buttons and keyboard-only mode.                                                           |

English explanations check the built-in dictionary first. If caching is on, TxtSense also checks for a matching answer before loading the model. Ask starts loading the model while you type. All lookups run on your PC.

Local AI uses additional guidance and checks streamed and cached answers for a small set of English phrases. The filter can withhold an answer quoting one of those phrases even in a neutral explanation. It can miss harmful wording, particularly in other languages. The offline dictionary is independent of the AI filter.

## Setup

### Microsoft Store (MSIX)

Open TxtSense to go straight to the shared setup screen. **Start TxtSense when I sign in** is checked by default. Windows applies your choice when you continue, subject to your Windows startup settings and policy. Windows manages installation, updates and startup tasks. The Store edition keeps its settings, models, cache and Saved Terms in package LocalState. Resetting or uninstalling the package can remove all of them. External GGUF files stay in place. The standalone installer and Store edition have separate profiles and share a single-instance lock. Exit one from the tray before starting the other.

### Windows installer

1. Click **Download for Windows** at the top of this page.
2. Double-click the file. Keep the suggested installation folder or click **Browse** to choose where setup should create a `TxtSense` subfolder.
3. Leave **Start TxtSense when I sign in** checked or clear it. A desktop shortcut is optional. Choose **Install & continue**. The installed app opens setup. Closing before making a choice leaves setup available on the next manual launch.

### First use in either Windows edition

Select text to see **Explain** and **Ask**. Change selection behavior later from the tray. Change startup under **Settings → General**. Instant Explain and AI caching start off. Existing users keep their choices and skip first use.

- **Download & continue** starts the recommended Qwen3.5 4B download (2.74 GB from Hugging Face). Use the English dictionary straight away, including during model checks. Select a word in another app and choose **Explain**.
- **Continue without AI** shows only **Explain** when you select text. Add AI later from **Settings → Local AI → Set up AI**. **Ask** appears automatically without restarting.
- **Customize AI setup** lets you select 2B (1.28 GB), 9B Q6_K (7.46 GB), an existing GGUF file, a processing device and optional caching. Local GGUF files stay in place. Presets use pinned SHA-256 checks, including when reused. Processing defaults to a dedicated Vulkan GPU when compatible and CPU otherwise. Integrated Vulkan and CUDA are manual choices. CUDA setup asks separately before downloading about 770 MB and offers Vulkan or CPU instead.
- On NVIDIA PCs, **Download CUDA** on the completion screen is optional, including after customization. CUDA may shorten the wait for the first AI response. If your model is still downloading, CUDA waits until it’s ready. Choose **Remove from queue** to keep just the model download. You can close the window and keep using TxtSense. The app switches to CUDA only after a successful check with your model.

Choose **Start using TxtSense** to close the window. Find the [privacy policy](https://sidk2003.github.io/TxtSense/privacy.html) and third-party licenses in **Settings → About**. **Settings → Local AI → View progress** lets you check or cancel setup. The tray app activates AI after a successful local generation test. Quitting TxtSense stops setup. Retry from Settings to restart a partial download or verify a completed file. Errors leave the dictionary available. The installer uses `onboarding_pending` in `data/config.json` to distinguish a newly installed EXE awaiting a choice from an existing profile.

The executable supports 64-bit Windows 10 and 11 and bundles the Python runtime it needs. The suggested installation folder is `%LOCALAPPDATA%\TxtSense`. After setup, launch `TxtSense.exe` from the installation folder or use the desktop shortcut if you created one. Explanations work offline.

If setup reports a missing Windows library, install the Microsoft Visual C++ Redistributable (x64), then retry.

<a id="updating-qmf"></a>

### Updating TxtSense

**Quick Meaning Finder (QMF) is now TxtSense.** Save your open explanations and run `installTxtSense.exe` without uninstalling first. Confirm the update to restart the app in place. Your installation folder, models, Saved Terms, compatible cache entries and preferences stay in place. Existing shortcuts can keep their old names and continue to launch `QMF.exe` or `QuickMeaningFinder.exe`. New installations use `TxtSense.exe`.

Older links download `installQMF.exe`. Both files contain the same installer. Run just one.

The installer supports upgrades in place. It cannot install an older version over a newer one.

Choose **Settings → About → Check for updates** to check GitHub for a newer stable release. Choose whether to open the release page. Download and run the installer yourself. TxtSense does not check in the background.

### Uninstalling TxtSense

Double-click **Uninstall.exe** in the installation folder and confirm. When asked whether to keep downloaded models and settings, choose one of these options.

- **Yes** (default) keeps the models, AI engine and settings for reinstalling offline.
- **No** removes downloaded presets, the AI engine and settings.
- **Cancel** leaves the app installed.

Both uninstall options remove cached explanations, the startup entry and app-created desktop shortcuts. Saved Terms and external GGUF files stay on disk.

To reinstall, select the previous installation folder itself in **Browse**. Confirm that you trust the folder to reuse its retained settings and models. Setup restores your selection mode and model paths. Choose startup and shortcut options again. If you kept settings, they are stored in `data/txtsense-settings.json` until setup restores `data/config.json`.

### Run from source

Requires 64-bit Windows 10 or 11 and Python 3.10 or newer with Tkinter. Setup needs internet access to download dependencies, the dictionary, the server, and the model. Setup stores them in the project folder. Automatic setup uses a dedicated Vulkan GPU when available and CPU otherwise.

```powershell
git clone https://github.com/SidK2003/TxtSense.git
cd TxtSense
.\start.bat
```

`start.bat` opens setup and launches the app in the system tray. Choose Qwen3.5 2B, 4B, or 9B Q6_K (requires more resources). Run `start.bat` again to change these settings. Press Enter to keep your current choices.

## Usage

Highlight “The experiment was terminated due to insufficient funding.” With local AI enabled, you might see “The experiment stopped because there wasn't enough money.” Choose **Pin** to keep that explanation visible while you look up another passage.

For a second language, try asking **Follow Up** to “Explain that in Spanish.” This changes one reply. Use **Settings → General → Explain in** to change the default for new lookups. AI can misread details, especially in translations and complex passages. Check important details against the source.

### Selection and shortcuts

- With **Show selection buttons**, highlight text and choose **Explain** for a meaning or, with local AI, **Ask** for a question or task. During setup, **Ask · Setting up…** opens download progress without sending the selection.
- In **Explain automatically**, selecting text opens the popup automatically. Selections longer than 400 characters are skipped to avoid accidental lookups.
- Choose **Use keyboard shortcuts only** to turn off both mouse triggers. In any mode, press `Ctrl+Shift+Space` to explain or `Ctrl+Alt+Space` to ask with local AI.
- Press **`Ctrl+Space`** to switch between **Show selection buttons** and **Use keyboard shortcuts only**. If automatic explanations are on, the first press switches to keyboard only. The next press restores the buttons. To turn automatic explanations back on, use the tray menu.
- The **Explain** button and hotkey use the full selection. If the AI needs more room to explain it, TxtSense asks you to select a shorter passage.
- For long selections (1,500 characters or more after extra whitespace is removed), TxtSense asks the AI for a short summary in everyday words. Use **Follow Up** to ask about details from the original text, including points the summary skipped.

### Quick Ask

Highlight a passage and click **Ask** or press **Ctrl+Alt+Space**. TxtSense starts loading the local model while you type. The popup previews up to two lines and uses the full selection as context. Press **Enter** to send a request of up to 400 characters or **Esc** to close. If the selection and request exceed the model's context, select a shorter passage.

Try “Why is this word used here?”, “Translate into Spanish” or “Rewrite this more politely”. Answers use your explanation language unless you request another.

After you send the first question, the input stays focused. You can draft your next question while the first reply streams. **Send** becomes available when the reply finishes. You can ask up to four follow-ups. **Retry with AI** starts over with the original question. **Save** keeps the selection, question, answer and completed follow-ups. Quick Ask skips the dictionary and explanation cache.

### Languages and popups

- Choose **Settings → General → Explain in**. Search 100 options by English or native name, use ↑ and ↓ to choose a result, then press **Enter** or click **Save**. The setting applies to new cards. Other languages bypass the English dictionary and need local AI for fresh answers. Quality varies by model and language. You can request a different language for a single follow-up.
- **Pin** up to three explanations and continue highlighting text for another lookup. Each card keeps its own history and language until closed. AI requests run one at a time. Closing a card cancels its request. Pinned cards last only until TxtSense exits.
- AI answers display bold, italics, bullets and headings as they stream. Copy and Save use readable plain text.
- Hover over an action icon for a second to see its name. Use **Copy Selected Text** to copy your highlight or **Copy Answer** to copy the explanation.
- Click **Save** to keep the selected text and explanation. Open **Saved terms** from the tray to browse saves grouped by date, search the saved text and meanings, or sort alphabetically. Expand an entry to see its source and copy the text or meaning. Choose **Compact** or **Full meanings** to change how much text appears in the list.
- Click **Follow Up** after a result to send up to four questions or instructions in the same popup. Try “Suggest three alternatives” or “Explain it in simpler words”. The local model uses the selected text and earlier turns as context. With long inputs, it uses the most recent turns that fit. **Copy Answer** and **Save** include completed replies.
- Click **Retry with AI** to generate a fresh explanation for the current selection. This skips the dictionary and AI cache.
- In dictionary-only mode, **Retry with AI** and **Follow Up** show a short prompt beside **Set up AI**. Choose **Set up AI** to enable the feature without reinstalling TxtSense.
- If the AI reaches its reply limit, TxtSense automatically tries once more when there is room for a longer reply. **Incomplete answer** marks a partial reply that TxtSense excludes from the cache and saved terms.

### Tray controls

[What’s new in TxtSense 1.9.3](CHANGELOG.md#v193)

- Click the magnifying glass to open Settings. Click again to bring the same window forward. Hover to see the selection mode and AI status.
- Right-click for **Open settings**, **Saved terms**, **Selection mode** or **Exit TxtSense**. Closing Settings with × or Escape leaves TxtSense running.
- On **General**, change selection behavior, the explanation language or **Start with Windows**. Use Ctrl+Tab to move between tabs. Everyday changes apply immediately.

### Local AI

Open **Settings → Local AI** to manage the engine and model.

- Choose **Set up AI** to configure local AI. If you move the file, choose **Locate model**. **Disable AI** keeps English dictionary lookups available. Matching cached answers remain available if caching is on. Select English under **General → Explain in** for dictionary-only use.
- Choose **Change** beside **Processing** to switch between CPU and an available GPU without restarting. TxtSense keeps the same model and loads it on the next AI request. On systems with only integrated graphics, CPU is the default. You can try a listed integrated GPU at any time.
- **Manage models** lists GGUFs in the app’s `models` folder and files you’ve set up elsewhere. Choose **Locate** to reconnect a moved file or **Add model** to browse for another file or download a missing preset. Presets already in the folder appear grayed out. Files you picked yourself are marked **(manually added)**.
- **Unload model** releases memory after any current answer finishes. The next AI request loads the model again.

Mouse lookups and the Explain and Ask shortcuts skip apps in `excluded_processes` and exclusive fullscreen Direct3D games.

## About and licenses

Open **Settings → About** to see the version and app information. **Third-party licenses** opens a local reader with a list of notices. The version label is informational.

## Settings

### Shortcuts and the AI cache in 1.8.9

If Windows cannot register Explain, Ask or Switch selection mode, **Settings → General** lists the affected shortcuts. The tray tooltip also flags a conflict. Choose **Advanced settings → Shortcuts**, change the combination, save, exit from the tray and reopen TxtSense. Other available shortcuts keep working. Ask requires local AI.

New profiles start with caching off. During AI setup, select **Remember AI explanations on this PC for faster repeat lookups** to enable it. The choice applies when setup succeeds. Command-line setup offers the same choice. Upgrades keep the previous setting, including the earlier default of on for older profiles without a saved choice.

**General → Advanced settings → Preferences → Cache explanations locally** controls `cache_enabled`. After editing Advanced settings, save and restart TxtSense. Turning caching off stops reuse and storage of explanations. To delete old entries, choose **Settings → Storage → Clear cache** and confirm. This works even when caching is off. Saved terms stay intact. Ask and follow-ups bypass the cache.

Choose **Settings → General → Advanced settings**. Use Shortcuts to change Explain, Ask and the selection mode shortcut. Leave the selection mode shortcut blank to disable it. Excluded apps accepts one executable name per line. Preferences controls caching, notifications, cursor detection and timeouts. Local AI controls context size, answer limits and temperature. **Restore defaults** resets the form. Click **Save changes**, exit through the tray and reopen TxtSense to apply your changes. **Preferences → Open configuration file** opens `data/config.json` for manual edits.

Each engine launch uses a new access key and a Windows-assigned port on 127.0.0.1. Legacy host and port settings are ignored. TxtSense removes temporary AI logs on unload and retries cleanup on startup. A short error code may remain for troubleshooting.

Choose **Settings → About → Report AI response by email** to open a support dialog. You can copy the address or open a draft containing only the recipient and subject. You choose what to include and whether to send it.

The model unloads after 240 seconds of inactivity by default in both CPU and GPU modes. Open **Settings → Storage** to see the cache size and entry count. **Clear cache** asks for confirmation and keeps your saved terms.

The selection toggle is global. If you use `Ctrl+Space` in another app, set `"selection_toggle_hotkey": "Ctrl+Alt+B"` or disable the toggle with `"selection_toggle_hotkey": ""`. If Windows cannot register the toggle, the tray menu still works. Explain and Ask take priority over a conflicting toggle shortcut.

TxtSense stores the active model in `model_path` and remembers previously configured files in `known_models`. TxtSense updates `ai_enabled` when you enable or disable AI. The `ai_hint_seen` setting records whether TxtSense has shown the first dictionary-miss explanation. [Example configuration](config.example.json)

`max_tokens` sets the reply limit for the initial explanation. `follow_up_max_tokens` sets the limit for each follow-up reply. Both default to 480 tokens. If a reply is cut off, TxtSense retries once with up to twice the limit if space permits. The 4,096-token context includes the prompt, selection, conversation history and answer. The first upgrade replaces saved values matching the former defaults (120, 240, 2,048 and 150 seconds) with the new defaults.

Windows encrypts saved selections, answers, sources and AI cache content for your current Windows account. On first launch, this build converts existing local databases in place. If conversion fails, the original records remain and the app retries on restart. Use the same Windows profile to reopen encrypted records. Older builds cannot read the converted databases. Save dates and window preferences remain visible.

Saved terms and their window preferences are stored locally in `data/saved_terms.db`. The saved list is independent of the AI cache and stays in the installation folder if you uninstall the app. AI cache entries match the full selection, including capitalization, along with the configured model and lookup prompt. Extra spaces and line breaks are ignored. If an older build cached a partial reply, choose **Retry with AI** for that selection or **Settings → Storage → Clear cache**.

When running from source, use `powershell -ExecutionPolicy Bypass -File .\run.ps1` for console output.

## Build the Windows installer

On 64-bit Windows with Python 3.13 and Tkinter, run these commands from the repository root.

```powershell
python -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1
```

The build writes `dist/installTxtSense.exe` and an identical `dist/installQMF.exe` for older links, both with the offline dictionary and CPU and Vulkan engines. The first build downloads pinned versions of WordNet and llama.cpp and verifies their checksums. The build machine supplies the x64 Visual C++ runtime DLLs. You can also build the installer on demand with the [GitHub Actions workflow](.github/workflows/windows-build.yml).

Use `-OutputDirectory .cache` with the build script to write the installer to `.cache`. Run the Windows tests with `python -m unittest discover -s tests -v`.

The dictionary uses Open English WordNet 2025 and Princeton WordNet. [Attribution and license notices](assets/wordnet/NOTICE.txt)

## Test and build both editions

Both launchers use the same Python modules and version in `src/`. The MSIX launcher selects LocalState before configuration loads. Its CPU and Vulkan engines are package resources. Standalone uses the registered installation folder and can reuse legacy engine layouts. Keep the EXE installer, updater and removal tests separate from Store registration.

For a combined build, use PowerShell 7 with standard x64 CPython 3.13.2, Tk, the x64 VC runtime and Windows SDK MakeAppx. The [Store build guide](packaging/msix/README.md) covers framework requirements, notice checks and disposable registration tests. From the repository root, create both environments once using the same locked dependencies.

```powershell
foreach ($name in 'windows-build', 'msix-build') {
    py -3.13 -I -m venv ".cache/$name"
    & ".cache/$name/Scripts/python.exe" -I -m pip --isolated install --only-binary=:all: --require-hashes -r packaging/msix/requirements.lock
}
./.cache/windows-build/Scripts/python.exe -B -m scripts.test_windows exe
./.cache/msix-build/Scripts/python.exe -B -m scripts.test_windows msix
./scripts/build_packages.ps1  # Add -MakeAppx with the SDK path if needed
./.cache/windows-build/Scripts/python.exe -B -m scripts.check_windows dist/packages/exe
```

Set `$makeappx` to the x64 SDK executable or omit the parameter if it is on PATH. The wrapper runs the existing builders in separate processes. It writes installers and a `build.json` with commit, working tree status, version, dependencies and hashes under `dist/packages/exe` and `dist/packages/preview`. Pass `-Release` to also create the unsigned production-identity MSIX under `release`. Run certification against that exact file on an isolated Windows test machine before submission.

[Windows package checks](.github/workflows/windows-packages.yml) run on pushes to main. Saving artifacts and building the production MSIX are manual options. The existing EXE tag workflow remains separate. Neither a local build nor the combined workflow publishes a release.

## Clipboard behavior

In floating button mode, TxtSense captures text when you click **Explain** or **Ask**. Instant Explain and the keyboard shortcuts start capture directly.

TxtSense first tries to read the selection without using the clipboard. If the app requires Ctrl+C, TxtSense tries to back up the current clipboard item in memory, sends Ctrl+C, and checks where the copy came from. It restores supported formats, including rich text, images and file lists, before looking up the text. A newer copy made after the read stays in place.

Some PDF readers copy text without identifying a clipboard owner. During an automatic copy, TxtSense accepts a fresh update without an owner only while the original window and process remain active and it has seen no unrelated writer. It also recognizes helpers that share the source app's Windows package identity.

**If the backup fails, the original item can be lost.** TxtSense clears its temporary copy and continues the lookup. If Windows blocks cleanup or the source cannot be verified, the temporary text may remain.
