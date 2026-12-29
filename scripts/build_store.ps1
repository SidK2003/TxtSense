param(
    [string]$Python = ".\.cache\msix-build\Scripts\python.exe",
    [string]$MakeAppx = "makeappx.exe",
    [string]$OutputDirectory = "dist/store",
    [switch]$Release,
    [ValidateRange(0, 65535)][int]$PreviewRevision = 0
)

$ErrorActionPreference = "Stop"
if ($Release -and $PreviewRevision) { throw "PreviewRevision is for local preview packages only." }
Push-Location (Split-Path -Parent $PSScriptRoot)
$saved = @{}
foreach ($key in 'PATH','PYTHONPATH','PYTHONHOME','PYTHONNOUSERSITE','TCL_LIBRARY','TK_LIBRARY','PYINSTALLER_CONFIG_DIR','VIRTUAL_ENV','CONDA_PREFIX') {
    $saved[$key] = [Environment]::GetEnvironmentVariable($key)
}
try {
    $MakeAppx = (Get-Command $MakeAppx -CommandType Application).Source
    $Python = (Resolve-Path $Python).Path
    if ($Python -ne (Resolve-Path '.cache/msix-build/Scripts/python.exe').Path) { throw "Use the Store venv" }
    foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $null) }
    $env:PYTHONNOUSERSITE = "1"
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $base = & $Python -I -c "import sys;print(sys.base_prefix)"
    if ($LASTEXITCODE -or (Test-Path "$base/conda-meta")) { throw "Use standard CPython" }
    $env:PATH = "$(Split-Path $Python);$base;$base\DLLs;$env:PATH"
    $env:TCL_LIBRARY = "$base\tcl\tcl8.6"
    $env:TK_LIBRARY = "$base\tcl\tk8.6"
    & $Python -I -m pip check
    if ($LASTEXITCODE) { throw "Broken build dependencies" }
    $target = "Preview"
    $entry = "scripts/store_preview.py"
    $work = Join-Path $PWD ".cache/store"
    $extra = @("--exclude-module", "src.updates", "--exclude-module", "src.uninstall", "--exclude-module", "scripts.windows_app")
    if ($Release) {
        $target = "Release"
        $work = Join-Path $PWD ".cache/store-release"
        $entry = "scripts/store_app.py"
        $extra += @("--exclude-module", "scripts.check_store", "--exclude-module", "scripts.store_preview")
    }
    $stage = Join-Path $work "payload/TxtSense"
    New-Item -ItemType Directory -Force $work, $OutputDirectory | Out-Null
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $work "pyinstaller"
    & $Python -B -m scripts.prepare_dictionary
    if ($LASTEXITCODE) { throw "WordNet preparation failed" }
    $version = & $Python -B -c 'from src import __version__; print(__version__.split("-")[0]+".0")'
    if ($version -notmatch '^\d+\.\d+\.\d+\.0$') { throw "Invalid package version" }
    # Windows may keep the old registration when the preview version is unchanged.
    if ($PreviewRevision) { $version = ([version]$version).ToString(3) + ".$PreviewRevision" }
    & $Python -B -c 'from src.app_icon import load_app_icon; import sys; load_app_icon().save(sys.argv[1])' "$work/TxtSense.ico"
    if ($LASTEXITCODE) { throw "Icon generation failed" }

    & $Python -B -m PyInstaller --noconfirm --clean --onedir --windowed --noupx `
        --manifest "$PWD/packaging/msix/TxtSense.exe.manifest" --name TxtSense --icon "$work/TxtSense.ico" --paths . --additional-hooks-dir "$PWD/packaging/msix/hooks" --hidden-import pystray._win32 `
        --add-data "$PWD/assets/wordnet/wordnet-2025.sqlite3;assets/wordnet" `
        --add-data "$PWD/assets/wordnet/*.txt;assets/wordnet" `
        --add-data "$PWD/assets/wordnet/LICENSE.md;assets/wordnet" `
        --add-data "$PWD/assets/new symbol.png;assets" --add-data "$PWD/assets/actions/*.png;assets/actions" `
        --add-data "$PWD/LICENSE;." --specpath $work --workpath "$work/build" `
        --distpath "$work/payload" @extra $entry
    if ($LASTEXITCODE) { throw "Freezing failed" }
    # CPython's freeze hook collects an app-local runtime. Use the Store framework instead.
    foreach ($dll in 'VCRUNTIME140.dll','VCRUNTIME140_1.dll') {
        $localCopy = Join-Path $stage "_internal/$dll"
        if (Test-Path -LiteralPath $localCopy) { Remove-Item -LiteralPath $localCopy }
    }
    & $Python -B -m scripts.store_tray_license $stage
    if ($LASTEXITCODE) { throw "Tray source staging failed" }
    & $Python -B -m scripts.stage_store_engines "$stage/_internal/engines"
    if ($LASTEXITCODE) { throw "AI engine staging failed" }
    & $Python -B -m scripts.store_notices $stage
    if ($LASTEXITCODE) { throw "Third-party notice staging failed" }
    New-Item -ItemType Directory -Force "$stage/Logos" | Out-Null
    & $Python -B -c 'from src.app_icon import load_app_icon; import sys; icon=load_app_icon(); [icon.resize((n,n)).save(sys.argv[1]+"/"+name+".png") for name,n in [("Store",50),("Tile",150),("Small",44)]]' "$stage/Logos"
    if ($LASTEXITCODE) { throw "Logo generation failed" }
    & $Python -B -m scripts.store_identity render $work $target $version
    if ($LASTEXITCODE) { throw "Manifest generation failed" }
    $candidate = "$work/candidate.msix"
    & $MakeAppx pack /o /h SHA256 /d $stage /p $candidate
    if ($LASTEXITCODE) { throw "MSIX packaging failed" }
    & $Python -B -m scripts.audit_store_native $candidate $work
    if ($LASTEXITCODE) { throw "Store native dependency check failed" }
    & $Python -B -m scripts.store_identity audit $work $target $version
    if ($LASTEXITCODE) { throw "Package identity or entry point check failed" }
    Copy-Item -LiteralPath $candidate -Destination (Join-Path $OutputDirectory "TxtSense-$target-x64.msix") -Force
} finally {
    foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key]) }
    Pop-Location
}
