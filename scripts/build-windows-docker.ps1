param(
    [string]$OutputDir = "dist\aicon-windows"
)

$ErrorActionPreference = "Stop"

$script = Join-Path $PSScriptRoot "build-windows.ps1"
& $script -OutputDir $OutputDir -ForceDockerGo