param([string]$MakeAppx = "makeappx.exe", [string]$ModelPath, [switch]$CheckUpdate, [string]$CudaFixture, [switch]$CheckRelink,
      [string]$PackagePath = "dist/store/TxtSense-Preview-x64.msix")
$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $arguments = "--check-preview"
    if ($ModelPath) {
        $model = (Resolve-Path -LiteralPath $ModelPath).Path
        if ([IO.Path]::GetExtension($model) -ne ".gguf") { throw "Choose an existing GGUF file." }
        if ($CheckUpdate) { $modelHash = (Get-FileHash -LiteralPath $model).Hash }
        $arguments += ' "' + $model + '"'
    }
    $name = "TxtSense.DictionaryPreview"
    # The manual trial may be running. Never register or remove its identity here.
    $folder = Join-Path $PWD (".cache/verify-" + [guid]::NewGuid().ToString("N"))
    $package = (Resolve-Path -LiteralPath $PackagePath).Path
    & $MakeAppx unpack /p $package /d $folder *> "$folder.log"
    if ($LASTEXITCODE) { throw "Unpack failed. Check $folder.log" }
    $manifest = Join-Path $folder "AppxManifest.xml"
    [xml]$metadata = Get-Content -Raw $manifest
    if ($metadata.Package.Identity.Name -ne $name -or
        $metadata.Package.Identity.Publisher -ne "CN=TxtSense Development") { throw "Unexpected preview identity" }
    $name = if ($CheckRelink) { "TxtSense.LocalTray" } else { "TxtSense.LocalCheck" }
    if (Get-AppxPackage -Name $name) { throw "Existing test registration. Leaving it untouched." }
    $metadata.Package.Identity.Name = $name
    $metadata.Package.Identity.Publisher = "CN=TxtSense Local Development"
    $metadata.Save($manifest)
    if ($CheckRelink) {
        $source = Join-Path $folder "_internal\pystray\__init__.py"
        [IO.File]::AppendAllText($source, "`nTXTSENSE_RELINK_PROBE = True`n")
    }
    $exe = Join-Path $folder "TxtSense.exe"
    Add-AppxPackage -Register $manifest
    $preview = Get-AppxPackage -Name $name
    if (!$preview -or $preview.InstallLocation -ne $folder) { throw "Unexpected preview location" }
    try {
        $report = Join-Path $env:LOCALAPPDATA "Packages\$($preview.PackageFamilyName)\LocalState\preview-check.txt"
        if ($CudaFixture) {
            if (!$ModelPath) { throw "CUDA testing requires a model" }
            $cuda = Join-Path (Split-Path -Parent $report) "engines\cuda-b13171"
            if (Test-Path $cuda) { throw "Existing CUDA profile" }
            New-Item -ItemType Directory -Path $cuda -Force | Out-Null
            Get-ChildItem -LiteralPath $CudaFixture -File |
                Where-Object { $_.Name -notmatch '^(msvcp|vcruntime)14.*\.dll$' } |
                Copy-Item -Destination $cuda
        }
        if (Test-Path $report) { throw "Unexpected previous report" }
        Invoke-CommandInDesktopPackage -PackageFamilyName $preview.PackageFamilyName -AppId TxtSense -Command $exe -Args $arguments
        # Intermediate progress can contain "passed". Only the final line signals success.
        $success = '(?m)^PASS\s*\z'
        $timeout = (Get-Date).AddSeconds(300)
        do {
            Start-Sleep -Milliseconds 400
            if (Test-Path $report) {
                $result = Get-Content -Raw $report
                if ($result -cmatch $success -or $result -match "Traceback") { break }
            }
        } while ((Get-Date) -lt $timeout)
        $result | Tee-Object -FilePath "$folder.txt"
        if ($result -cnotmatch $success) { throw "Packaged checks failed" }
        if ($CheckRelink -and $result -notmatch 'Modified pystray loaded') { throw "Relink check failed" }
        if ($CudaFixture -and $result -notmatch 'CUDA0 external GGUF') { throw "CUDA test did not run" }
        if ($CheckUpdate) {
            Get-Process -Name TxtSense -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -eq $exe } | Wait-Process -Timeout 15
            # Use a higher development manifest version under the same package family.
            $state = Split-Path -Parent $report
            $next = "$folder-update"
            & $MakeAppx unpack /p $package /d $next *> "$next.log"
            if ($LASTEXITCODE) { throw "Update unpack failed" }
            $nextManifest = Join-Path $next "AppxManifest.xml"
            $version = [version]$metadata.Package.Identity.Version
            $newVersion = "$($version.Major).$($version.Minor).$($version.Build + 1).0"
            $metadata.Package.Identity.Version = $newVersion
            $metadata.Save($nextManifest)
            Add-AppxPackage -Register $nextManifest
            $updated = Get-AppxPackage -Name $name
            if (!$updated -or $updated.PackageFamilyName -ne $preview.PackageFamilyName -or
                $updated.Version -ne $newVersion -or $updated.InstallLocation -ne $next) {
                throw "Unexpected update identity"
            }
            $preview = $updated
            $updateReport = Join-Path $state "update-check.txt"
            if (Test-Path $updateReport) { throw "Unexpected previous update report" }
            Invoke-CommandInDesktopPackage -PackageFamilyName $preview.PackageFamilyName -AppId TxtSense -Command (Join-Path $next "TxtSense.exe") -Args "--check-update"
            $timeout = (Get-Date).AddSeconds(45)
            do {
                Start-Sleep -Milliseconds 400
                if (Test-Path $updateReport) {
                    $check = Get-Content -Raw $updateReport
                    if ($check) { break }
                }
            } while ((Get-Date) -lt $timeout)
            $check | Tee-Object -FilePath "$next.txt"
            if ($check -notmatch '^PASS') { throw "Update storage verification failed" }
        }
    } finally {
        $active = Get-AppxPackage -Name $name
        if ($active -and $active.InstallLocation -in @($folder, "$folder-update")) {
            Remove-AppxPackage -Package $active.PackageFullName
        }
    }
    if ($CheckUpdate) {
        if (Test-Path "$state/data") { throw "App data remains after removal" }
        if ($ModelPath -and (Get-FileHash -LiteralPath $model).Hash -ne $modelHash) {
            throw "External GGUF changed"
        }
        Write-Output "Uninstall removed managed data. External model check passed."
    }
} finally {
    Pop-Location
}
