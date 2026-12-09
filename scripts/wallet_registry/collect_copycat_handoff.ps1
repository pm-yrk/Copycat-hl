$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$work = Join-Path $env:TEMP "Copycat-Audit-$stamp"
$payload = Join-Path $work 'handoff'
$backupDir = Join-Path $payload 'index_backup'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$tasks = @()

$taskRows = @()
try {
    $tasks = Get-ScheduledTask -ErrorAction Stop | Where-Object { $_.TaskName -match 'Copycat' -or $_.TaskPath -match 'Copycat' }
    foreach ($task in $tasks) {
        $info = $null
        try { $info = Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath $task.TaskPath -ErrorAction Stop } catch {}
        $actions = @()
        foreach ($action in $task.Actions) {
            $actions += [ordered]@{
                execute = [string]$action.Execute
                working_directory = [string]$action.WorkingDirectory
                # Do not export arbitrary task arguments; they can contain credentials.
                arguments = '<omitted for privacy>'
                referenced_script_paths = @([regex]::Matches(([string]$action.Arguments), '(?i)[A-Z]:\\[^"\r\n]*?\.(?:cmd|bat|py)') | ForEach-Object { $_.Value.Trim('"') })
            }
        }
        $taskRows += [ordered]@{
            task_name = $task.TaskName
            task_path = $task.TaskPath
            state = [string]$task.State
            last_run_time = if ($info) { [string]$info.LastRunTime } else { $null }
            last_task_result = if ($info) { [string]$info.LastTaskResult } else { $null }
            next_run_time = if ($info) { [string]$info.NextRunTime } else { $null }
            actions = $actions
        }
    }
} catch {
    $taskRows = @([ordered]@{ error = 'Could not query scheduled tasks'; detail = $_.Exception.Message })
}

$knownPublisherRoots = @(
    'C:\CopycatSnapshotPublisher\local_snapshot_publisher',
    'C:\CopycatSnapshotPublisher\local\_snapshot\_publisher',
    (Join-Path $env:USERPROFILE 'OneDrive\Desktop\hyper_wallet_tracker_saas_v1\scripts\local_snapshot_publisher'),
    'C:\dev\hyper_wallet_tracker_saas_v1\scripts\local_snapshot_publisher'
) | Select-Object -Unique
$publisherRoots = @($knownPublisherRoots | Where-Object { Test-Path (Join-Path $_ 'publish_snapshots.py') })

# Add roots discovered from scheduled task arguments, walking upward from referenced .cmd/.py files.
foreach ($task in $tasks) {
    foreach ($action in $task.Actions) {
        $text = ([string]$action.Arguments) + ' ' + ([string]$action.WorkingDirectory)
        $refs = [regex]::Matches($text, '(?i)[A-Z]:\\[^"\r\n]*?\.(?:cmd|bat|py)')
        foreach ($ref in $refs) {
            $candidate = $ref.Value.Trim('"')
            if (Test-Path -LiteralPath $candidate) {
                $dir = Split-Path -Parent $candidate
                for ($i = 0; $i -lt 5 -and $dir; $i++) {
                    if (Test-Path (Join-Path $dir 'publish_snapshots.py')) { $publisherRoots += $dir; break }
                    $dir = Split-Path -Parent $dir
                }
            }
        }
        $wd = [string]$action.WorkingDirectory
        if ($wd -and (Test-Path (Join-Path $wd 'publish_snapshots.py'))) { $publisherRoots += $wd }
    }
}
$publisherRoots = @($publisherRoots | Where-Object { $_ } | Select-Object -Unique)

$repoCandidates = @(
    (Join-Path $env:USERPROFILE 'OneDrive\Desktop\hyper_wallet_tracker_saas_v1'),
    'C:\dev\hyper_wallet_tracker_saas_v1'
)
foreach ($root in $publisherRoots) {
    $dir = $root
    for ($i = 0; $i -lt 5 -and $dir; $i++) {
        if (Test-Path (Join-Path $dir 'scripts\wallet_registry\prepare_ranking_v4.py')) { $repoCandidates += $dir; break }
        $dir = Split-Path -Parent $dir
    }
}
$repoRoots = @($repoCandidates | Where-Object { Test-Path (Join-Path $_ 'scripts\wallet_registry\prepare_ranking_v4.py') } | Select-Object -Unique)

# Record whether a publisher process appears to be running without exporting its full command line.
$processRows = @()
try {
    $processRows = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
        $_.Name -match 'python|cmd|powershell' -and $_.CommandLine -match '(?i)copycat|publish_snapshots'
    } | ForEach-Object {
        [ordered]@{ process_id = $_.ProcessId; name = $_.Name; executable = $_.ExecutablePath }
    })
} catch {}

# Snapshot files known to hold V2 or V3 index state/history. SQLite backup API is used
# so a live publisher's committed WAL data is included without stopping the process.
$indexCandidates = @(
    'C:\CopycatPersistentState\performance_index_state.json',
    'C:\CopycatPersistentState\performance_index_history.sqlite',
    'C:\CopycatPersistentState\scanner_state\index_activation.json'
)
$persistentSeries = 'C:\CopycatPersistentState\series'
if (Test-Path $persistentSeries) {
    $indexCandidates += @(Get-ChildItem -LiteralPath $persistentSeries -Filter 'index.sqlite' -File -Recurse -ErrorAction SilentlyContinue | ForEach-Object FullName)
}
foreach ($root in $publisherRoots) {
    $indexCandidates += (Join-Path $root 'scanner_state\performance_index_state.json')
    $indexCandidates += (Join-Path $root 'scanner_state\performance_index_history.sqlite')
    $indexCandidates += (Join-Path $root 'scanner_state\index_activation.json')
    $seriesRoot = Join-Path $root 'scanner_state\series'
    if (Test-Path $seriesRoot) {
        $indexCandidates += @(Get-ChildItem -LiteralPath $seriesRoot -Filter 'index.sqlite' -File -Recurse -ErrorAction SilentlyContinue | ForEach-Object FullName)
    }
}
$indexCandidates = @($indexCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -Unique)
$indexFiles = @()
$py = (Get-Command py.exe -ErrorAction SilentlyContinue).Source
if (-not $py) { $py = (Get-Command python.exe -ErrorAction SilentlyContinue).Source }
foreach ($source in $indexCandidates) {
    $leaf = Split-Path -Leaf $source
    $destName = '{0:D2}_{1}' -f $indexFiles.Count, $leaf
    $dest = Join-Path $backupDir $destName
    if ($source -match '\.(?:sqlite|db)$') {
        if (-not $py) { throw 'Python launcher not found; cannot make a consistent live SQLite backup. No source files were changed.' }
        $backupScript = Join-Path $work 'sqlite_backup.py'
        @'
import sqlite3, sys
from pathlib import Path
src, dst = sys.argv[1], sys.argv[2]
source = sqlite3.connect(Path(src).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
target = sqlite3.connect(dst, timeout=30)
try:
    source.backup(target)
    result = target.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError("SQLite integrity check failed: " + str(result))
finally:
    target.close()
    source.close()
'@ | Set-Content -LiteralPath $backupScript -Encoding UTF8
        & $py -3 $backupScript $source $dest
        if ($LASTEXITCODE -ne 0) { throw "SQLite backup failed for $source; no source files were changed." }
        Remove-Item -LiteralPath $backupScript -Force -ErrorAction SilentlyContinue
    } else {
        Copy-Item -LiteralPath $source -Destination $dest -Force
    }
    $indexFiles += [ordered]@{ source_path = $source; backup_file = $leaf; size_bytes = (Get-Item -LiteralPath $dest).Length }
}

$settings = @()
foreach ($root in $publisherRoots) {
    $envFile = Join-Path $root 'publisher.env'
    if (Test-Path $envFile) {
        foreach ($line in Get-Content -LiteralPath $envFile) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') {
                $key, $value = $Matches[1], $Matches[2].Trim('"').Trim("'")
                if ($key -in @('NO_UPLOAD','LOCAL_ONLY')) {
                    $safeValue = if ($value -match '^(?i:true|false|1|0|yes|no)$') { $value.ToLowerInvariant() } else { '<set>' }
                    $settings += "$key=$safeValue"
                }
                elseif ($key -match '(?i)TOKEN|SECRET|PASSWORD|ACCESS_KEY|API_KEY') { $settings += "$key=<present; value excluded>" }
                else { $settings += "$key=<present; value excluded>" }
            }
        }
    }
}

$inventory = [ordered]@{
    collected_at = (Get-Date).ToUniversalTime().ToString('o')
    publisher_roots_found = $publisherRoots
    repository_roots_found = $repoRoots
    scheduled_tasks = $taskRows
    matching_processes = $processRows
    index_backups = $indexFiles
    publisher_setting_names_and_safe_flags = $settings
    note = 'Read-only inventory and local backups only. No task, publisher, ranking, index or cloud setting was changed. Nothing was uploaded.'
}
$inventory | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $payload 'inventory.json') -Encoding UTF8

$downloads = Join-Path $env:USERPROFILE 'Downloads'
New-Item -ItemType Directory -Path $downloads -Force | Out-Null
$zip = Join-Path $downloads "Copycat-Audit-Handoff-$stamp.zip"
Compress-Archive -Path (Join-Path $payload '*') -DestinationPath $zip -CompressionLevel Optimal -Force
Remove-Item -LiteralPath $work -Recurse -Force
Write-Output "Audit bundle created: $zip"
Write-Output "Publisher roots found: $($publisherRoots.Count); repository roots found: $($repoRoots.Count); index backups: $($indexFiles.Count)"
Write-Output 'The ZIP stays on this PC. Review it before attaching it here.'
