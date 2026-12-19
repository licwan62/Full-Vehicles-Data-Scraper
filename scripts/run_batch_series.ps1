param(
    [Parameter(Mandatory = $true)]
    [string]$InputPath,

    [ValidateRange(1, 10000)]
    [int]$BatchSize = 100,

    [ValidateRange(1, 2147483647)]
    [int]$StartRow = 1,

    [ValidateRange(0, 2147483647)]
    [int]$EndRow = 0,

    [ValidateRange(0, 1000000)]
    [int]$MaxBatches = 1,

    [ValidatePattern("^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")]
    [string]$BatchPrefix = "ktype_after10000",

    [ValidateRange(0, 1000000)]
    [int]$MaxCodexRunsPerBatch = 3,

    [string]$Database = ".\data\fitment.sqlite",

    [string]$PromptTemplate = ".\prompts\research_batch.md",

    [string]$CodexModel = "",

    [switch]$ShowCodexOutput,

    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = $Utf8NoBom
$env:PYTHONUTF8 = "1"
try {
    [Console]::InputEncoding = $Utf8NoBom
    [Console]::OutputEncoding = $Utf8NoBom
} catch {
    # Redirected or non-interactive hosts may not expose a mutable console.
}
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ResolvedInput = (Resolve-Path -LiteralPath $InputPath).Path
Set-Location -LiteralPath $ProjectRoot

function Resolve-ProjectPath {
    param([Parameter(Mandatory = $true)][string]$Path)

    if ([IO.Path]::IsPathRooted($Path)) {
        return [IO.Path]::GetFullPath($Path)
    }
    return [IO.Path]::GetFullPath((Join-Path $ProjectRoot $Path))
}

function Read-BatchStatus {
    param([Parameter(Mandatory = $true)][string]$BatchId)

    $StatusPath = Join-Path $ProjectRoot "batches\$BatchId\status.json"
    if (-not (Test-Path -LiteralPath $StatusPath -PathType Leaf)) {
        throw "Batch $BatchId did not write status.json."
    }
    return Get-Content -LiteralPath $StatusPath -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Invoke-LocalBatch {
    param(
        [Parameter(Mandatory = $true)][string]$BatchId,
        [Parameter(Mandatory = $true)][int]$RangeStart,
        [Parameter(Mandatory = $true)][int]$RangeEnd,
        [Parameter(Mandatory = $true)][string]$DatabasePath
    )

    $Arguments = @(
        "-m", "fitment.cli", "run-batch",
        "--input", $ResolvedInput,
        "--start-row", [string]$RangeStart,
        "--end-row", [string]$RangeEnd,
        "--batch-id", $BatchId,
        "--database", $DatabasePath,
        "--merge"
    )
    $LocalOutput = & python @Arguments 2>&1
    $LocalExitCode = $LASTEXITCODE
    if ($LocalExitCode -ne 0) {
        $Details = ($LocalOutput | Out-String).Trim()
        throw (
            "Local run-batch failed for $BatchId with exit code $LocalExitCode." +
            [Environment]::NewLine + $Details
        )
    }
}

function Invoke-CodexResearch {
    param(
        [Parameter(Mandatory = $true)][string]$BatchId,
        [Parameter(Mandatory = $true)][int]$RunNumber,
        [Parameter(Mandatory = $true)][string]$TemplateText
    )

    $Prompt = $TemplateText.Replace("{{BATCH_ID}}", $BatchId)
    $LastMessagePath = Join-Path $ProjectRoot (
        "batches\$BatchId\codex-last-message-{0:D2}.txt" -f $RunNumber
    )
    $CodexLogPath = Join-Path $ProjectRoot (
        "batches\$BatchId\codex-run-{0:D2}.log" -f $RunNumber
    )
    $Arguments = @("--search")
    if ($CodexModel) {
        $Arguments += @("--model", $CodexModel)
    }
    $Arguments += @(
        "exec",
        "--skip-git-repo-check",
        "--sandbox", "workspace-write",
        "-C", $ProjectRoot,
        "--output-last-message", $LastMessagePath,
        "-"
    )

    Write-Host (
        "Batch ${BatchId}: Codex iteration $RunNumber " +
        "(pending=$($script:Status.pending_clusters))..."
    )
    if ($ShowCodexOutput) {
        $Prompt | & codex @Arguments
    } else {
        $Prompt | & codex @Arguments *> $CodexLogPath
    }
    $CodexExitCode = $LASTEXITCODE
    if ($CodexExitCode -ne 0) {
        throw (
            "Codex research failed for $BatchId with exit code $CodexExitCode. " +
            "See $CodexLogPath"
        )
    }
}

$ResolvedDatabase = Resolve-ProjectPath -Path $Database
$ResolvedPromptTemplate = Resolve-ProjectPath -Path $PromptTemplate
if (-not (Test-Path -LiteralPath $ResolvedPromptTemplate -PathType Leaf)) {
    throw "Prompt template not found: $ResolvedPromptTemplate"
}
$TemplateText = Get-Content -LiteralPath $ResolvedPromptTemplate -Raw -Encoding UTF8
if (-not $TemplateText.Contains("{{BATCH_ID}}")) {
    throw "Prompt template must contain the {{BATCH_ID}} placeholder."
}

$LineCount = (Get-Content -LiteralPath $ResolvedInput | Measure-Object -Line).Lines
$DataRowCount = $LineCount - 1
if ($DataRowCount -lt 1) {
    throw "Input TSV contains no data rows."
}
$EffectiveEnd = if ($EndRow -eq 0) {
    $DataRowCount
} else {
    [Math]::Min($EndRow, $DataRowCount)
}
if ($StartRow -gt $EffectiveEnd) {
    throw "StartRow $StartRow is beyond the selected end row $EffectiveEnd."
}

if (-not $DryRun) {
    if (-not (Get-Command codex -ErrorAction SilentlyContinue)) {
        throw "codex was not found on PATH. Install @openai/codex first."
    }
    $LoginOutput = & codex login status 2>&1
    $LoginExitCode = $LASTEXITCODE
    if ($LoginExitCode -ne 0) {
        $LoginDetails = ($LoginOutput | Out-String).Trim()
        throw (
            "Codex is not logged in. Run codex login --with-api-key first." +
            [Environment]::NewLine + $LoginDetails
        )
    }
}

$CurrentStart = $StartRow
$ProcessedBatches = 0
$SeriesHalted = $false
$HaltReason = ""
while ($CurrentStart -le $EffectiveEnd) {
    if ($MaxBatches -gt 0 -and $ProcessedBatches -ge $MaxBatches) {
        break
    }
    $CurrentEnd = [Math]::Min($CurrentStart + $BatchSize - 1, $EffectiveEnd)
    $BatchId = "{0}_{1:D5}_{2:D5}" -f $BatchPrefix, $CurrentStart, $CurrentEnd

    if ($DryRun) {
        Write-Output (
            "DRY-RUN batch_id={0} start_row={1} end_row={2}" -f
            $BatchId, $CurrentStart, $CurrentEnd
        )
        $ProcessedBatches += 1
        $CurrentStart = $CurrentEnd + 1
        continue
    }

    Write-Host "Starting batch $BatchId (rows $CurrentStart-$CurrentEnd)..."
    $CodexRuns = 0
    while ($true) {
        Invoke-LocalBatch `
            -BatchId $BatchId `
            -RangeStart $CurrentStart `
            -RangeEnd $CurrentEnd `
            -DatabasePath $ResolvedDatabase
        $Status = Read-BatchStatus -BatchId $BatchId

        if ($Status.phase -eq "COMPLETE" -and [bool]$Status.merged) {
            Write-Host "Batch $BatchId completed and merged."
            break
        }
        if (
            $Status.phase -ne "WAITING_RESEARCH" -and
            $Status.phase -ne "PENDING_REVIEW"
        ) {
            throw "Batch $BatchId stopped at unexpected phase '$($Status.phase)'."
        }
        if (
            $MaxCodexRunsPerBatch -gt 0 -and
            $CodexRuns -ge $MaxCodexRunsPerBatch
        ) {
            $SeriesHalted = $true
            $HaltReason = (
                "Batch $BatchId remains at $($Status.phase) after " +
                "$MaxCodexRunsPerBatch Codex runs; pending_clusters=" +
                "$($Status.pending_clusters)."
            )
            Write-Warning $HaltReason
            break
        }

        $CodexRuns += 1
        Invoke-CodexResearch `
            -BatchId $BatchId `
            -RunNumber $CodexRuns `
            -TemplateText $TemplateText
    }

    if ($SeriesHalted) {
        break
    }

    $ProcessedBatches += 1
    $CurrentStart = $CurrentEnd + 1
}

if ($SeriesHalted) {
    Write-Output (
        (
            "Series paused: processed_batches={0}, current_batch={1}, " +
            "next_start_row={2}, selected_end_row={3}, reason={4}"
        ) -f
        $ProcessedBatches, $BatchId, $CurrentStart, $EffectiveEnd, $HaltReason
    )
} else {
    Write-Output (
        "Series finished: processed_batches={0}, next_start_row={1}, selected_end_row={2}" -f
        $ProcessedBatches, $CurrentStart, $EffectiveEnd
    )
}
