<#
Installs itu-sdk for the current user and puts the `itu` command on PATH.

    .\install.ps1                          # from PyPI
    .\install.ps1 -Source C:\Dev\itu-sdk   # from a local clone (editable)
    .\install.ps1 -Skills                  # also install the agent skill for Claude, Codex and Gemini
#>
param(
    [string]$Source = "itu-sdk",
    [switch]$Skills
)
$ErrorActionPreference = "Stop"

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
if (-not $python) { throw "Python 3.10+ not found. Install it from https://www.python.org/downloads/ and try again." }
$python = $python.Source

$target = if (Test-Path $Source) { @("-e", (Resolve-Path $Source).Path) } else { @($Source) }
Write-Host "Installing itu-sdk with $python ..."
& $python -m pip install --user --upgrade @target
if ($LASTEXITCODE) { throw "pip install failed." }

& $python -m itu_sdk setup
if ($LASTEXITCODE) { throw "Couldn't put itu on PATH." }

# Make `itu` usable in this window too.
$scripts = & $python -c "import itu_sdk.setup_path as s; print(s.scripts_folder() or '')"
if ($scripts -and -not (($env:Path -split ";") -contains $scripts)) { $env:Path += ";$scripts" }

if ($Skills) { & $python -m itu_sdk skills install }

Write-Host ""
Write-Host "Done. Next: run 'itu login'. Restart other terminals and AI agent apps so they find 'itu'."
