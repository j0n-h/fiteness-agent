# 啟動 Fitness AI。有 NVIDIA 顯示卡時改用 GPU 版，失敗則退回 CPU 版。
# 選擇會記在 .env，之後的 docker compose 指令也會沿用。start.cmd cpu 可改回 CPU 版。
param([string]$Mode = "auto")
Set-Location $PSScriptRoot

function Start-Fitness([string[]]$Files) {
    $arguments = @($Files | ForEach-Object { "-f"; $_ }) + @("up", "-d", "--build", "--wait")
    & docker compose @arguments | Out-Host
    return $LASTEXITCODE -eq 0
}

function Save-Choice([string[]]$Files) {
    # 只更新 COMPOSE_ 開頭的兩行，保留 .env 的其他設定
    $kept = @()
    if (Test-Path .env) {
        $kept = @([IO.File]::ReadAllLines("$PSScriptRoot\.env") | Where-Object { $_ -notmatch "^COMPOSE_(FILE|PATH_SEPARATOR)=" })
    }
    $lines = $kept + "COMPOSE_PATH_SEPARATOR=," + ("COMPOSE_FILE=" + ($Files -join ","))
    [IO.File]::WriteAllLines("$PSScriptRoot\.env", [string[]]$lines)  # UTF-8，不含 BOM
}

$cpu = @("compose.yaml")
$gpu = @("compose.yaml", "compose.gpu.yaml")
$cards = @()
if ($Mode -ne "cpu" -and (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    $cards = @(& nvidia-smi -L | Where-Object { $_ -match "^GPU" })
}

if ($cards.Count -gt 0) {
    $name = ($cards[0] -split "UUID")[0].TrimEnd(" (")
    Write-Host "找到 $name，使用 GPU 版。第一次需要下載較大的套件，請稍候。"
    if (Start-Fitness $gpu) {
        Save-Choice $gpu
        Write-Host "完成，請開啟 http://localhost:3300"
        exit 0
    }
    Write-Host "GPU 版啟動失敗，改用 CPU 版。"
}
Write-Host "使用 CPU 版。"
if (-not (Start-Fitness $cpu)) {
    Write-Host "啟動失敗。請確認 Docker Desktop 已開啟，並查看上方訊息。"
    exit 1
}
Save-Choice $cpu
Write-Host "完成，請開啟 http://localhost:3300"
