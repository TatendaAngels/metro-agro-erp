# Restore a Metro Agro Hardware backup zip
param(
    [Parameter(Mandatory=$true)]
    [string]$BackupFile
)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path $BackupFile)) { throw "Backup file not found: $BackupFile" }

Expand-Archive -Path $BackupFile -DestinationPath $ProjectRoot -Force
Write-Host "Restored $BackupFile to $ProjectRoot" -ForegroundColor Green
