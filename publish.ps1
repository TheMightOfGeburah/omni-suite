<#
.SYNOPSIS
    Secret-gated GitHub publisher for Omni Suite (Windows PowerShell).

.DESCRIPTION
    1. Runs scripts/audit_public_release.py (aborts on any finding).
    2. Runs the standalone pytest suite in an isolated temp OMNI_HOME (aborts on any failure).
    3. In -DryRun mode, prints the exact gh/git release commands and exits 0 without requiring gh auth.
    4. In live mode, verifies gh auth status, creates the GitHub repository, pushes main + tag,
       and creates the GitHub Release.
#>
[CmdletBinding()]
param(
    [string]$RepoName = "omni-suite",
    [ValidateSet("public", "private")]
    [string]$Visibility = "public",
    [string]$Version = "",
    [string]$Description = "Universal MCP Gateway, Token Optimizer, Harness & Multi-Agent Collaborator",
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Ensure TLS verification is never disabled in child processes.
Remove-Item Env:NODE_TLS_REJECT_UNAUTHORIZED -ErrorAction SilentlyContinue

$RepoRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$AuditScript = Join-Path $RepoRoot "scripts\audit_public_release.py"
$SrcDir = Join-Path $RepoRoot "src"
$TestsDir = Join-Path $RepoRoot "tests"

if (-not $Version) {
    $PyprojectPath = Join-Path $RepoRoot "pyproject.toml"
    if (Test-Path -LiteralPath $PyprojectPath) {
        $verMatch = Select-String -Path $PyprojectPath -Pattern '^\s*version\s*=\s*"([^"]+)"' | Select-Object -First 1
        if ($verMatch) {
            $Version = "v$($verMatch.Matches[0].Groups[1].Value)"
        }
    }
    if (-not $Version) {
        $Version = "v1.1.0"
    }
}

if (-not (Test-Path -LiteralPath $AuditScript)) {
    throw "Missing audit script: $AuditScript"
}

$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    throw "Python executable not found on PATH."
}

Write-Host "[publish] Step 1/4: Running zero-tolerance privacy & secret audit..."
& $PythonCmd.Source $AuditScript
if ($LASTEXITCODE -ne 0) {
    Write-Error "[publish] ABORTED: audit_public_release.py reported findings (exit $LASTEXITCODE)."
    exit $LASTEXITCODE
}

Write-Host "[publish] Step 2/4: Running standalone pytest suite (isolated temp state)..."
$TempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("omni-publish-test-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null

$PrevPythonPath = $env:PYTHONPATH
$PrevOmniHome = $env:OMNI_HOME
$PrevTelemetryDb = $env:OMNI_TOKEN_TELEMETRY_DB
$PrevCmdLogDir = $env:OMNI_CMD_LOG_DIR

try {
    $env:PYTHONPATH = if ($PrevPythonPath) { "$SrcDir;$PrevPythonPath" } else { $SrcDir }
    $env:OMNI_HOME = Join-Path $TempRoot "omni_home"
    $env:OMNI_TOKEN_TELEMETRY_DB = Join-Path $TempRoot "telemetry.sqlite3"
    $env:OMNI_CMD_LOG_DIR = Join-Path $TempRoot "cmd_logs"

    $PytestBaseTemp = Join-Path $TempRoot "pytest_tmp"
    & $PythonCmd.Source -m pytest -q --basetemp $PytestBaseTemp $TestsDir
    $pytestExit = $LASTEXITCODE
}
finally {
    if ($null -eq $PrevPythonPath) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue } else { $env:PYTHONPATH = $PrevPythonPath }
    if ($null -eq $PrevOmniHome) { Remove-Item Env:OMNI_HOME -ErrorAction SilentlyContinue } else { $env:OMNI_HOME = $PrevOmniHome }
    if ($null -eq $PrevTelemetryDb) { Remove-Item Env:OMNI_TOKEN_TELEMETRY_DB -ErrorAction SilentlyContinue } else { $env:OMNI_TOKEN_TELEMETRY_DB = $PrevTelemetryDb }
    if ($null -eq $PrevCmdLogDir) { Remove-Item Env:OMNI_CMD_LOG_DIR -ErrorAction SilentlyContinue } else { $env:OMNI_CMD_LOG_DIR = $PrevCmdLogDir }
    Remove-Item -LiteralPath $TempRoot -Recurse -Force -ErrorAction SilentlyContinue
}

if ($pytestExit -ne 0) {
    Write-Error "[publish] ABORTED: pytest failed (exit $pytestExit)."
    exit $pytestExit
}

$VisFlag = "--$Visibility"
$CmdRepoCreate = "gh repo create $RepoName $VisFlag --source `"$RepoRoot`" --remote origin --description `"$Description`" --push"
$CmdPushMain = "git -C `"$RepoRoot`" push -u origin main"
$CmdTag = "git -C `"$RepoRoot`" tag -f $Version"
$CmdPushTag = "git -C `"$RepoRoot`" push origin $Version"
$CmdRelease = "gh release create $Version --title `"Omni Suite $Version`" --generate-notes"

if ($DryRun) {
    Write-Host "[publish] Step 3/4: DRY RUN passed (audit clean + pytest green). Planned GitHub commands:"
    Write-Host "  $CmdRepoCreate"
    Write-Host "  $CmdPushMain"
    Write-Host "  $CmdTag"
    Write-Host "  $CmdPushTag"
    Write-Host "  $CmdRelease"
    exit 0
}

function Invoke-NativeCheck {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [Parameter(Mandatory = $true)][string[]]$ArgList
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @ArgList 2>&1 | Out-Null
        return [int]$LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
}

function Invoke-NativeStrict {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [Parameter(Mandatory = $true)][string[]]$ArgList,
        [Parameter(Mandatory = $true)][string]$Label
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @ArgList
        $code = [int]$LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    if ($code -ne 0) {
        throw "$Label failed with exit code $code"
    }
}

Write-Host "[publish] Step 4/4: Checking GitHub CLI authentication..."
$GhCmd = Get-Command gh -ErrorAction SilentlyContinue
if (-not $GhCmd) {
    Write-Host "[publish] GitHub CLI ('gh') is not installed. Install it from https://cli.github.com/ and run 'gh auth login'."
    exit 1
}

if ((Invoke-NativeCheck -Exe "gh" -ArgList @("auth", "status")) -ne 0) {
    Write-Host "[publish] GitHub CLI is not authenticated."
    Write-Host "Run the following command to authenticate, then re-run .\publish.ps1:"
    Write-Host "  gh auth login --web --git-protocol https"
    exit 1
}

Push-Location -LiteralPath $RepoRoot
try {
    if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot ".git"))) {
        throw "Repository at '$RepoRoot' is not a git repository. Run 'git init -b main' and commit first."
    }
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $status = & git status --porcelain
    }
    finally {
        $ErrorActionPreference = $prev
    }
    if ($status) {
        throw "Working tree has uncommitted changes. Commit or stash before publishing."
    }

    $hasOrigin = (Invoke-NativeCheck -Exe "git" -ArgList @("remote", "get-url", "origin")) -eq 0

    if (-not $hasOrigin) {
        Write-Host "[publish] Creating GitHub repository '$RepoName' ($Visibility)..."
        Invoke-NativeStrict -Exe "gh" -ArgList @("repo", "create", $RepoName, $VisFlag, "--source", $RepoRoot, "--remote", "origin", "--description", $Description, "--push") -Label "gh repo create"
    }
    else {
        Write-Host "[publish] Pushing main branch to origin..."
        Invoke-NativeStrict -Exe "git" -ArgList @("push", "-u", "origin", "main") -Label "git push main"
    }

    if ((Invoke-NativeCheck -Exe "git" -ArgList @("rev-parse", "-q", "--verify", "refs/tags/$Version")) -ne 0) {
        Invoke-NativeStrict -Exe "git" -ArgList @("tag", $Version) -Label "git tag"
    }

    Write-Host "[publish] Pushing tag $Version..."
    Invoke-NativeStrict -Exe "git" -ArgList @("push", "origin", $Version) -Label "git push tag"

    if ((Invoke-NativeCheck -Exe "gh" -ArgList @("release", "view", $Version)) -eq 0) {
        Write-Host "[publish] GitHub Release $Version already exists; skipping create."
    }
    else {
        Write-Host "[publish] Creating GitHub Release $Version..."
        Invoke-NativeStrict -Exe "gh" -ArgList @("release", "create", $Version, "--title", "Omni Suite $Version", "--generate-notes") -Label "gh release create"
    }

    Write-Host "[publish] Successfully published $RepoName ($Version)."
}
finally {
    Pop-Location
}
