[CmdletBinding()]
param(
    [switch]$InstallOnly,
    [switch]$Yes,
    [switch]$Help,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ForwardArguments
)

$ErrorActionPreference = "Stop"
$ScriptDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path

if ($Help) {
    Write-Host @"
RepoShuttle Windows launcher

Usage:
  .\Run RepoShuttle.ps1 [-Yes] [-InstallOnly] [application options]

Options:
  -Yes          Approve missing dependency installation
  -InstallOnly  Install/check dependencies without starting the UI
  -Help         Show this help
"@
    exit 0
}

function Write-Step {
    param([string]$Message)
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Refresh-ProcessPath {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

function Test-GitLfs {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        return $false
    }
    & git lfs version *> $null
    return $LASTEXITCODE -eq 0
}

function Get-PythonCommand {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        return @{ Command = "py"; Prefix = @("-3") }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        return @{ Command = "python"; Prefix = @() }
    }
    if (Get-Command python3 -ErrorAction SilentlyContinue) {
        return @{ Command = "python3"; Prefix = @() }
    }
    return $null
}

function Test-PythonVersion {
    $python = Get-PythonCommand
    if (-not $python) {
        return $false
    }
    & $python.Command @($python.Prefix) -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
    return $LASTEXITCODE -eq 0
}

function Test-Dependencies {
    return (
        (Test-PythonVersion) -and
        (Get-Command git -ErrorAction SilentlyContinue) -and
        (Test-GitLfs)
    )
}

function Confirm-DependencyInstall {
    if ($Yes) {
        return
    }
    $answer = Read-Host "Python, Git, and/or Git LFS are missing. Install them now? [Y/n]"
    if ($answer -and $answer -notmatch "^[Yy]") {
        throw "Installation cancelled."
    }
}

function Install-WithWinget {
    param([string]$Id)
    Write-Step "Installing $Id with WinGet"
    & winget install --id $Id --exact --silent `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "WinGet could not install $Id (exit code $LASTEXITCODE)."
    }
}

function Install-Dependencies {
    Confirm-DependencyInstall

    if (Get-Command winget -ErrorAction SilentlyContinue) {
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
            Install-WithWinget "Git.Git"
        }
        if (-not (Test-PythonVersion)) {
            Install-WithWinget "Python.Python.3.13"
        }
        if (-not (Test-GitLfs)) {
            Install-WithWinget "GitHub.GitLFS"
        }
    }
    elseif (Get-Command choco -ErrorAction SilentlyContinue) {
        Write-Step "Installing dependencies with Chocolatey"
        & choco install -y git python git-lfs
        if ($LASTEXITCODE -ne 0) {
            throw "Chocolatey dependency installation failed."
        }
    }
    else {
        throw @"
Neither WinGet nor Chocolatey is available.
Install Microsoft's App Installer (which provides WinGet), then rerun:
https://aka.ms/getwinget
"@
    }

    Refresh-ProcessPath
}

if (-not (Test-Dependencies)) {
    Install-Dependencies
}

Refresh-ProcessPath

if (-not (Test-Dependencies)) {
    throw "Installation finished, but Python 3.10+, Git, or Git LFS is not available. Restart Windows and run this launcher again."
}

& git lfs install *> $null

Write-Step "Dependencies are ready"
& git --version
& git lfs version
$python = Get-PythonCommand
& $python.Command @($python.Prefix) --version

if ($InstallOnly) {
    Write-Host "`nInstallation complete." -ForegroundColor Green
    exit 0
}

$application = Join-Path $ScriptDirectory "reposhuttle.py"
$arguments = @($python.Prefix) + @($application, "--ui") + @($ForwardArguments)
& $python.Command @arguments
exit $LASTEXITCODE
