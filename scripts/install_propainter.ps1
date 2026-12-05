# Cai ProPainter vao thu muc + venv RIENG (khong dung vao venv cua app).
# Chay tu thu muc goc du an:   powershell -ExecutionPolicy Bypass -File scripts\install_propainter.ps1
# Tham so: -Dir (mac dinh tools\ProPainter), -Python (python dung de tao venv),
#          -TorchIndex (mac dinh CUDA 12.8; RTX 50xx nhu 5060 can ban CUDA 12.8 tro len)
# Luu y: ProPainter dung giay phep NTU S-Lab 1.0 - chi phi thuong mai.
param(
    [string]$Dir = "tools\ProPainter",
    [string]$Python = "python",
    [string]$TorchIndex = "https://download.pytorch.org/whl/cu128"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
if (-not [System.IO.Path]::IsPathRooted($Dir)) { $Dir = Join-Path $Root $Dir }

function Run([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Lenh loi (ma $LASTEXITCODE): $Exe $($Arguments -join ' ')" }
}

Write-Host "== Cai ProPainter vao: $Dir"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "Chua cai git." }

if (-not (Test-Path (Join-Path $Dir "inference_propainter.py"))) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Dir) | Out-Null
    Run "git" @("clone", "--depth", "1", "https://github.com/sczhou/ProPainter.git", $Dir)
} else {
    Write-Host "   Da co ma nguon ProPainter, bo qua buoc clone."
}

$VenvPy = Join-Path $Dir "venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "== Tao venv rieng"
    Run $Python @("-m", "venv", (Join-Path $Dir "venv"))
}

Write-Host "== Cai PyTorch (CUDA) tu $TorchIndex"
Run $VenvPy @("-m", "pip", "install", "--upgrade", "pip")
Run $VenvPy @("-m", "pip", "install", "torch", "torchvision", "--index-url", $TorchIndex)

Write-Host "== Cai cac thu vien con lai cua ProPainter"
$ReqIn = Join-Path $Dir "requirements.txt"
$ReqOut = Join-Path $Dir "requirements_no_torch.txt"
# torch/torchvision da cai o tren (ban CUDA); tqdm duoc utils/download_util.py import nhung requirements.txt khong ghi.
$lines = Get-Content $ReqIn | Where-Object { $_ -and ($_ -notmatch '^\s*(torch|torchvision)\b') }
$lines + "tqdm" | Set-Content -Encoding ASCII $ReqOut
Run $VenvPy @("-m", "pip", "install", "-r", $ReqOut)

Write-Host "== Tai trong so mo hinh (neu chua co)"
$WeightsDir = Join-Path $Dir "weights"
New-Item -ItemType Directory -Force -Path $WeightsDir | Out-Null
$Base = "https://github.com/sczhou/ProPainter/releases/download/v0.1.0"
foreach ($name in @("raft-things.pth", "recurrent_flow_completion.pth", "ProPainter.pth")) {
    $target = Join-Path $WeightsDir $name
    if ((Test-Path $target) -and ((Get-Item $target).Length -gt 0)) {
        Write-Host "   Da co $name"
    } else {
        Write-Host "   Dang tai $name ..."
        Invoke-WebRequest -UseBasicParsing -Uri "$Base/$name" -OutFile $target
    }
}

Write-Host "== Kiem tra GPU trong venv ProPainter"
# Ghi ra file .py roi chay file: PowerShell 5.1 lam mat dau " khi truyen doan Python qua `python -c`.
$CheckFile = Join-Path $Dir "check_gpu.py"
@'
import torch
print("torch", torch.__version__, "| cuda", torch.version.cuda, "| dung duoc GPU:", torch.cuda.is_available())
if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(0), "| arch:", " ".join(torch.cuda.get_arch_list()))
'@ | Set-Content -Encoding ASCII $CheckFile
Run $VenvPy @($CheckFile)

Write-Host ""
Write-Host "Xong. Trong app: bat 'Xoa logo bang ProPainter' (hoac che do 'Xoa sub goc bang ProPainter')."
Write-Host "Neu in 'dung duoc GPU: False' thi ProPainter se rat cham/loi - kiem tra driver NVIDIA va ban torch cu128."
