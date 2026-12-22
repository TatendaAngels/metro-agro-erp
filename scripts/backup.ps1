# Metro Agro Hardware — Backup script (SQLite dev + media + .env)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackupDir = Join-Path $ProjectRoot "backups"
$DateStamp = Get-Date -Format "yyyyMMdd-HHmmss"
$BackupFile = Join-Path $BackupDir "metro-agro-erp-$DateStamp.zip"

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$TempDir = Join-Path $env:TEMP "metro-agro-backup-$DateStamp"
New-Item -ItemType Directory -Force -Path $TempDir | Out-Null

Copy-Item (Join-Path $ProjectRoot "db.sqlite3") (Join-Path $TempDir "db.sqlite3") -ErrorAction SilentlyContinue
Copy-Item (Join-Path $ProjectRoot ".env") (Join-Path $TempDir ".env") -ErrorAction SilentlyContinue
Copy-Item (Join-Path $ProjectRoot "media") (Join-Path $TempDir "media") -Recurse -ErrorAction SilentlyContinue

Compress-Archive -Path (Join-Path $TempDir "*") -DestinationPath $BackupFile -Force
Remove-Item $TempDir -Recurse -Force

Write-Host "Backup created: $BackupFile" -ForegroundColor Green
