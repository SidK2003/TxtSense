#requires -Version 7.0
param(
    [string]$ExePython = ".cache/windows-build/Scripts/python.exe",
    [string]$MakeAppx = "makeappx.exe",
    [string]$OutputDirectory = "dist/packages",
    [switch]$Release
)

$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $commit = git rev-parse HEAD
    if ($LASTEXITCODE) { throw "Cannot determine source commit." }
    $changes = git status --porcelain
    if ($LASTEXITCODE) { throw "Cannot determine source status." }
    $shell = Join-Path $PSHOME "pwsh.exe"
    $ExePython = (Resolve-Path $ExePython).Path
    $storePython = (Resolve-Path ".cache/msix-build/Scripts/python.exe").Path
    $MakeAppx = (Get-Command $MakeAppx -CommandType Application).Source
    $targets = [ordered]@{ exe = $ExePython; preview = $storePython }
    if ($Release) { $targets["release"] = $storePython }
    $version = & $ExePython -B -c "from src import __version__; print(__version__)"
    if ($LASTEXITCODE) { throw "Cannot read app version." }

    foreach ($target in $targets.Keys) {
        $python = $targets[$target]
        $out = Join-Path $OutputDirectory $target
        $build = @("-NoProfile", "-File")
        if ($target -eq "exe") {
            $build += "scripts/build_windows.ps1"
            $names = "installTxtSense.exe", "installQMF.exe"
        } else {
            $build += "scripts/build_store.ps1", "-MakeAppx", $MakeAppx
            if ($target -eq "release") { $build += "-Release" }
            $edition = if ($target -eq "release") { "Release" } else { "Preview" }
            $names = @("TxtSense-$edition-x64.msix")
        }
        & $shell @build -Python $python -OutputDirectory $out
        if ($LASTEXITCODE) { throw "Build failed for $target." }
        $hashes = [ordered]@{}
        foreach ($name in $names) {
            $hashes[$name] = (Get-FileHash -LiteralPath (Join-Path $out $name) -Algorithm SHA256).Hash
        }
        if ($target -eq "exe" -and $hashes[$names[0]] -ne $hashes[$names[1]]) {
            throw "Installer aliases differ."
        }
        $packages = & $python -I -m pip list --format=json --disable-pip-version-check
        if ($LASTEXITCODE) { throw "Cannot record $target dependencies." }
        if ((git rev-parse HEAD) -ne $commit -or (git status --porcelain | Out-String) -ne ($changes | Out-String)) {
            throw "Source changed during packaging. Rebuild from one checkout."
        }
        $record = [ordered]@{
            commit = $commit
            dirty = [bool]$changes
            version = $version
            target = $target
            python = (& $python -I --version)
            dependencies = ($packages | ConvertFrom-Json)
            sha256 = $hashes
        }
        $record | ConvertTo-Json -Depth 5 | Tee-Object -FilePath (Join-Path $out "build.json")
    }
} finally {
    Pop-Location
}
