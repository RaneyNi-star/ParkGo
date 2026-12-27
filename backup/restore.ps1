# -*- coding: utf-8 -*-
<#
.SYNOPSIS
    智慧停车管理系统 · 数据库恢复脚本（mysql 客户端重放备份文件）

.DESCRIPTION
    把 backup.ps1（或网页端“立即备份”）生成的 .sql 备份文件通过 mysql 客户端重放：
      * 备份文件内含 DROP TABLE IF EXISTS / CREATE TABLE / 视图 / 存储过程 / 触发器 / 事件 / 数据，
        因此恢复会覆盖同名库中的原有对象；
      * 使用字节流写入 mysql 标准输入，保证中文与 UTF-8 字符不被 PowerShell 管道破坏。

    连接参数默认读取项目根目录 config.json 的 admin_mysql 段；
    私有测试实例示例：.\restore.ps1 -File .\backups\parking_db_xxx.sql -Port 3307 -Password ""

.EXAMPLE
    cd backup
    .\restore.ps1                          # 自动选择 backups 目录下最新的一个备份文件
    .\restore.ps1 -File .\backups\parking_db_20261225_101643.sql
#>
param(
    [string]$File = "",
    [string]$DbHost = "",
    [int]$Port = 0,
    [string]$User = "",
    [string]$Password = "",
    [string]$Database = "parking_db",
    [string]$Mysql = ""
)

$ErrorActionPreference = "Stop"
$BackupDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $BackupDir
$OutDir = Join-Path $BackupDir "backups"
$ConfigPath = Join-Path $RootDir "config.json"

# ---------- 1. 读取 config.json 默认值 ----------
$cfg = $null
if (Test-Path -LiteralPath $ConfigPath) {
    $cfg = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
}
if (-not $DbHost) { $DbHost = if ($cfg) { [string]$cfg.admin_mysql.host } else { "127.0.0.1" } }
if ($Port -le 0) { $Port = if ($cfg) { [int]$cfg.admin_mysql.port } else { 3306 } }
if (-not $User) { $User = if ($cfg) { [string]$cfg.admin_mysql.user } else { "root" } }
if (-not $PSBoundParameters.ContainsKey("Password")) {
    $Password = if ($cfg) { [string]$cfg.admin_mysql.password } else { "" }
}

# ---------- 2. 选择备份文件 ----------
if (-not $File) {
    $latest = Get-ChildItem -LiteralPath $OutDir -Filter "parking_db_*.sql" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $latest) {
        Write-Host "[错误] $OutDir 下没有找到备份文件，请先运行 backup.ps1。" -ForegroundColor Red
        exit 1
    }
    $File = $latest.FullName
} elseif (-not [System.IO.Path]::IsPathRooted($File)) {
    $candidates = @((Join-Path (Get-Location) $File), (Join-Path $BackupDir $File), (Join-Path $OutDir $File))
    $hit = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if ($hit) { $File = (Resolve-Path -LiteralPath $hit).Path }
}
if (-not (Test-Path -LiteralPath $File)) {
    Write-Host "[错误] 备份文件不存在：$File" -ForegroundColor Red
    exit 1
}
$File = (Resolve-Path -LiteralPath $File).Path
$fileSize = (Get-Item -LiteralPath $File).Length

# ---------- 3. 定位 mysql 客户端 ----------
if (-not $Mysql) {
    $cmd = Get-Command mysql -ErrorAction SilentlyContinue
    if ($cmd) { $Mysql = $cmd.Source }
    if (-not $Mysql) {
        foreach ($pat in @(
            "C:\Program Files\MySQL\MySQL Server *\bin\mysql.exe",
            "C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysql.exe",
            "C:\Program Files\MySQL\MySQL Workbench *\mysql.exe"
        )) {
            $cand = Get-ChildItem -Path $pat -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
            if ($cand) { $Mysql = $cand.FullName; break }
        }
    }
}
if (-not $Mysql -or -not (Test-Path -LiteralPath $Mysql)) {
    Write-Host "[错误] 未找到 mysql.exe，请安装 MySQL 并把 bin 目录加入 PATH，或用 -Mysql 指定完整路径。" -ForegroundColor Red
    exit 1
}

Write-Host "mysql     : $Mysql"
Write-Host "连接目标  : $User@${DbHost}:$Port"
Write-Host ("备份文件  : {0}（{1:N0} 字节）" -f $File, $fileSize)
Write-Host "[提示] 恢复将覆盖 $Database 库中的同名表/视图/存储过程/触发器/事件，请确认已做好当前数据备份。" -ForegroundColor Yellow

# ---------- 4. 字节流方式把备份文件喂给 mysql 客户端 ----------
$restoreArgs = @("--host=$DbHost", "--port=$Port", "--user=$User", "--default-character-set=utf8mb4")

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $Mysql
$psi.Arguments = ($restoreArgs | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' '
$psi.UseShellExecute = $false
$psi.RedirectStandardInput = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.CreateNoWindow = $true
if ($Password) { $psi.EnvironmentVariables["MYSQL_PWD"] = $Password } else { [void]$psi.EnvironmentVariables.Remove("MYSQL_PWD") }

$proc = [System.Diagnostics.Process]::Start($psi)
$errTask = $proc.StandardError.ReadToEndAsync()
$outTask = $proc.StandardOutput.ReadToEndAsync()
$inStream = [System.IO.File]::OpenRead($File)
try {
    $inStream.CopyTo($proc.StandardInput.BaseStream)
}
finally {
    $inStream.Close()
    $proc.StandardInput.Close()
}
if (-not $proc.WaitForExit(180000)) {
    try { $proc.Kill() } catch {}
    Write-Host "[失败] 恢复超时（180 秒）。" -ForegroundColor Red
    exit 1
}
$err = $errTask.GetAwaiter().GetResult()
if ($proc.ExitCode -ne 0) {
    Write-Host "[失败] mysql 返回码 $($proc.ExitCode)`n$err" -ForegroundColor Red
    if ($err -match "Access denied") { Write-Host "提示：请检查 -User / -Password 是否正确（或修改 config.json 的 admin_mysql）。" }
    exit 1
}

# ---------- 5. 恢复后自检 ----------
$checkSql = "SELECT (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$Database' AND table_type='BASE TABLE'), " +
            "(SELECT COUNT(*) FROM information_schema.routines WHERE routine_schema='$Database' AND routine_type='PROCEDURE'), " +
            "(SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema='$Database'), " +
            "(SELECT COUNT(*) FROM information_schema.events WHERE event_schema='$Database');"
$psi2 = New-Object System.Diagnostics.ProcessStartInfo
$psi2.FileName = $Mysql
$psi2.Arguments = (($restoreArgs + @("-N", "-B", "-e", "`"$checkSql`"")) -join ' ')
$psi2.UseShellExecute = $false
$psi2.RedirectStandardOutput = $true
$psi2.RedirectStandardError = $true
$psi2.CreateNoWindow = $true
if ($Password) { $psi2.EnvironmentVariables["MYSQL_PWD"] = $Password } else { [void]$psi2.EnvironmentVariables.Remove("MYSQL_PWD") }
$p2 = [System.Diagnostics.Process]::Start($psi2)
$checkOut = $p2.StandardOutput.ReadToEnd()
$p2.WaitForExit()

Write-Host ""
Write-Host "[成功] 恢复完成" -ForegroundColor Green
if ($p2.ExitCode -eq 0 -and $checkOut) {
    $cols = ($checkOut.Trim() -split "\s+")
    if ($cols.Count -ge 4) {
        Write-Host "  自检结果 : 表 $($cols[0]) 张 / 存储过程 $($cols[1]) 个 / 触发器 $($cols[2]) 个 / 事件 $($cols[3]) 个"
    }
}
Write-Host "  后续步骤 : 登录 MySQL 执行 SHOW TABLES; 检查数据；必要时重启后端 python server/app.py"
exit 0