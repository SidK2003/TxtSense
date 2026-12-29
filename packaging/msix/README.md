# TxtSense MSIX preview with local AI

This unsigned Windows 10/11 x64 build uses a development identity. The interactive EXE and the Store preview share a single-instance lock. Exit the running copy from its tray icon before launching the other.

Click the tray icon for Settings. Right-click for **Open settings**, **Saved terms**, **Selection mode** and **Exit TxtSense**. Hover to check the mode and AI status.

### Preview 1.9.3.0

On NVIDIA PCs, check **Download CUDA** on the completion screen after standard and customized AI setup. The optional download is about 770 MB. If your model is downloading, you can remove CUDA from the queue without cancelling the model. Skipping AI, already having CUDA installed or declining CUDA in customization hides the offer.

On a fresh profile, AI setup starts with caching off. Select **Remember AI explanations on this PC for faster repeat lookups** to reuse completed explanations. Ask and follow-ups bypass the cache. An update preserves the previous choice. To stop reuse, uncheck **Cache explanations locally** under **General → Advanced settings → Preferences**, save and restart. **Settings → Storage** lets you clear the retained entries even with caching off.

If a shortcut is unavailable, open **Settings → General → Advanced settings → Shortcuts**. Change the affected shortcut, save, exit and reopen the app. Windows can reserve a shortcut even when another TxtSense edition is closed.

## Report an AI response

Open **Settings → About** and select **Report AI response by email…** to see the support address and privacy reminder. **Open email app** requests a draft with a recipient and subject only. If no draft appears, choose **Copy support email** and use your usual mail service. Nothing is sent automatically.

## Try the preview

1. Start TxtSense and choose **Continue without AI**. Select a word in another app and click **Explain**. On another fresh profile choose **Download & continue**, close the completion screen and look up a word while Qwen3.5 4B downloads. Open **Settings → Local AI → View progress** to check or cancel. Verify that Ask works without restarting after validation. Highlight “sunrise” and press Ctrl+Shift+Space. The English dictionary works without a model, internet access or a GPU.
2. Click the gold tray icon to open Settings. Choose **Local AI → Set up AI**. Select **Use an existing GGUF model** and browse to a trusted local chat or instruction model. TxtSense reads it in place. Alternatively, choose a preset to download from Hugging Face. Downloads use pinned revisions and SHA-256 checks before replacing a file.
3. Under **AI processing**, setup selects a dedicated Vulkan GPU when available and CPU otherwise. You can select integrated Vulkan or supported CUDA devices manually. CUDA requires a compatible NVIDIA driver. Confirm **Download CUDA** to fetch about 770 MB from the official llama.cpp GitHub release. **Use Vulkan instead** selects Vulkan on the same NVIDIA card without downloading CUDA. CPU is offered when no matching Vulkan device is present. Closing the prompt returns to setup. A card can appear under both APIs. TxtSense checks the engine and tests generation before saving the choice.
4. Select “The meeting was postponed until Monday.” Press Ctrl+Shift+Space for Explain or Ctrl+Alt+Space for Ask. Try “When is the meeting?” and a follow-up. Under **Settings → Local AI**, choose **Change** next to Processing to switch engines. Use **Manage models** to select another model or **Disable AI** to return to dictionary mode.
5. Use **Save** on a completed card, then open **Saved terms** from the right-click menu. **Settings → Storage → Clear cache** removes automatic AI explanations and leaves saved entries intact.
6. To report a response, use **Settings → About → Report AI response by email**. It opens an email draft with a recipient and subject only. Remove any identifying details from your description before sending.

## What the package contains

The build includes the WordNet dictionary, Python/Tk runtime and CPU and Vulkan llama.cpp backends. No GGUF weights, user configuration or lookup history ship in the package.

CPU and Vulkan run from the package. The optional CUDA engine lives in LocalState under engines/cuda-b13171. Setup verifies both archives and checks the extracted files against pinned SHA-256 values before activation. Update the folder version and src/store_cuda_files.py from verified archives when changing the CUDA release. The model server listens on loopback with a per-launch port and authentication key. New downloads and preferences live in the preview’s LocalState. Windows uninstall and Reset can remove these files. External GGUF files remain in place. First use preselects **Start TxtSense when I sign in**. Clear it to opt out before continuing. Closing setup without a choice leaves startup unchanged. Change it later under Settings → General. The manifest keeps the task disabled until setup is accepted. Windows user and policy restrictions take precedence. GitHub updates and the EXE installer flow remain disabled. General → Advanced settings opens the Store preferences editor. Save, exit and reopen to apply changes.

## Tray license and relink verification

Keep [PYSTRAY.txt](PYSTRAY.txt), COPYING and COPYING.LGPL in Notices and the full pystray source under _internal/pystray. Run scripts/verify_store.ps1 -MakeAppx $makeappx -CheckRelink on a test PC with Developer Mode. It uses a disposable package identity and marks a separate copy of the library to test actual imports. Repeat the manual instructions with the signed release before submission. Verify license permissions and file access with the final distribution terms.

## Third-party notices

Choose Settings → About → Third-party licenses to read the local notices. The Privacy policy button on the About tab opens the website. About shows the version and Store edition. The CUDA prompt also opens NVIDIA terms independently of downloading. Keep the upstream text files byte-identical. Review licenses.json, THIRD-PARTY.txt, scripts/store_notices.py and the model pins whenever dependencies change. Refresh the hash list only after verifying upstream terms. The build fails if notice verification fails.

## Offline data

The Store app keeps separate saved_terms.db and cache.db files in LocalState/data. Windows DPAPI protects saved text, answers and sources for the current Windows user. Each database has its own protected random key for matching records without storing readable lookup keys. Counts, save times and display preferences remain readable. Settings such as selected model paths are separate from these encrypted records. Programs running as the same Windows user can access that user's protected data.

Normal updates under the same package identity retain both databases. Reset or uninstall removes app-managed data, including saves and downloaded models. Reinstalling after uninstall starts fresh. Files selected outside package storage stay in place. The direct EXE has separate storage.

## Build

Use PowerShell 7 and a dedicated .cache/msix-build venv in this worktree. The Windows x64 wheel lock includes the direct pins from requirements-build.txt and requirements.txt plus transitive packages. Refresh the hashes when changing dependencies. To reinstall offline add --no-index --find-links=.cache/msix-wheels to the pip command if the wheels are available. Run setup once and use the same interpreter for tests and builds. Supply x64 MakeAppx.exe from the Windows SDK or Microsoft.Windows.SDK.BuildTools. This build used 10.0.28000.3231. Adjust the following paths for a fresh checkout.

```powershell
# First setup from the Store root with standard 64-bit CPython 3.13 and Tcl/Tk
py -3.13 -I -m venv .cache\msix-build
$python = '.\.cache\msix-build\Scripts\python.exe'
& $python -I -m pip --isolated install --only-binary=:all: --require-hashes -r packaging/msix/requirements.lock
$base = & $python -I -c "import sys; print(sys.base_prefix)"
$env:TCL_LIBRARY = "$base\tcl\tcl8.6"
$env:TK_LIBRARY = "$base\tcl\tk8.6"
$makeappx = '.\.cache\sdk\bin\10.0.28000.0\x64\makeappx.exe'
& $python -B -m unittest discover -s tests -v
.\scripts\build_store.ps1 -Python $python -MakeAppx $makeappx
```

The build scopes PATH and Tcl/Tk paths and clears inherited Python and Conda overrides. An archive check rejects missing Tk files, unexpected Python native sources and byte mismatches. See .cache/store/native-sources.csv. The package declares [Microsoft's desktop framework](https://learn.microsoft.com/en-us/troubleshoot/cpp/c-runtime-packages-desktop-bridge), Microsoft.VCLibs.140.00.UWPDesktop x64 >= 14.0.33728.0. The Store handles this dependency. For local registration verify it first with Get-AppxPackage Microsoft.VCLibs.140.00.UWPDesktop. The archive check rejects local VC runtime copies. For both packages from one checkout, see the [combined build](../../README.md#test-and-build-both-editions).

The output is `dist/store/TxtSense-Preview-x64.msix`. To update an existing local preview of the same app version, pass a higher revision such as `-PreviewRevision 1`. Windows can keep the old registration when both versions match. Release packaging always uses revision zero. The first build downloads the pinned WordNet and engine archives. Building the package requires no CUDA downloads. Keep several GB of local space free for staging and unpacking.

## Verify

Use Windows PowerShell 5.1 on a disposable test system with Developer Mode already enabled. Run from this worktree using the SDK path above.

```powershell
.\scripts\verify_store.ps1 -MakeAppx $makeappx
.\scripts\verify_store.ps1 -MakeAppx $makeappx -ModelPath 'D:\Models\your-model.gguf' -CheckUpdate
```

For a cached build, supply the MSIX file with `-PackagePath`. Both runs unpack the local build, register the files under the disposable TxtSense.LocalCheck identity, start the packaged executable with `--check-preview`, save a report in `.cache/verify-*.txt` and unregister the disposable copy. Checks include startup off/on/off and saving Advanced Settings. The script refuses to replace an existing registration. It installs no signing certificate.

With -CheckUpdate the script registers a higher development manifest version of the same build, checks encrypted records after the update, clears the cache, reopens the saved term, and checks removal of the data directory on uninstall. When a model is supplied, its SHA-256 must match before and after testing. Repeat with signed Store builds before release.

The isolated check uses a real Windows Edit selection, UI Automation element, hooks, registered hotkeys, WordNet and popup widgets. It simulates foreground eligibility, supplies the extracted text to the worker and posts shortcut messages. It avoids system input and clipboard fallback. If a shortcut is occupied, the report identifies temporary bindings.

The optional model check uses synthetic prompts to exercise CPU and each detected Vulkan GPU. To exercise NVIDIA CUDA0 too, append -CudaFixture .cache/probe-engines/cuda with an existing verified engine folder. The verifier stages it without VC libraries in the disposable profile and requires a successful CUDA0 run. The app checks file hashes before use. Test CUDA separately in Setup AI with an existing GGUF, then restart offline and check reuse. It verifies model path persistence, offload for GPU runs, authenticated generation, rejection of an unauthenticated request, model unloading and disabling AI. The independent clipboard test requires a private window station.

For a separate interactive test after verification, run `Add-AppxPackage -Register (Resolve-Path .cache/store/payload/TxtSense/AppxManifest.xml)` on a development machine. Start TxtSense from Start. Remove that preview in Windows Settings before rebuilding. Test physical shortcuts, PDF and browser selection, display scaling, and recovery with disposable data.

## Before publication

Describe the optional GitHub download and NVIDIA driver requirement in the listing and certification notes. Build with `-Release` and confirm the production identity matches Partner Center. Complete privacy, AI output safeguards and reporting review, license and redistribution checks for CUDA and other dependencies, clean Windows tests, signed Store update and removal checks, and certification. The Release audit rejects preview test entry points and standalone updater modules.
