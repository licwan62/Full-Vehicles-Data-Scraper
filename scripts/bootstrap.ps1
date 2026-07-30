$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $ProjectRoot
python -m pip install -e ".[dev]"
python -m fitment.cli init-project
python -m fitment.cli init-db
python -m fitment.cli lint
python -m fitment.cli test
