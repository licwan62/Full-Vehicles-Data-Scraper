param(
    [string]$Database = ".\data\fitment.sqlite",
    [string]$Label = "manual"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $ProjectRoot

python -m fitment.cli backup-db --database $Database --label $Label
exit $LASTEXITCODE
