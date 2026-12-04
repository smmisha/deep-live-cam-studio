param(
    [string]$InstallDir = $(
        if ($PSScriptRoot -and (Split-Path -Leaf $PSScriptRoot) -eq "installer-src") {
            Split-Path -Parent $PSScriptRoot
        } elseif ($PSScriptRoot) {
            $PSScriptRoot
        } else {
            "C:\DeepLiveCamStudio"
        }
    ),
    [switch]$InstallOBS,
    [switch]$SkipModels,
    [switch]$DryRun,
    [ValidateSet("auto", "cuda", "dml", "cpu")]
    [string]$ForceProvider = "auto"
)

$ErrorActionPreference = "Continue"

try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

$logFile = Join-Path $InstallDir "install.log"
function Log([string]$msg) {
    $ts = Get-Date -Format "HH:mm:ss"
    $line = "$ts $msg"
    Write-Host $line
    if (-not $DryRun) {
        if (-not (Test-Path $InstallDir)) {
            New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
        }
        $line | Out-File -FilePath $logFile -Append -Encoding UTF8
    }
}

function Find-Python312 {
    $candidates = New-Object System.Collections.ArrayList
    foreach ($known in @(
        "$env:LocalAppData\Programs\Python\Python312\python.exe",
        "$env:ProgramFiles\Python312\python.exe",
        "C:\Python312\python.exe"
    )) {
        if ($known -and (Test-Path $known)) {
            [void]$candidates.Add(@($known))
        }
    }
    foreach ($cmdName in @("python", "python3")) {
        $resolved = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($resolved -and $resolved.Source -and ($resolved.Source -notmatch '\\WindowsApps\\')) {
            [void]$candidates.Add(@($resolved.Source))
        }
    }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher -and $pyLauncher.Source) {
        [void]$candidates.Add(@($pyLauncher.Source, "-3.12"))
        [void]$candidates.Add(@($pyLauncher.Source, "-3.11"))
        [void]$candidates.Add(@($pyLauncher.Source, "-3.10"))
    }
    foreach ($cand in $candidates) {
        try {
            $cmd = $cand[0]
            $cmdArgs = if ($cand.Count -gt 1) { @($cand[1..($cand.Count - 1)]) } else { @() }
            $ver = & $cmd @cmdArgs --version 2>&1 | Out-String
            if ($LASTEXITCODE -eq 0 -and $ver -match "Python 3\.(\d+)") {
                $minor = [int]$Matches[1]
                if ($minor -ge 10 -and $minor -le 12) {
                    return $cand
                }
            }
        } catch {}
    }
    return $null
}

function Detect-GpuVendor {
    try {
        $gpus = Get-CimInstance -ClassName Win32_VideoController -ErrorAction SilentlyContinue
        $names = @($gpus | ForEach-Object { $_.Name })
        if ($names | Where-Object { $_ -match "NVIDIA" }) {
            return @{ Vendor = "nvidia"; Names = ($names -join ", ") }
        }
        if ($names | Where-Object { $_ -match "AMD|Radeon|Intel|Arc" }) {
            return @{ Vendor = "dml"; Names = ($names -join ", ") }
        }
    } catch {}
    return @{ Vendor = "cpu"; Names = "Unknown" }
}

Log "=== Deep-Live-Cam Studio Web Installer ==="
Log "InstallDir: $InstallDir"
Log "Options: ForceProvider=$ForceProvider, InstallOBS=$InstallOBS, SkipModels=$SkipModels, DryRun=$DryRun"

$gpuInfo = Detect-GpuVendor
Log "Detected GPU(s): $($gpuInfo.Names) -> profile=$($gpuInfo.Vendor)"

$targetProvider = if ($ForceProvider -ne "auto") {
    $ForceProvider
} elseif ($gpuInfo.Vendor -eq "nvidia") {
    "cuda"
} elseif ($gpuInfo.Vendor -eq "dml") {
    "dml"
} else {
    "cpu"
}
Log "Target ONNX Runtime profile: $targetProvider"

if ($DryRun) {
    $pyFound = Find-Python312
    Log ("[DRY-RUN] Python candidate: " + ($(if ($pyFound) { $pyFound -join ' ' } else { 'would install Python 3.12.10' })))
    Log "[DRY-RUN] Would create/verify venv at $InstallDir\Deep-Live-Cam\venv"
    Log "[DRY-RUN] Would install Deep-Live-Cam\requirements.txt + backend\requirements.txt with profile '$targetProvider'"
    Log "[DRY-RUN] ffmpeg present: $([bool](Get-Command ffmpeg -ErrorAction SilentlyContinue))"
    if ($InstallOBS) {
        Log "[DRY-RUN] Would check/install OBS Studio (Virtual Camera driver)"
    }
    if (-not $SkipModels) {
        Log "[DRY-RUN] Would download GFPGAN/GPEN/inswapper/buffalo_l models via modules.model_downloader"
    }
    Log "=== Dry-Run Complete ==="
    exit 0
}

# 1. Python 3.12 check / install
$python = Find-Python312
if (-not $python) {
    Log "Python 3.10-3.12 not found, downloading Python 3.12.10..."
    $pyUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
    $pyExe = "$env:TEMP\dlc_python_3_12_10.exe"
    Invoke-WebRequest -Uri $pyUrl -OutFile $pyExe -UseBasicParsing
    Log "Installing Python 3.12.10..."
    $proc = Start-Process -FilePath $pyExe -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0" -Wait -PassThru
    if ($proc.ExitCode -ne 0) {
        throw "Python installer failed with exit code $($proc.ExitCode)"
    }
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    $python = Find-Python312
    if (-not $python) {
        $python = @("python")
    }
}
Log "Using Python: $($python -join ' ')"

# 2. Verify repository structure (bundled in EXE, git fallback only if absent)
$repoDir = Join-Path $InstallDir "Deep-Live-Cam"
if (-not (Test-Path (Join-Path $repoDir "run.py"))) {
    throw "Bundled Deep-Live-Cam source tree not found at $repoDir"
}

# 3. Virtual environment
$venvDir = Join-Path $repoDir "venv"
$pythonVenv = Join-Path $venvDir "Scripts\python.exe"
$pip = Join-Path $venvDir "Scripts\pip.exe"
if (-not (Test-Path $pythonVenv)) {
    Log "Creating virtual environment at $venvDir..."
    $pyCmd = $python[0]
    $pyArgs = if ($python.Count -gt 1) { $python[1..($python.Count - 1)] } else { @() }
    & $pyCmd @pyArgs -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create venv"
    }
}
Log "Upgrading pip..."
& $pythonVenv -m pip install --upgrade pip --quiet

# 4. Install dependencies (filter onnxruntime* to install right GPU backend)
Log "Installing Deep-Live-Cam & Studio backend Python dependencies..."
$tempReq = "$env:TEMP\dlc_filtered_requirements.txt"
Get-Content (Join-Path $repoDir "requirements.txt") |
    Where-Object { $_ -notmatch '^\s*onnxruntime' -and $_.Trim() -ne "" } |
    Set-Content -Path $tempReq -Encoding UTF8

& $pip install -r $tempReq 2>&1 | Tee-Object -FilePath $logFile -Append | Out-Null
Remove-Item $tempReq -ErrorAction SilentlyContinue

$backendReq = Join-Path $InstallDir "backend\requirements.txt"
if (Test-Path $backendReq) {
    & $pip install -r $backendReq 2>&1 | Tee-Object -FilePath $logFile -Append | Out-Null
}

# 5. Install ONNX Runtime matching detected GPU
if ($targetProvider -eq "cuda") {
    Log "Configuring ONNX Runtime CUDA (NVIDIA GPU)..."
    & $pip uninstall onnxruntime onnxruntime-directml -y 2>&1 | Out-Null
    & $pip install onnxruntime-gpu==1.26.0 nvidia-cublas-cu12 nvidia-cudnn-cu12 nvidia-cuda-runtime-cu12 nvidia-cufft-cu12 2>&1 |
        Tee-Object -FilePath $logFile -Append | Out-Null
    $cudaCheck = & $pythonVenv -c "import onnxruntime as ort; print('CUDAExecutionProvider' in ort.get_available_providers())" 2>&1
    if ($cudaCheck -notmatch "True") {
        Log "CUDAExecutionProvider not active on this driver, falling back to DirectML..."
        $targetProvider = "dml"
    }
}

if ($targetProvider -eq "dml") {
    Log "Configuring ONNX Runtime DirectML..."
    & $pip uninstall onnxruntime onnxruntime-gpu -y 2>&1 | Out-Null
    & $pip install onnxruntime-directml 2>&1 | Tee-Object -FilePath $logFile -Append | Out-Null
} elseif ($targetProvider -eq "cpu") {
    Log "Configuring ONNX Runtime CPU..."
    & $pip uninstall onnxruntime-gpu onnxruntime-directml -y 2>&1 | Out-Null
    & $pip install onnxruntime 2>&1 | Tee-Object -FilePath $logFile -Append | Out-Null
}

# 6. Ensure FFmpeg is available
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Log "ffmpeg not found on PATH; attempting installation via winget..."
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget) {
        & winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements --silent 2>&1 |
            Tee-Object -FilePath $logFile -Append | Out-Null
    } else {
        Log "WARNING: winget unavailable; install ffmpeg manually and add it to PATH for video/audio processing."
    }
} else {
    Log "ffmpeg found: $((Get-Command ffmpeg).Source)"
}

# 7. Optional OBS Studio (for Virtual Camera in Discord / Zoom / browser calls)
if ($InstallOBS) {
    $obsCheck = & $pythonVenv -c "import sys; sys.path.insert(0, r'$repoDir'); from modules.runtime_env import check_virtual_camera_available; import json; print(json.dumps(check_virtual_camera_available()))" 2>&1
    if ($obsCheck -notmatch '"driver_available": true') {
        Log "Installing OBS Studio (Virtual Camera driver)..."
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget) {
            & winget install --id OBSProject.OBSStudio -e --accept-package-agreements --accept-source-agreements --silent 2>&1 |
                Tee-Object -FilePath $logFile -Append | Out-Null
        } else {
            Log "WARNING: winget unavailable; install OBS Studio from https://obsproject.com/ for Virtual Camera support."
        }
    } else {
        Log "OBS Virtual Camera already installed."
    }
}

# 8. Download AI models (~1.9 GB) using built-in resumable downloader
if (-not $SkipModels) {
    Log "Downloading/verifying AI models (~1.9 GB) via modules.model_downloader..."
    $pyScript = @"
import sys
sys.path.insert(0, r'$repoDir')
from modules.model_downloader import ensure_model, ensure_insightface_pack
required = [
    'inswapper_128.onnx',
    'inswapper_128_fp16.onnx',
    'gfpgan-1024.onnx',
    'GPEN-BFR-256.onnx',
    'GPEN-BFR-512.onnx',
]
for name in required:
    path = ensure_model(name)
    if not path:
        raise RuntimeError(f'Failed to download required model: {name}')
ensure_insightface_pack('buffalo_l')
print('[SETUP] All AI models verified.')
"@
    $tmpPy = "$env:TEMP\dlc_download_models.py"
    Set-Content -Path $tmpPy -Value $pyScript -Encoding UTF8
    & $pythonVenv $tmpPy 2>&1 | Tee-Object -FilePath $logFile -Append
    $dlExit = $LASTEXITCODE
    Remove-Item $tmpPy -ErrorAction SilentlyContinue
    if ($dlExit -ne 0) {
        throw "Model download failed with exit code $dlExit. Check internet access and re-run setup.ps1."
    }
}

Log "=== Deep-Live-Cam Studio Setup Complete ==="
