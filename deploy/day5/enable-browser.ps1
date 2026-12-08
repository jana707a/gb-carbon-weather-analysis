#Requires -Version 7.4
[CmdletBinding()]
param([string]$PrivateDirectory = (Join-Path $env:LOCALAPPDATA 'gbcw-day5-i02'))

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$project = 'gbcw-day5-i02'
$postgres = "$project-db-1"
$metabase = "$project-metabase-1"
$backend = 'gbcw-day5-i02_backend'
$frontend = 'gbcw-day5-i02_frontend'
$subnet = '10.199.253.0/28'
$loopback = '127.0.0.1'
$port = 5305
$docker = @('--context', 'desktop-linux')
$options = [ordered]@{
    'com.docker.network.bridge.host_binding_ipv4' = $loopback
    'com.docker.network.bridge.enable_ip_masquerade' = 'false'
    'com.docker.network.bridge.enable_icc' = 'false'
}

function Invoke-Day5Docker {
    param([string[]]$Arguments)
    $output = @(& docker @docker @Arguments 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Docker $($Arguments[0..1] -join ' ') failed: $($output -join ' ')" }
    $output
}

function Read-ContainerNetworkState {
    param([string]$Name)
    $template = '{"id":{{json .Id}},"running":{{json .State.Running}},"project":{{json (index .Config.Labels "com.docker.compose.project")}}, "networks":{{json .NetworkSettings.Networks}},"requested":{{json .HostConfig.PortBindings}},"published":{{json .NetworkSettings.Ports}},"volumes":{{json .Mounts}}}'
    Invoke-Day5Docker @('container', 'inspect', '--format', $template, $Name) | ConvertFrom-Json -AsHashtable
}

function ConvertTo-IPv4Integer {
    param([string]$Address)
    $bytes = [Net.IPAddress]::Parse($Address).GetAddressBytes()
    16777216L * $bytes[0] + 65536L * $bytes[1] + 256L * $bytes[2] + $bytes[3]
}

function Assert-FrontendSubnetAvailable {
    $ids = @(Invoke-Day5Docker @('network', 'ls', '--quiet'))
    if (-not $ids.Count) { throw 'Could not inventory the current Docker networks.' }
    $dockerSubnets = @(Invoke-Day5Docker (@('network', 'inspect', '--format',
        '{{range .IPAM.Config}}{{println .Subnet}}{{end}}') + $ids))
    $hostRoutes = @(Get-NetRoute -AddressFamily IPv4 | Select-Object -ExpandProperty DestinationPrefix)
    $vmRoutes = @(& wsl -d docker-desktop -u root -- ip -4 route show table all)
    if ($LASTEXITCODE -ne 0) { throw 'Could not inventory the Docker Desktop VM routes.' }
    $vmPrefixes = foreach ($route in $vmRoutes) {
        if ($route -match '^(?:(?:local|broadcast|unicast|unreachable) )?((?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:/[0-9]{1,2})?)\b') {
            $Matches[1]
        }
    }
    $target = ConvertTo-IPv4Integer ($subnet.Split('/')[0])
    foreach ($prefix in ($dockerSubnets + $hostRoutes + $vmPrefixes | Sort-Object -Unique)) {
        if ($prefix -notmatch '^(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:/[0-9]{1,2})?$' -or $prefix -eq '0.0.0.0/0') {
            continue
        }
        $parts = $prefix.Split('/')
        $bits = if ($parts.Count -eq 2) { [int]$parts[1] } else { 32 }
        $shift = 32 - [Math]::Min($bits, 28)
        if (((ConvertTo-IPv4Integer $parts[0]) -shr $shift) -eq ($target -shr $shift)) {
            throw "Day 5 browser subnet $subnet overlaps $prefix."
        }
    }
}

function Assert-FrontendIdentity {
    $template = '{"internal":{{json .Internal}},"ipv6":{{json .EnableIPv6}},"driver":{{json .Driver}},"ipam":{{json .IPAM.Config}},"options":{{json .Options}},"containers":{{json .Containers}},"labels":{{json .Labels}}}'
    $state = Invoke-Day5Docker @('network', 'inspect', '--format', $template, $frontend) | ConvertFrom-Json -AsHashtable
    if ($state.internal -or $state.ipv6 -or $state.driver -cne 'bridge' -or
        $state.ipam.Count -ne 1 -or $state.ipam[0].Subnet -cne $subnet -or
        $state.labels['com.docker.compose.project'] -cne $project -or
        $state.labels['com.docker.compose.network'] -cne 'frontend') {
        throw 'The browser bridge differs from the approved Day 5 network definition.'
    }
    foreach ($option in $options.GetEnumerator()) {
        if ($state.options[$option.Key] -cne $option.Value) { throw "Unexpected browser bridge option $($option.Key)." }
    }
    $state
}

$mutex = [Threading.Mutex]::new($false, "$project-bootstrap")
if (-not $mutex.WaitOne(0)) { $mutex.Dispose(); throw 'Another Day 5 operation is in progress.' }
$attached = $false
try {
    $dbBefore = Read-ContainerNetworkState $postgres
    $mbBefore = Read-ContainerNetworkState $metabase
    $dbMount = @($dbBefore.volumes | Where-Object Destination -ceq '/var/lib/postgresql')
    if (-not $dbBefore.running -or -not $mbBefore.running -or $dbBefore.project -cne $project -or
        $mbBefore.project -cne $project -or $dbBefore.networks.Count -ne 1 -or
        -not $dbBefore.networks.Contains($backend) -or $dbMount.Count -ne 1 -or
        $dbMount[0].Name -cne 'gbcw-day5-i02_pgdata' -or
        $dbBefore.requested.Count -or @($dbBefore.published.Values | Where-Object { $_ }).Count) {
        throw 'Unexpected Day 5 PostgreSQL identity, storage, or port publication.'
    }
    $backendState = Invoke-Day5Docker @('network', 'inspect', '--format',
        '{{.Id}}|{{.Internal}}|{{range .IPAM.Config}}{{.Subnet}}{{end}}', $backend)
    if ($backendState -cnotmatch '^[a-f0-9]+\|true\|10\.251\.53\.0/28$') {
        throw 'The retained backend is outside the approved Day 5 isolation boundary.'
    }
    $binding = @($mbBefore.requested['3000/tcp'])
    if ($mbBefore.requested.Count -ne 1 -or $binding.Count -ne 1 -or
        $binding[0].HostIp -cne $loopback -or $binding[0].HostPort -cne "$port" -or
        -not $mbBefore.networks.Contains($backend) -or
        @($mbBefore.networks.Keys | Where-Object { $_ -cnotin @($backend, $frontend) }).Count) {
        throw 'Unexpected Metabase network or requested HTTP binding.'
    }

    $alreadyAttached = $mbBefore.networks.Contains($frontend)
    if (-not $alreadyAttached) {
        $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
        if ($listeners.Port -contains $port) { throw "TCP $port is already in use on the Windows host." }
    }
    $networkNames = @(Invoke-Day5Docker @('network', 'ls', '--filter', "name=^$frontend$", '--format', '{{.Name}}'))
    if (-not $networkNames.Count -and -not $alreadyAttached) {
        Assert-FrontendSubnetAvailable
        $create = @('network', 'create', '--driver', 'bridge', '--ipv6=false', '--subnet', $subnet,
            '--label', "com.docker.compose.project=$project", '--label', 'com.docker.compose.network=frontend')
        foreach ($option in $options.GetEnumerator()) { $create += @('--opt', "$($option.Key)=$($option.Value)") }
        $null = Invoke-Day5Docker ($create + $frontend)
        "Created the dedicated browser bridge $frontend on $subnet."
    }
    $frontendState = Assert-FrontendIdentity
    if (($alreadyAttached -and ($frontendState.containers.Count -ne 1 -or
            -not $frontendState.containers.Contains($mbBefore.id))) -or
        (-not $alreadyAttached -and $frontendState.containers.Count -ne 0)) {
        throw 'Unexpected container attached to the browser bridge.'
    }
    if (-not $alreadyAttached) {
        $null = Invoke-Day5Docker @('network', 'connect', '--gw-priority', '1', $frontend, $metabase)
        $attached = $true
    }

    $healthy = $false
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        try {
            $health = Invoke-RestMethod -Uri 'http://127.0.0.1:5305/api/health' -NoProxy -MaximumRedirection 0 -TimeoutSec 3
            if ($health.status -ceq 'ok') { $healthy = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $healthy) { throw 'The actual Windows loopback health endpoint did not respond.' }

    $mbAfter = Read-ContainerNetworkState $metabase
    $dbAfter = Read-ContainerNetworkState $postgres
    $actual = @($mbAfter.published['3000/tcp'])
    $listeners = @([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
        Where-Object Port -eq $port)
    $frontendState = Assert-FrontendIdentity
    $backendAfter = Invoke-Day5Docker @('network', 'inspect', '--format',
        '{{.Id}}|{{.Internal}}|{{range .IPAM.Config}}{{.Subnet}}{{end}}', $backend)
    $dbMountAfter = @($dbAfter.volumes | Where-Object Destination -ceq '/var/lib/postgresql')
    if ($backendAfter -cne $backendState -or $mbAfter.id -cne $mbBefore.id -or $dbAfter.id -cne $dbBefore.id -or
        -not $mbAfter.running -or -not $dbAfter.running -or $dbMountAfter.Count -ne 1 -or
        $dbMountAfter[0].Name -cne $dbMount[0].Name -or
        $mbAfter.networks.Count -ne 2 -or -not $mbAfter.networks.Contains($backend) -or
        -not $mbAfter.networks.Contains($frontend) -or $frontendState.containers.Count -ne 1 -or
        -not $frontendState.containers.Contains($mbAfter.id) -or
        $dbAfter.networks.Count -ne 1 -or -not $dbAfter.networks.Contains($backend) -or
        $dbAfter.requested.Count -or @($dbAfter.published.Values | Where-Object { $_ }).Count -or
        $actual.Count -ne 1 -or $actual[0].HostIp -cne $loopback -or $actual[0].HostPort -cne "$port" -or
        -not $listeners.Count -or @($listeners | Where-Object { $_.Address.IPAddressToString -cne $loopback }).Count) {
        throw 'Effective binding or retained-container isolation verification failed.'
    }
    "Windows loopback health: PASS ($loopback port $port only). PostgreSQL has no published host ports."
    "Retained container IDs: PostgreSQL $($dbAfter.id), Metabase $($mbAfter.id)."
    "Retained backend: $backend. PostgreSQL volume: $($dbMountAfter[0].Name)."
} catch {
    if ($attached) {
        try {
            $null = Invoke-Day5Docker @('network', 'disconnect', $frontend, $metabase)
            Write-Output 'The new Metabase frontend attachment was rolled back. The named bridge was retained.'
        } catch {
            Write-Warning 'Frontend rollback failed. Inspect the Day 5 endpoint before taking further action.'
        }
    }
    throw
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}

& (Join-Path $PSScriptRoot 'bootstrap.ps1') -PrivateDirectory $PrivateDirectory -VerifyMetabaseOnly
