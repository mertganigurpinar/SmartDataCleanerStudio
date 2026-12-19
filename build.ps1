param(
    [string]$Python = "python",
    [string]$OutputDirectory = "dist\release",
    [string]$WorkDirectory = "build",
    [switch]$Portable,
    [switch]$Both,
    [switch]$UseCurrentEnvironment
)

$ErrorActionPreference = "Stop"
if ($Portable -and $Both) { throw "Portable ve Both seçeneklerinden yalnızca birini seçin." }
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not $UseCurrentEnvironment) {
        if (-not (Test-Path -LiteralPath ".venv-build\Scripts\python.exe")) {
            & $Python -m venv ".venv-build"
            if ($LASTEXITCODE -ne 0) { throw "Derleme ortamı oluşturulamadı." }
        }
        $Python = Join-Path $PSScriptRoot ".venv-build\Scripts\python.exe"
        & $Python -m pip install -r requirements-build.txt
        if ($LASTEXITCODE -ne 0) { throw "Derleme bağımlılıkları kurulamadı." }
        & $Python -m pip check
        if ($LASTEXITCODE -ne 0) { throw "Derleme bağımlılıkları uyumlu değil." }
    }

    & $Python -B -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw "Test başarısız olduğu için paket oluşturulmadı." }

    $specOptions = if ($Both) { @("--", "--both") } elseif ($Portable) { @("--", "--portable") } else { @() }
    & $Python -B -m PyInstaller --noconfirm --clean --distpath $OutputDirectory --workpath $WorkDirectory SmartDataCleanerStudio.spec @specOptions
    if ($LASTEXITCODE -ne 0) { throw "Windows paketi oluşturulamadı." }
} finally {
    Pop-Location
}
