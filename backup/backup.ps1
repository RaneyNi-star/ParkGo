# -*- coding: utf-8 -*-
<#
.SYNOPSIS
    智慧停车管理系统 · 数据库逻辑备份脚本（mysqldump）

.DESCRIPTION
    使用 mysqldump 对 parking_db 做一致性逻辑备份，导出：
      表结构 + 数据 + 索引/外键 + 视图 + 存储过程/函数 + 触发器 + 事件
    --single-transaction 保证 InnoDB 表在不锁表的情况下得到一致性快照。

    连接参数默认读取项目根目录 config.json 的 admin_mysql 段（root 账号）；
    也可通过参数覆盖，例如私有测试实例：
      .\backup.ps1 -Port 3307 -Password ""

.PARAMETER Tag
    备份文件名后缀标记，例如 -Tag before_demo -> parking_db_20261225_101500_before_demo.sql

.EXAMPLE
    cd backup
    .\backup.ps1
    .\backup.ps1 -Port 3307 -Password "" -Tag test
#>
param(
    [string]$DbHost = "",
    [int]$Port = 0,
    [string]$User = "",
    [string]$Password = "",
    [string]$Database = "",
    [string]$Tag = "",
    [string]$Mysqldump = ""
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
if (-not $Database) { $Database = if ($cfg -and $cfg.app_mysql.database) { [string]$cfg.app_mysql.database } else { "parking_db" } }

# ---------- 2. 定位 mysqldump ----------
if (-not $Mysqldump) {
    if ($cfg -and $cfg.backup -and $cfg.backup.mysqldump -and (Test-Path -LiteralPath $cfg.backup.mysqldump)) {
        $Mysqldump = $cfg.backup.mysqldump
    } else {
        $cmd = Get-Command mysqldump -ErrorAction SilentlyContinue
        if ($cmd) { $Mysqldump = $cmd.Source }
    }
    if (-not $Mysqldump) {
        # 优先使用与服务器版本匹配的 MySQL Server 自带的 mysqldump（多版本时取最新）
        foreach ($pat in @(
            "C:\Program Files\MySQL\MySQL Server *\bin\mysqldump.exe",
            "C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysqldump.exe",
            "C:\Program Files\MySQL\MySQL Workbench *\mysqldump.exe"
        )) {
            $cand = Get-ChildItem -Path $pat -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
            if ($cand) { $Mysqldump = $cand.FullName; break }
        }
    }
}
if (-not $Mysqldump -or -not (Test-Path -LiteralPath $Mysqldump)) {
    Write-Host "[错误] 未找到 mysqldump.exe，请安装 MySQL 并把 bin 目录加入 PATH，或用 -Mysqldump 指定完整路径。" -ForegroundColor Red
    exit 1
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$name = if ($Tag) { "parking_db_${stamp}_${Tag}.sql" } else { "parking_db_${stamp}.sql" }
$outFile = Join-Path $OutDir $name

Write-Host "mysqldump : $Mysqldump"
Write-Host "连接目标  : $User@${DbHost}:$Port / $Database"
Write-Host "输出文件  : $outFile"

# ---------- 3. 执行备份 ----------
# 用 ProcessStartInfo 把 stdout 字节流直接写入文件（避免 PowerShell 管道按文本解码破坏 UTF-8），
# 密码通过子进程环境变量 MYSQL_PWD 传递，不出现在命令行。
$dumpArgs = @(
    "--host=$DbHost", "--port=$Port", "--user=$User",
    "--default-character-set=utf8mb4",
    "--single-transaction", "--routines", "--triggers", "--events",
    "--hex-blob", "--add-drop-table", "--databases", $Database
)

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $Mysqldump
$psi.Arguments = ($dumpArgs | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' '
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.CreateNoWindow = $true
if ($Password) { $psi.EnvironmentVariables["MYSQL_PWD"] = $Password } else { [void]$psi.EnvironmentVariables.Remove("MYSQL_PWD") }

$startInfo = [System.Diagnostics.ProcessStartInfo]$psi
$proc = [System.Diagnostics.Process]::Start($startInfo)
$errTask = $proc.StandardError.ReadToEndAsync()
$outStream = [System.IO.File]::Create($outFile)
try {
    $proc.StandardOutput.BaseStream.CopyTo($outStream)
}
finally {
    $outStream.Close()
}
$proc.WaitForExit()
$err = $errTask.GetAwaiter().GetResult()
if ($proc.ExitCode -ne 0) {
    Remove-Item -LiteralPath $outFile -ErrorAction SilentlyContinue
    Write-Host "[失败] mysqldump 返回码 $($proc.ExitCode)`n$err" -ForegroundColor Red
    if ($err -match "Access denied") { Write-Host "提示：请检查 -User / -Password 是否正确（或修改 config.json 的 admin_mysql）。" }
    exit 1
}

# ---------- 4. 校验产物 ----------
$len = (Get-Item -LiteralPath $outFile).Length
$text = [System.IO.File]::ReadAllText($outFile, [System.Text.Encoding]::UTF8)
$tables = ([regex]::Matches($text, '(?m)^CREATE TABLE ')).Count
$procs  = ([regex]::Matches($text, 'PROCEDURE `')).Count
$trigs  = ([regex]::Matches($text, 'TRIGGER `')).Count
$events = ([regex]::Matches($text, 'EVENT `')).Count
$hash = (Get-FileHash -LiteralPath $outFile -Algorithm SHA256).Hash

if ($len -lt 2048 -or $text -notmatch "MySQL dump") {
    Write-Host "[警告] 备份文件内容异常（大小 $len 字节），请检查。" -ForegroundColor Yellow
    exit 2
}

Write-Host ""
Write-Host "[成功] 备份完成" -ForegroundColor Green
Write-Host ("  文件大小 : {0:N0} 字节" -f $len)
Write-Host "  包含对象 : 表 $tables 张 / 存储过程 $procs 个 / 触发器 $trigs 个 / 事件 $events 个"
Write-Host "  SHA256   : $hash"
Write-Host "  恢复命令 : .\restore.ps1 -File `"$outFile`""
exit 0