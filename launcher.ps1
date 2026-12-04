param(
    [ValidateSet("studio", "desktop", "web")]
    [string]$Mode = "studio",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

Add-Type -AssemblyName System.Windows.Forms

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir = $scriptDir
if (-not (Test-Path (Join-Path $rootDir "Deep-Live-Cam\run.py")) -and (Test-Path (Join-Path $scriptDir "..\Deep-Live-Cam\run.py"))) {
    $rootDir = (Resolve-Path (Join-Path $scriptDir "..")).Path
}

$repoDir = Join-Path $rootDir "Deep-Live-Cam"
$python = Join-Path $repoDir "venv\Scripts\python.exe"
$pythonw = Join-Path $repoDir "venv\Scripts\pythonw.exe"
$appLauncher = Join-Path $rootDir "app_launcher.py"
$runPy = Join-Path $repoDir "run.py"

if (-not (Test-Path $python)) {
    [System.Windows.Forms.MessageBox]::Show(
        "Окружение Python не найдено. Запустите setup.ps1 или переустановите Deep-Live-Cam Studio.",
        "Deep-Live-Cam Studio",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error
    )
    exit 1
}

if ($Mode -eq "studio" -and (Test-Path $appLauncher)) {
    Set-Location $rootDir
    $runner = if (Test-Path $pythonw) { $pythonw } else { $python }
    & $runner $appLauncher @ExtraArgs
    exit $LASTEXITCODE
}

if ($Mode -eq "web") {
    Set-Location $rootDir
    Start-Process "http://127.0.0.1:8000"
    & $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
    exit $LASTEXITCODE
}

Set-Location $repoDir
& $python $runPy @ExtraArgs
if ($LASTEXITCODE -ne 0) {
    [System.Windows.Forms.MessageBox]::Show(
        "Deep-Live-Cam завершился с кодом $LASTEXITCODE. Запустите run.bat для просмотра журнала.",
        "Deep-Live-Cam",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Warning
    )
}
exit $LASTEXITCODE
