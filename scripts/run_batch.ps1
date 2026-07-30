param(
    [Parameter(Mandatory = $true)]
    [string]$BatchId,

    [string]$InputPath,

    [string]$Database = ".\data\fitment.sqlite",

    [switch]$Merge
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $ProjectRoot

$Arguments = @(
    "-m", "fitment.cli", "run-batch",
    "--batch-id", $BatchId,
    "--database", $Database
)

if ($InputPath) {
    $Arguments += @("--input", $InputPath)
}

if ($Merge) {
    $Arguments += "--merge"
}

python @Arguments
exit $LASTEXITCODE
