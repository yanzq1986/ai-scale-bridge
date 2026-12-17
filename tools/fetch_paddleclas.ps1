# 自动扫描 PaddleClas 推理脚本里的 paddleclas.deploy.* 引用，
# 把本地缺失的文件从 Gitee 补齐，循环直到没有新增。
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root    = Split-Path -Parent $PSScriptRoot
$depRoot = Join-Path $Root 'PaddleClas\paddleclas\deploy'
$base    = 'https://gitee.com/paddlepaddle/PaddleClas/raw/release/2.5/deploy'

for ($round = 1; $round -le 4; $round++) {
    $mods = @{}
    Get-ChildItem (Join-Path $Root 'PaddleClas') -Recurse -Filter *.py | ForEach-Object {
        $txt = Get-Content $_.FullName -Raw
        [regex]::Matches($txt, 'paddleclas\.deploy\.([A-Za-z0-9_\.]+)') | ForEach-Object {
            $mods[$_.Groups[1].Value] = $true
        }
    }

    $fetched = 0
    foreach ($m in $mods.Keys) {
        $rel    = ($m -replace '\.', '/')
        $target = Join-Path $depRoot (($rel -replace '/', '\') + '.py')
        if (Test-Path $target) { continue }
        try {
            New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
            Invoke-WebRequest -Uri "$base/$rel.py" -OutFile $target -UseBasicParsing -TimeoutSec 90
            Write-Host "round $round fetched $m"
            $fetched++
        } catch {
            # 包名（如 utils、python）没有对应 .py，404 属正常
        }
    }

    if ($fetched -eq 0) {
        Write-Host 'no more missing files'
        break
    }
}

Get-ChildItem $depRoot -Recurse -Filter *.py | ForEach-Object {
    $_.FullName.Replace($depRoot, '')
}
