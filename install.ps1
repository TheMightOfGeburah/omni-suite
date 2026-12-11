<#
.SYNOPSIS
    One-command Windows installer for Omni Suite.

.DESCRIPTION
    Installs Omni Suite into an isolated virtual environment at
    %LOCALAPPDATA%\omni-suite\.venv using uv (when available) or
    python -m venv + pip, wires the CLI entrypoints onto User PATH
    without duplicates or self-looping stubs, and runs omni-doctor.

.PARAMETER RepoUrl
    Optional remote git URL to install from instead of a local checkout.

.PARAMETER Ref
    Optional git branch, tag, or commit when installing from -RepoUrl.

.PARAMETER InstallDir
    Target base directory (default: %LOCALAPPDATA%\omni-suite).

.PARAMETER Dev
    Install optional development dependencies (pytest).

.PARAMETER DryRun
    Show planned installation steps without modifying disk or PATH.
#>
[CmdletBinding()]
param(
    [string]$RepoUrl = "",
    [string]$Ref = "",
    [string]$InstallDir = "",
    [switch]$Dev,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Ensure TLS verification is never disabled in child processes.
Remove-Item Env:NODE_TLS_REJECT_UNAUTHORIZED -ErrorAction SilentlyContinue

if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    $baseLocal = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HOME "AppData\Local" }
    $InstallDir = Join-Path $baseLocal "omni-suite"
}

$VenvDir = Join-Path $InstallDir ".venv"
$ScriptsDir = Join-Path $VenvDir "Scripts"
$VenvPython = Join-Path $ScriptsDir "python.exe"
$DoctorExe = Join-Path $ScriptsDir "omni-doctor.exe"

$ScriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$LocalPyproject = Join-Path $ScriptRoot "pyproject.toml"

if ([string]::IsNullOrWhiteSpace($RepoUrl)) {
    if (Test-Path -LiteralPath $LocalPyproject) {
        $InstallSource = $ScriptRoot
        $IsLocal = $true
    }
    elseif ($env:OMNI_REPO_URL) {
        $RepoUrl = $env:OMNI_REPO_URL
        $IsLocal = $false
    }
    else {
        throw "No local pyproject.toml found at '$ScriptRoot'. Pass -RepoUrl <git-url> or run from an Omni Suite checkout."
    }
}
else {
    $IsLocal = $false
}

if (-not $IsLocal) {
    $gitSpec = "git+$RepoUrl"
    if (-not [string]::IsNullOrWhiteSpace($Ref)) {
        $gitSpec = "$gitSpec@$Ref"
    }
    $InstallSource = $gitSpec
}

$UvCmd = Get-Command uv -ErrorAction SilentlyContinue
$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    $PythonCmd = Get-Command py -ErrorAction SilentlyContinue
}
if (-not $UvCmd -and -not $PythonCmd) {
    throw "Neither 'uv' nor 'python' was found on PATH. Install Python 3.10+ or uv first."
}

$PackageTarget = if ($IsLocal) {
    if ($Dev) { "$InstallSource[dev]" } else { $InstallSource }
}
else {
    if ($Dev) { "omni-suite[dev] @ $InstallSource" } else { $InstallSource }
}

function Normalize-PathEntry {
    param([string]$Entry)
    if ([string]::IsNullOrWhiteSpace($Entry)) { return "" }
    return $Entry.Trim().TrimEnd('\', '/').ToLowerInvariant()
}

function Add-UserPathIdempotent {
    param([string]$TargetDir)
    $normTarget = Normalize-PathEntry $TargetDir
    $currentUserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($null -eq $currentUserPath) { $currentUserPath = "" }

    $segments = @()
    $seen = New-Object 'System.Collections.Generic.HashSet[string]'
    foreach ($seg in ($currentUserPath -split ';')) {
        $trimmed = $seg.Trim()
        if ([string]::IsNullOrWhiteSpace($trimmed)) { continue }
        $norm = Normalize-PathEntry $trimmed
        if ($seen.Add($norm)) {
            $segments += $trimmed
        }
    }

    $added = $false
    if (-not $seen.Contains($normTarget)) {
        $segments += $TargetDir
        $added = $true
    }

    $newUserPath = ($segments -join ';')
    if ($added) {
        [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
    }

    $procParts = ($env:PATH -split ';') | ForEach-Object { Normalize-PathEntry $_ }
    if ($procParts -notcontains $normTarget) {
        $env:PATH = "$TargetDir;$env:PATH"
    }
    return $added
}

function Test-NoSelfLoopStubs {
    param([string]$Dir)
    if (-not (Test-Path -LiteralPath $Dir)) { return }
    $stubs = Get-ChildItem -LiteralPath $Dir -Filter "omni-*.cmd" -ErrorAction SilentlyContinue
    foreach ($stub in $stubs) {
        $content = Get-Content -LiteralPath $stub.FullName -Raw -ErrorAction SilentlyContinue
        if ($content -match [regex]::Escape($stub.BaseName) -and $content -notmatch "python\.exe") {
            throw "Detected potentially self-looping wrapper stub: $($stub.FullName)"
        }
    }
}

Write-Host "[omni-install] Source : $PackageTarget"
Write-Host "[omni-install] Venv   : $VenvDir"
Write-Host "[omni-install] Engine : $(if ($UvCmd) { 'uv' } else { 'python -m venv + pip' })"

if ($DryRun) {
    Write-Host "[omni-install] DRY RUN — no files or PATH entries will be modified."
    if ($UvCmd) {
        Write-Host "  1. uv venv `"$VenvDir`""
        Write-Host "  2. uv pip install --python `"$VenvPython`" --upgrade `"$PackageTarget`""
        Write-Host "  3. Ensure `"$ScriptsDir`" is on User PATH (idempotent, deduplicated)"
        Write-Host "  4. `"$DoctorExe`""
    }
    else {
        Write-Host "  1. $($PythonCmd.Source) -m venv `"$VenvDir`""
        Write-Host "  2. `"$VenvPython`" -m pip install --upgrade pip"
        Write-Host "  3. `"$VenvPython`" -m pip install --upgrade `"$PackageTarget`""
        Write-Host "  4. Ensure `"$ScriptsDir`" is on User PATH (idempotent, deduplicated)"
        Write-Host "  5. `"$DoctorExe`""
    }
    exit 0
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

if ($UvCmd) {
    & uv venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "uv venv failed with exit code $LASTEXITCODE" }
    & uv pip install --python $VenvPython --upgrade $PackageTarget
    if ($LASTEXITCODE -ne 0) { throw "uv pip install failed with exit code $LASTEXITCODE" }
}
else {
    if ($PythonCmd.Name -eq "py.exe" -or $PythonCmd.Name -eq "py") {
        & $PythonCmd.Source -3 -m venv $VenvDir
    }
    else {
        & $PythonCmd.Source -m venv $VenvDir
    }
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed with exit code $LASTEXITCODE" }
    & $VenvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed with exit code $LASTEXITCODE" }
    & $VenvPython -m pip install --upgrade $PackageTarget
    if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE" }
}

Test-NoSelfLoopStubs -Dir $ScriptsDir
$pathAdded = Add-UserPathIdempotent -TargetDir $ScriptsDir
if ($pathAdded) {
    Write-Host "[omni-install] Added '$ScriptsDir' to User PATH (restart open shells to pick it up globally)."
}
else {
    Write-Host "[omni-install] '$ScriptsDir' is already on User PATH."
}

Write-Host "[omni-install] Running omni-doctor..."
if (Test-Path -LiteralPath $DoctorExe) {
    & $DoctorExe
}
else {
    & $VenvPython -m omni_suite.doctor
}
if ($LASTEXITCODE -ne 0) {
    throw "omni-doctor exited with code $LASTEXITCODE"
}

Write-Host "[omni-install] Done. Run 'omni-setup --dry-run' to preview client configuration."
