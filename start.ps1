# One-command start for Windows:  powershell -ExecutionPolicy Bypass -File .\start.ps1
# git pull -> install what changed -> build the UI if needed -> start the app -> open the browser.

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$Port = if ($env:PORT) { $env:PORT } else { "8765" }
$Url = "http://127.0.0.1:$Port"

function Step($msg) { Write-Host "== $msg" -ForegroundColor Cyan }

function Get-TextHash([string]$text) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($text)
    ([System.BitConverter]::ToString($sha.ComputeHash($bytes))).Replace("-", "")
}

function Get-FilesHash([string[]]$paths) {
    $parts = foreach ($p in $paths) {
        if (Test-Path -LiteralPath $p -PathType Container) {
            Get-ChildItem -LiteralPath $p -Recurse -File | Sort-Object FullName | ForEach-Object {
                $_.FullName.Substring($PSScriptRoot.Length) + ":" + (Get-FileHash -LiteralPath $_.FullName).Hash
            }
        } elseif (Test-Path -LiteralPath $p) {
            $p + ":" + (Get-FileHash -LiteralPath $p).Hash
        }
    }
    Get-TextHash ($parts -join "`n")
}

# Already running? Just open it.
try {
    Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$Url/api/health" | Out-Null
    Write-Host "The app is already running at $Url"
    Start-Process $Url
    exit 0
} catch { }

Step "git pull"
git pull --ff-only
if ($LASTEXITCODE -ne 0) {
    Write-Warning "git pull did not complete (offline, no remote yet, or local changes). Starting with the files on this computer."
}

Step "Python environment"
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    $created = $false
    foreach ($cand in @(@("py", "-3"), @("python"), @("python3"))) {
        if (Get-Command $cand[0] -ErrorAction SilentlyContinue) {
            $exe = $cand[0]
            $rest = @($cand | Select-Object -Skip 1) + @("-m", "venv", ".venv")
            & $exe @rest
            if ($LASTEXITCODE -eq 0) { $created = $true; break }
        }
    }
    if (-not $created) { throw "Python 3.10+ is needed. Install it from python.org, then run this again." }
}
$ReqHash = (Get-FileHash requirements.txt).Hash
$ReqStamp = ".venv\.requirements.sha256"
if (-not (Test-Path $ReqStamp) -or (Get-Content $ReqStamp -Raw).Trim() -ne $ReqHash) {
    Write-Host "Installing Python packages..."
    & $Py -m pip install --disable-pip-version-check -q -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed." }
    Set-Content -LiteralPath $ReqStamp -Value $ReqHash -Encoding ascii
} else {
    Write-Host "Python packages are up to date."
}

Step "Frontend"
$Dist = "frontend\dist\index.html"
$BuildStamp = "frontend\dist\.build.sha256"
$SrcHash = Get-FilesHash @("frontend\src", "frontend\index.html", "frontend\vite.config.ts", "frontend\package-lock.json", "frontend\tsconfig.json", "frontend\scripts")
$needBuild = -not (Test-Path $Dist) -or -not (Test-Path $BuildStamp) -or (Get-Content $BuildStamp -Raw).Trim() -ne $SrcHash
if ($needBuild) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "Node.js 16+ is needed to build the UI. Install it from nodejs.org, then run this again."
    }
    $npmCache = @()
    if (-not $env:NPM_CONFIG_CACHE) { $npmCache = @("--cache", (Join-Path $PSScriptRoot ".cache\npm")) }
    Push-Location frontend
    try {
        $LockHash = (Get-FileHash package-lock.json).Hash
        $LockStamp = "node_modules\.package-lock.sha256"
        if (-not (Test-Path $LockStamp) -or (Get-Content $LockStamp -Raw).Trim() -ne $LockHash) {
            Write-Host "Installing frontend packages..."
            npm ci --no-audit --no-fund @npmCache
            if ($LASTEXITCODE -ne 0) { throw "npm ci failed." }
            Set-Content -LiteralPath $LockStamp -Value $LockHash -Encoding ascii
        }
        Write-Host "Building the UI..."
        npm run build --silent
        if ($LASTEXITCODE -ne 0) { throw "The UI build failed." }
    } finally { Pop-Location }
    Set-Content -LiteralPath $BuildStamp -Value $SrcHash -Encoding ascii
} else {
    Write-Host "UI is up to date."
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Warning "Created .env from .env.example. Put your ANTHROPIC_API_KEY in it to turn the coach on."
}

Step "Starting on $Url"
try { $Host.UI.RawUI.WindowTitle = "LeetCode coach - keep this window open" } catch { }
Write-Host "Keep this window open while you practise. Closing it stops the app (Ctrl+C also stops it)." -ForegroundColor Yellow
Start-Job -ArgumentList $Url -ScriptBlock {
    param($u)
    for ($i = 0; $i -lt 60; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 "$u/api/health" | Out-Null; Start-Process $u; return }
        catch { Start-Sleep -Milliseconds 500 }
    }
} | Out-Null
& $Py -m uvicorn app.main:app --host 127.0.0.1 --port $Port
