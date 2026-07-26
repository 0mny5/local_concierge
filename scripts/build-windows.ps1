param(
    [string]$OutputDir = "dist\aicon-windows",
    [switch]$SkipPython,
    [switch]$NoEmbedSidecar,
    [switch]$ForceDockerGo
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root $OutputDir
$aiWork = Join-Path $root "python-ai"
$embeddedAsset = Join-Path $root "internal\infrastructure\runtime\assets\aicon-ai.exe"
$pythonSidecar = Join-Path $aiWork "dist\aicon-ai.exe"

function Test-Command($Name) {
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Resolve-RelativePath($BasePath, $TargetPath) {
    $baseFull = [System.IO.Path]::GetFullPath($BasePath).TrimEnd([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
    $targetFull = [System.IO.Path]::GetFullPath($TargetPath)
    $baseUri = New-Object System.Uri($baseFull)
    $targetUri = New-Object System.Uri($targetFull)
    $relativeUri = $baseUri.MakeRelativeUri($targetUri)
    return [System.Uri]::UnescapeDataString($relativeUri.ToString()).Replace('/', [System.IO.Path]::DirectorySeparatorChar)
}
function Invoke-GoBuild($Root, $OutputExe, [bool]$EmbedSidecar, [bool]$ForceDocker) {
    $tags = if ($EmbedSidecar) { "embed_ai" } else { "" }
    if ((Test-Command "go") -and -not $ForceDocker) {
        Push-Location $Root
        try {
            $env:GOOS = "windows"
            $env:GOARCH = "amd64"
            $env:CGO_ENABLED = "0"
            go test ./...
            $goArgs = @("build", "-trimpath", "-ldflags", "-s -w", "-o", $OutputExe)
            if ($tags) { $goArgs += @("-tags", $tags) }
            $goArgs += "./cmd"
            go @goArgs
        }
        finally {
            Pop-Location
            Remove-Item Env:\GOOS -ErrorAction SilentlyContinue
            Remove-Item Env:\GOARCH -ErrorAction SilentlyContinue
            Remove-Item Env:\CGO_ENABLED -ErrorAction SilentlyContinue
        }
        return
    }

    if (-not (Test-Command "docker")) {
        throw "Go was not found and Docker CLI is not available. Install Go or run this script from a shell where docker is available."
    }

    $outputRel = (Resolve-RelativePath $Root $OutputExe) -replace '\\','/'
    $tagArg = if ($tags) { "-tags $tags" } else { "" }
    Push-Location $Root
    try {
        docker run --rm `
            -v "${Root}:/src" `
            -w /src `
            golang:1.23-alpine `
            sh -c "go test ./... && GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags '-s -w' $tagArg -o /src/$outputRel ./cmd"
    }
    finally {
        Pop-Location
    }
}

New-Item -ItemType Directory -Force -Path $dist | Out-Null
$embedSidecar = -not $NoEmbedSidecar

if (-not $SkipPython) {
    Push-Location $aiWork
    try {
        if (-not (Test-Command "python")) {
            throw "Python was not found. Python is required to build the bundled AI sidecar."
        }
        if (-not (Test-Path ".venv")) {
            python -m venv .venv
        }
        & ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
        & ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller
        & ".\.venv\Scripts\python.exe" -m PyInstaller --onefile --name aicon-ai --paths . main.py
    }
    finally {
        Pop-Location
    }
}

if ($embedSidecar) {
    if (-not (Test-Path $pythonSidecar)) {
        throw "Python sidecar was not found at $pythonSidecar. Run without -SkipPython or build python-ai first."
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $embeddedAsset) | Out-Null
    Copy-Item -Force $pythonSidecar $embeddedAsset
}

try {
    Invoke-GoBuild -Root $root -OutputExe (Join-Path $dist "aicon.exe") -EmbedSidecar $embedSidecar -ForceDocker:$ForceDockerGo
}
finally {
    if ($embedSidecar -and (Test-Path $embeddedAsset)) {
        Remove-Item -Force $embeddedAsset
    }
}

if (-not $embedSidecar) {
    if (-not (Test-Path $pythonSidecar)) {
        throw "Python sidecar was not found at $pythonSidecar."
    }
    Copy-Item -Force $pythonSidecar (Join-Path $dist "aicon-ai.exe")
}

Copy-Item -Force (Join-Path $root "README.md") (Join-Path $dist "README.md")
if (Test-Path (Join-Path $root "docs\user-manual-ja.md")) {
    Copy-Item -Force (Join-Path $root "docs\user-manual-ja.md") (Join-Path $dist "user-manual-ja.md")
}

$packageType = if ($embedSidecar) { "single executable package" } else { "multi-file package" }
$sidecarNote = if ($embedSidecar) { "The local AI engine is embedded in aicon.exe and extracted to the user cache at runtime." } else { "aicon-ai.exe must stay next to aicon.exe." }

@"
AI Concierge for Windows

Package type:
  $packageType

Run:
  .\aicon.exe

Notes:
  $sidecarNote
  Ollama must be installed and running separately.
  If no Ollama model is installed, run setup-llm install.

Optional environment variables:
  AICON_API_URL   Use an already-running AI engine instead of the bundled sidecar.
  AICON_AI_EXE    Override the bundled AI engine executable path.
  AICON_LOG_DIR   Override AI engine log directory.
"@ | Set-Content -Encoding UTF8 (Join-Path $dist "PACKAGE_README.txt")

Write-Host "Package created: $dist"
if ($embedSidecar) {
    Write-Host "Created single executable: $dist\aicon.exe"
}