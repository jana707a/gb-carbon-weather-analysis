#Requires -Version 7.4
[CmdletBinding()]
param(
    [ValidateSet('Prepare','Run','Status','Stop')][string]$Mode = 'Status'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$culture = [Globalization.CultureInfo]::InvariantCulture
$day = Join-Path $env:LOCALAPPDATA 'gbcw-day5-i03-20261203'
$state = Join-Path $day 'state'
$postgres = 'gbcw-day5-i02-db-1'
$metabase = 'gbcw-day5-i02-metabase-1'
$backend = 'gbcw-day5-i02_backend'
$collector = 'gbcw-day5-i03-collector'
$egress = 'gbcw-day5-i03_egress'
$subnet = '10.199.254.0/28'
$imageTag = 'gbcw-day5-i03-collector:20261203'
$task = 'GB Carbon Weather Day 5 I03 20261203'
$deployment = 'ef8f0c39-c03a-4648-9129-a6c7832bcb64'
$cutover = '2026-12-03T08:00:00Z'
$start = [DateTimeOffset]::Parse('2026-12-03T08:10:00Z', $culture)
$end = [DateTimeOffset]::Parse('2026-12-03T13:20:00Z', $culture)
$context = @('--context','desktop-linux')
$dock = (Get-Command docker.exe -ErrorAction Stop).Source

function Invoke-DayDocker {
    param([string[]]$Arguments)
    $out = @(& $dock @context @Arguments 2>$null)
    if ($LASTEXITCODE -ne 0) { throw "Docker $($Arguments[0..1] -join ' ') failed (exit $LASTEXITCODE)." }
    $out
}

function Format-Utc([DateTimeOffset]$At) {
    $At.UtcDateTime.ToString('yyyy-MM-ddTHH:mm:ssZ', $culture)
}

function Write-Status([string]$Message) {
    $line = "$(Format-Utc ([DateTimeOffset]::UtcNow)) $Message"
    [IO.File]::AppendAllText((Join-Path $day 'status.log'), $line + [Environment]::NewLine)
    $line
}

function Write-NewJson([string]$Path, $Value) {
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $Value -Depth 30 -Compress))
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally { $stream.Dispose() }
}

function Read-OwnerSql {
    param([string]$Sql, [string[]]$Options = @())
    $shell = 'export PGPASSWORD="$(cat /run/secrets/bootstrap_password)" PGOPTIONS="-c statement_timeout=10000"; exec psql -X -w -q -At -v ON_ERROR_STOP=1 "$@"'
    $argsForDocker = @('exec','-i',$postgres,'sh','-ec',$shell,'psql','-U','gbcw_day5_bootstrap',
        '-d','gbcw_day5_project') + $Options
    $result = @($Sql | & $dock @context @argsForDocker 2>$null)
    if ($LASTEXITCODE -ne 0) { throw 'Day 5 read-only PostgreSQL preflight or readback failed.' }
    $result
}

function Assert-Policy {
    $policy = @(Read-OwnerSql @'
SELECT deployment_id::text || '|' || current_setting('server_version_num') || '|'
     || (NOT history_enabled AND floor_utc IS NULL AND lookback_minutes IS NULL AND grace_minutes IS NULL
         AND active_cycle IS NULL AND active_pid IS NULL AND active_login IS NULL AND anchor IS NULL)::text
FROM carbon_private.policy;
'@)
    if ($policy.Count -ne 1 -or $policy[0] -cne "$deployment|180007|true") {
        throw 'Unexpected deployment, PostgreSQL version, history policy or active cycle latch.'
    }
}

function Read-ServiceIdentity([string]$Container) {
    Invoke-DayDocker @('container','inspect','--format','{{.Id}}|{{.State.Running}}', $Container)
}

function Read-CollectorState {
    $template = '{"id":{{json .Id}},"image":{{json .Image}},"running":{{json .State.Running}},"exit":{{json .State.ExitCode}},"restart":{{json .HostConfig.RestartPolicy.Name}},"ports":{{json .HostConfig.PortBindings}},"networks":{{json .NetworkSettings.Networks}},"approvedEnv":[{{range .Config.Env}}{{if or (eq . "PGHOST=db") (eq . "PGDATABASE=gbcw_day5_project") (eq . "PGUSER=gbcw_day5_collector") (eq . "CARBON_EXPECTED_DEPLOYMENT_ID=ef8f0c39-c03a-4648-9129-a6c7832bcb64") (eq . "GENERATION_HISTORY_FROM_UTC=2026-12-03T08:00:00Z")}}{{json .}},{{end}}{{end}}null]}'
    Invoke-DayDocker @('container','inspect','--format',$template,$collector) | ConvertFrom-Json -AsHashtable
}

function Assert-CollectorState($Config) {
    $runtime = Read-CollectorState
    if ($runtime.id -cne $Config.containerId -or $runtime.image -cne $Config.imageId -or
        $runtime.running -or $runtime.restart -cne 'no' -or $runtime.ports.Count -or
        $runtime.networks.Count -ne 2 -or -not $runtime.networks.Contains($backend) -or
        -not $runtime.networks.Contains($egress) -or @($runtime.approvedEnv | Where-Object { $_ } |
            Sort-Object -Unique).Count -ne 5) {
        throw 'Collector identity, network, port, running state or restart policy is unexpected.'
    }
    if ((Read-ServiceIdentity $postgres) -cne $Config.postgres -or
        (Read-ServiceIdentity $metabase) -cne $Config.metabase) {
        throw 'An I02 service identity or running state changed.'
    }
}

function Read-Slot([int]$Slot, [DateTimeOffset]$At, [int]$ExitCode) {
    $readbackSql = Get-Content -Raw -LiteralPath (Join-Path $day 'collect-readback.sql')
    $sqlOutput = @(Read-OwnerSql $readbackSql @('-v', "slot=$(Format-Utc $At)"))
    if ($sqlOutput.Count -ne 1) { throw 'Expected one structured readback result.' }
    $evidence = $sqlOutput[0] | ConvertFrom-Json -AsHashtable
    $ledger = @(Get-Content -LiteralPath (Join-Path $state 'attempts.jsonl') -ErrorAction SilentlyContinue |
        ForEach-Object { $_ | ConvertFrom-Json -AsHashtable } |
        Where-Object { $_.attempt[0] -eq $Slot })
    $holds = @($ledger | Where-Object event -ceq 'reserved')
    $completions = @($ledger | Where-Object event -cne 'reserved')
    $sent = @($evidence.attempts | Where-Object call_at)
    $evidence['slot'] = $Slot
    $evidence['exit_code'] = $ExitCode
    $evidence['ledger'] = $ledger
    $evidence['requests_reserved'] = $holds.Count
    $evidence['database_dispatches'] = $sent.Count
    Write-NewJson (Join-Path $day "slot-$Slot.evidence.json") $evidence
    Write-Status "slot $Slot evidence saved, $($holds.Count) charged attempt(s), $($sent.Count) DB dispatch record(s)."

    Assert-Policy
    if ($ExitCode -ne 0 -or $evidence.cycle_ids.Count -ne 1 -or $evidence.outcomes.Count -ne 3 -or
        $evidence.history_operation -cne 'disabled' -or (Test-Path (Join-Path $state 'HALTED')) -or
        $holds.Count -ne $completions.Count -or $holds.Count -ne $sent.Count -or
        @($evidence.attempts | Where-Object { $_.outcome -cin @('started','budget_exceeded','deferred','permanent','exhausted') }).Count) {
        throw 'Cycle exit, provider stop, attempt reconciliation, or committed terminal evidence failed.'
    }
    foreach ($entry in $holds) {
        $category = $entry.attempt[1]
        $attempt = $entry.attempt[2]
        $matchingDb = @($sent | Where-Object {
            $_.attempt -eq $attempt -and (($_.task_key -ceq $category) -or
                ($_.task_key -ceq 'weather' -and $_.city -ceq $category))
        })
        $matchingLocal = @($completions | Where-Object { ($_.attempt -join '|') -ceq ($entry.attempt -join '|') })
        if ($matchingDb.Count -ne 1 -or $matchingLocal.Count -ne 1 -or
            ($matchingLocal[0].event -ceq 'response' -and $matchingLocal[0].status -ne $matchingDb[0].http_status) -or
            ($matchingLocal[0].event -ceq 'transport_error' -and $null -ne $matchingDb[0].http_status)) {
            throw 'A charged attempt could not be matched to its database record.'
        }
    }
    foreach ($name in @('carbon','generation','weather')) {
        $outcome = @($evidence.outcomes | Where-Object task_key -ceq $name)
        if ($outcome.Count -ne 1) { throw 'Missing dataset outcome.' }
        if ($Slot -eq 1 -and $name -ceq 'generation') {
            if ($outcome[0].outcome -cne 'not_due' -or $outcome[0].reason -cne 'cutover_has_no_closed_hours' -or
                $outcome[0].run_id -or @($holds | Where-Object { $_.attempt[1] -ceq 'generation' }).Count -or
                @($evidence.attempts | Where-Object task_key -ceq 'generation').Count -or $holds.Count -gt 8) {
                throw 'First-slot Generation NOT_DUE or attempt ceiling check failed.'
            }
            continue
        }
        $eligible = if ($Slot -eq 1) { @('success') } else { @('success','partial') }
        $expectedReceipts = if ($name -ceq 'weather') { 3 } else { 1 }
        if ($outcome[0].outcome -cnotin $eligible -or $outcome[0].status -cnotin @('success','partial') -or
            -not $outcome[0].finished_at -or $outcome[0].quarantine_failed -or
            @($evidence.receipts | Where-Object task_key -ceq $name).Count -ne $expectedReceipts) {
            throw "Committed $name outcome or receipt gate failed."
        }
    }
    Write-NewJson (Join-Path $state "slot-$Slot.accepted.json") @{ slot = $Slot; gate = 'passed' }
    Write-Status "slot $Slot accepted, latch clear."
}

function Run-Window {
    $config = Get-Content -Raw -LiteralPath (Join-Path $day 'armed.json') | ConvertFrom-Json -AsHashtable
    Write-NewJson (Join-Path $day 'runner.claimed.json') @{ utc = (Format-Utc ([DateTimeOffset]::UtcNow)) }
    try {
        for ($index = 0; $index -lt 6; $index++) {
            $slot = $index + 1
            $at = $start.AddHours($index)
            if ([DateTimeOffset]::UtcNow -ge $at.AddSeconds(30)) { throw "Missed scheduled slot $slot. No catch-up." }
            while ([DateTimeOffset]::UtcNow -lt $at) {
                if (Test-Path (Join-Path $state 'STOP')) { Write-Status 'Safe stop requested between cycles.'; return }
                Start-Sleep -Milliseconds 400
            }
            if (Test-Path (Join-Path $state 'STOP')) { Write-Status 'Safe stop requested before dispatch.'; return }
            if (Test-Path (Join-Path $state 'HALTED')) { throw 'Collector guard already halted this window.' }
            if ($slot -gt 1 -and -not (Test-Path (Join-Path $state "slot-$index.accepted.json"))) {
                throw 'Previous cycle is missing verified committed readback.'
            }
            Assert-CollectorState $config
            Assert-Policy
            if ([DateTimeOffset]::UtcNow -ge $at.AddSeconds(30)) { throw "Missed scheduled slot $slot during preflight." }
            Write-Status "starting slot $slot at the approved UTC hour."
            Write-NewJson (Join-Path $day "slot-$slot.host-dispatch.json") @{ utc = (Format-Utc ([DateTimeOffset]::UtcNow)) }
            $null = Invoke-DayDocker @('container','start',$collector)
            $limit = $at.AddMinutes(5)
            $elapsed = [Diagnostics.Stopwatch]::StartNew()
            $runtime = Read-CollectorState
            while ($runtime.running -and [DateTimeOffset]::UtcNow -lt $limit -and $elapsed.Elapsed.TotalSeconds -lt 300) {
                Start-Sleep -Milliseconds 500
                $runtime = Read-CollectorState
            }
            if ($runtime.running) {
                # Do not kill a process that might be acknowledging a commit. Remove outbound access only.
                $null = Invoke-DayDocker @('network','disconnect',$egress,$collector)
                Write-Status "slot $slot reached deadline, collector egress detached. Database process was left intact for readback."
                while ($runtime.running -and [DateTimeOffset]::UtcNow -lt $end -and
                    [DateTimeOffset]::UtcNow -lt $limit.AddSeconds(60)) {
                    Start-Sleep -Seconds 1
                    $runtime = Read-CollectorState
                }
                try { Read-Slot $slot $at 124 } catch { Write-Status "deadline readback incomplete: $($_.Exception.Message)" }
                throw "Slot $slot exceeded the five-minute deadline. No later dispatches. Running=$($runtime.running)."
            }
            if ([DateTimeOffset]::UtcNow -ge $limit) {
                try { Read-Slot $slot $at 124 } catch { Write-Status "deadline readback incomplete: $($_.Exception.Message)" }
                throw "Slot $slot exit could not be verified within the deadline."
            }
            Read-Slot $slot $at $runtime.exit
        }
        Write-Status 'All six authorized slots completed. Collector is stopped.'
    } catch {
        Write-Status "HALTED: $($_.Exception.Message)"
        throw
    }
}

function Assert-NetworkSpace {
    $networkIds = @(Invoke-DayDocker @('network','ls','--quiet'))
    $dockerSubnets = @(Invoke-DayDocker (@('network','inspect','--format',
        '{{range .IPAM.Config}}{{println .Subnet}}{{end}}') + $networkIds))
    $hostRoutes = @(Get-NetRoute -AddressFamily IPv4 | Select-Object -ExpandProperty DestinationPrefix)
    $vmRoutes = @(& wsl -d docker-desktop -u root -- ip -4 route show table all)
    if ($LASTEXITCODE -ne 0) { throw 'Docker VM route inventory failed.' }
    $vmPrefixes = foreach ($route in $vmRoutes) {
        if ($route -match '^(?:(?:local|broadcast|unicast|unreachable) )?((?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:/[0-9]{1,2})?)\b') {
            $Matches[1]
        }
    }
    $base = [long]10 * 16777216 + 199 * 65536 + 254 * 256
    foreach ($prefix in ($dockerSubnets + $hostRoutes + $vmPrefixes | Sort-Object -Unique)) {
        if ($prefix -notmatch '^(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:/[0-9]{1,2})?$' -or $prefix -eq '0.0.0.0/0') { continue }
        $parts = $prefix.Split('/')
        $bits = if ($parts.Count -eq 2) { [int]$parts[1] } else { 32 }
        $shift = 32 - [Math]::Min($bits,28)
        $bytes = [Net.IPAddress]::Parse($parts[0]).GetAddressBytes()
        $route = [long]$bytes[0] * 16777216 + $bytes[1] * 65536 + $bytes[2] * 256 + $bytes[3]
        if (($route -shr $shift) -eq ($base -shr $shift)) { throw "Collector egress subnet overlaps $prefix." }
    }
}

function Prepare-Window {
    if ([DateTimeOffset]::UtcNow -ge $start.AddMinutes(-2)) { throw 'Insufficient time to arm the authorized first slot.' }
    if (Test-Path -LiteralPath $day) { throw 'A retained I03 directory exists. Inspect it before taking further action.' }
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { throw 'An I03 scheduled task already exists.' }
    if (@(Invoke-DayDocker @('container','ls','-a','--filter',"name=^/$collector$",'--format','{{.Names}}')).Count -or
        @(Invoke-DayDocker @('network','ls','--filter',"name=^$egress$",'--format','{{.Name}}')).Count) {
        throw 'A named I03 Docker resource already exists.'
    }
    $dbIdentity = Read-ServiceIdentity $postgres
    $mbIdentity = Read-ServiceIdentity $metabase
    if ($dbIdentity -notlike '*|true' -or $mbIdentity -notlike '*|true') { throw 'I02 services are not both running.' }
    $backendIdentity = Invoke-DayDocker @('network','inspect','--format',
        '{{.Internal}}|{{range .IPAM.Config}}{{.Subnet}}{{end}}|{{len .Containers}}',$backend)
    if ($backendIdentity -cne 'true|10.251.53.0/28|2') { throw 'Unexpected I02 backend network state.' }
    $dbPorts = Invoke-DayDocker @('container','inspect','--format','{{json .HostConfig.PortBindings}}',$postgres)
    if ($dbPorts -cnotin @('{}','null')) { throw 'PostgreSQL has unexpected host port bindings.' }
    Assert-Policy
    $cycleCount = @(Read-OwnerSql 'SELECT count(*) FROM ingestion_meta.pipeline_cycles;')
    if ($cycleCount.Count -ne 1 -or $cycleCount[0] -cne '0') { throw 'Existing Day 5 source cycles require reconciliation before arming.' }
    $readback = @(Read-OwnerSql (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'collect-readback.sql')) @(
        '-v','slot=2026-12-03T08:10:00Z'))
    if ($readback.Count -ne 1 -or ($readback[0] | ConvertFrom-Json -AsHashtable).cycle_ids.Count -ne 0) {
        throw 'The focused read-only evidence query did not validate.'
    }
    $image = Invoke-DayDocker @('image','inspect','--format','{{.Os}}/{{.Architecture}}|{{.Id}}',$imageTag)
    if ($image -cnotmatch '^linux/amd64\|(sha256:[a-f0-9]{64})$') { throw 'The approved collector image is missing or incompatible.' }
    $imageId = $Matches[1]
    $source = Join-Path $PSScriptRoot 'collect-window.py'
    $secret = Join-Path $env:LOCALAPPDATA 'gbcw-day5-i02/collector-password'
    $secretItem = Get-Item -LiteralPath $secret -Force
    if ($secretItem.PSIsContainer -or $secretItem.Length -ne 48 -or
        ($secretItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected retained collector credential file.'
    }
    Assert-NetworkSpace
    $validation = @('run','--rm','--pull','never','--network','none','--read-only','--tmpfs','/tmp',
        '--cap-drop','ALL','--security-opt','no-new-privileges=true',
        '--mount',"type=bind,source=$source,target=/i03-launcher,readonly",
        '--mount',"type=bind,source=$secret,target=/run/i03-password,readonly",
        '--env','PYTHONPATH=/app',$imageId,'sh','-ec',
        'test -r /run/i03-password; python /i03-launcher --self-test && python -c "import ingest_data"')
    $proof = @(Invoke-DayDocker $validation)
    if ($proof -cnotcontains 'Day 5 orchestration self-test passed with synthetic dispatches only.') {
        throw 'Offline launcher evidence was missing.'
    }
    'No-network guard self-test, secret mount readability and accepted collector import: PASS'

    $null = New-Item -Path $day -ItemType Directory
    $acl = Get-Acl -LiteralPath $day
    $acl.SetAccessRuleProtection($true,$false)
    foreach ($rule in @($acl.Access)) { $acl.RemoveAccessRuleAll($rule) }
    $user = [Security.Principal.WindowsIdentity]::GetCurrent()
    foreach ($sid in @($user.User.Value,'S-1-5-18') | Select-Object -Unique) {
        $principal = [Security.Principal.SecurityIdentifier]::new($sid)
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            $principal,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
    }
    Set-Acl -LiteralPath $day -AclObject $acl
    if (-not (Get-Acl -LiteralPath $day).AreAccessRulesProtected) { throw 'Could not protect I03 private state.' }
    $null = New-Item -Path $state -ItemType Directory
    foreach ($file in @('collect-control.ps1','collect-readback.sql','collect-window.py')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $day
    }
    $null = Invoke-DayDocker @('network','create','--driver','bridge','--ipv6=false','--subnet',$subnet,
        '--opt','com.docker.network.bridge.enable_icc=false','--label','org.gbcw.stage=i03',$egress)
    $launcher = Join-Path $day 'collect-window.py'
    $containerId = Invoke-DayDocker @('container','create','--name',$collector,'--network',"name=$egress,gw-priority=1",
        '--label','org.gbcw.stage=i03','--pull','never','--restart','no','--init','--cap-drop','ALL',
        '--security-opt','no-new-privileges=true','--read-only','--tmpfs','/tmp','--log-driver','none',
        '--mount',"type=bind,source=$launcher,target=/i03-launcher,readonly",
        '--mount',"type=bind,source=$secret,target=/run/i03-password,readonly",
        '--mount',"type=bind,source=$state,target=/i03-state",
        '--env','PYTHONPATH=/app','--env','PGHOST=db','--env','PGPORT=5432',
        '--env','PGDATABASE=gbcw_day5_project','--env','PGUSER=gbcw_day5_collector',
        '--env',"CARBON_EXPECTED_DEPLOYMENT_ID=$deployment",'--env',"GENERATION_HISTORY_FROM_UTC=$cutover",
        $imageId,'python','/i03-launcher')
    $null = Invoke-DayDocker @('network','connect',$backend,$collector)
    $config = @{ containerId=$containerId; imageId=$imageId; postgres=$dbIdentity; metabase=$mbIdentity }
    Assert-CollectorState $config
    Write-NewJson (Join-Path $day 'armed.json') $config
    $script = Join-Path $day 'collect-control.ps1'
    $pwsh = (Get-Command pwsh.exe).Source
    $action = New-ScheduledTaskAction -Execute $pwsh -Argument ('-NoProfile -NonInteractive -File "{0}" -Mode Run' -f $script) -WorkingDirectory $day
    $trigger = New-ScheduledTaskTrigger -Once -At ($start.AddMinutes(-1).LocalDateTime)
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -WakeToRun -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 5 -Minutes 30)
    $taskPrincipal = New-ScheduledTaskPrincipal -UserId $user.Name -LogonType Interactive -RunLevel Limited
    $null = Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -Principal $taskPrincipal
    $registered = Get-ScheduledTask -TaskName $task
    $next = (Get-ScheduledTaskInfo -TaskName $task).NextRunTime
    if ($registered.State -ne 'Ready' -or $registered.Settings.StartWhenAvailable -or
        ([DateTimeOffset]$next).ToUniversalTime() -ne $start.AddMinutes(-1)) {
        throw 'Scheduled task readback did not match the authorized UTC trigger and no-catch-up setting.'
    }
    Write-Status "armed Task Scheduler at $(Format-Utc ($start.AddMinutes(-1))); first dispatch $(Format-Utc $start); deadline $(Format-Utc $end)."
    "Verified collector $collector ($containerId) created and stopped with no published ports."
    "Collector image $imageId; dedicated egress $egress $subnet; retained internal backend $backend."
    'No live source calls or collector starts occurred during preparation.'
}

switch ($Mode) {
    'Run' { Run-Window }
    'Status' {
        if (Test-Path (Join-Path $day 'status.log')) {
            Get-Content -LiteralPath (Join-Path $day 'status.log') -Tail 20
        } else { 'No I03 status has been written.' }
    }
    'Stop' {
        if (-not (Test-Path -LiteralPath $state -PathType Container)) { throw 'No I03 window is armed.' }
        if (-not (Test-Path (Join-Path $state 'STOP'))) {
            Write-NewJson (Join-Path $state 'STOP') @{ utc = (Format-Utc ([DateTimeOffset]::UtcNow)) }
        }
        'Safe stop requested. No later slot will start. A cycle already in progress can drain within its deadline.'
    }
    'Prepare' { Prepare-Window }
}
