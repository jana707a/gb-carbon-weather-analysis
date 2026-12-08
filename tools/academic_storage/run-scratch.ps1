#Requires -Version 7.4
param([Parameter(Mandatory)][ValidateSet('Provision', 'Compare')][string]$Mode)

$ErrorActionPreference = 'Stop'
$docker = (Get-Command docker.exe -CommandType Application -TotalCount 1).Source
if (-not [IO.File]::Exists($docker)) { throw 'Docker executable unavailable' }
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'gbcw-academic-storage'
$snapshot = Join-Path $root 'day5-snapshot-v01'
$scratch = Join-Path $root 'scratch-control-v01'
$image = 'gbcw-academic-storage-runner:v01'
$dbImage = 'postgres:18.7@sha256:eb63372c1e05c755f55fa30cbd07aecc443676fc6c0fa90b9002d01537841e1a'
$db = 'gbcw-academic-storage-academic-db-1'
$network = 'gbcw-academic-storage_scratch'
$cli = @('--context', 'desktop-linux')
$scratchSubnet = '10.251.54.0/28'
# The host must reserve this subnet without Docker or host-route overlap.
$scratchOverride = @('networks:', '  scratch:', '    internal: true', '    ipam:',
    '      config:', "        - subnet: $scratchSubnet") -join [char]10
$compose = $cli + @('compose', '--project-name', 'gbcw-academic-storage', '-f', (Join-Path $PSScriptRoot 'compose.yaml'), '-f', '-')
$manifest = Join-Path $snapshot 'manifest.json'
$utf8 = [Text.UTF8Encoding]::new($false)
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')

function Invoke-ScratchDocker([string[]]$DockerArgs) {
    & $docker @DockerArgs
    if ($LASTEXITCODE) { throw "Scratch Docker command failed, exit $LASTEXITCODE" }
}

function Assert-ScratchAcl([string]$Path, [bool]$Directory) {
    $item = Get-Item -LiteralPath $Path -Force
    $acl = Get-Acl -LiteralPath $Path
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    if ($item.PSIsContainer -ne $Directory -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($Directory -and !$acl.AreAccessRulesProtected) -or
        $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @($sid.Value,$system.Value) -or
        $rules.Count -ne 2 -or $rules.IdentityReference.Value -notcontains $sid.Value -or
        $rules.IdentityReference.Value -notcontains $system.Value -or
        @($rules | Where-Object {$_.AccessControlType -ne 'Allow' -or $_.FileSystemRights -ne 'FullControl'}).Count) {
        throw 'Unexpected scratch credential/control ACL or file type'
    }
}

function New-ScratchFile([string]$Path, [byte[]]$Bytes) {
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $stream.Write($Bytes, 0, $Bytes.Length); $stream.Flush($true) }
    finally { $stream.Dispose() }
    Assert-ScratchAcl $Path $false
}

function Invoke-ScratchCompose([string[]]$Arguments) {
    $scratchOverride | & $docker @compose @Arguments
    if ($LASTEXITCODE) { throw "Scratch Compose command failed, exit $LASTEXITCODE" }
}

function Read-ScratchInspect([string[]]$Arguments, [string]$Stage) {
    $output = @(Invoke-ScratchDocker ($cli + $Arguments))
    try { $value = ConvertFrom-Json ($output -join [char]10) -AsHashtable -NoEnumerate }
    catch { throw "$Stage returned invalid JSON" }
    if ($value -isnot [array] -or $value.Count -ne 1 -or
        $value[0] -isnot [System.Collections.IDictionary]) { throw "$Stage did not return one object" }
    return $value[0]
}

function Convert-ScratchHostPath([string]$Path) {
    $value = $Path.Replace('\','/')
    if ($value -match '^/(?:run/desktop/mnt/host/|host_mnt/|mnt/host/)([A-Za-z])(/.*)$') {
        $value = $Matches[1] + ':' + $Matches[2]
    }
    return $value
}

function Assert-ScratchMounts($Mounts, [string]$SecretPath) {
    $data = @($Mounts | Where-Object { $_.Type -ceq 'volume' })
    $bind = @($Mounts | Where-Object { $_.Type -ceq 'bind' })
    if (@($Mounts).Count -ne 2 -or $data.Count -ne 1 -or $bind.Count -ne 1) {
        throw 'Scratch DB needs exactly one data volume and one secret bind'
    }
    if ($data[0].Name -cne 'gbcw-academic-storage_pgdata' -or $data[0].Driver -cne 'local' -or
        $data[0].Destination -cne '/var/lib/postgresql' -or $data[0].RW -ne $true) {
        throw 'Scratch data mount identity, destination or mode differs'
    }
    if ($bind[0].Destination -cne '/run/secrets/scratch_password' -or $bind[0].RW -ne $false -or
        (Convert-ScratchHostPath $bind[0].Source) -ine (Convert-ScratchHostPath $SecretPath)) {
        throw 'Scratch secret bind source, destination or mode differs'
    }
}

function Get-ScratchIdentity {
    $inspect = Read-ScratchInspect @('container','inspect',$db) 'Scratch DB inspect'
    if ($inspect.Id -cnotmatch '^[0-9a-f]{64}$' -or $inspect.Name -cne "/$db" -or
        $inspect.Config.Image -cne $dbImage -or $inspect.Platform -cne 'linux' -or
        $inspect.State.Running -ne $true -or $inspect.State.Health.Status -cne 'healthy') {
        throw 'Scratch DB identity, image, platform or health differs'
    }
    if ($inspect.HostConfig.PublishAllPorts -ne $false -or $inspect.HostConfig.PortBindings.Count -ne 0 -or
        @($inspect.NetworkSettings.Ports.Values | Where-Object { $null -ne $_ }).Count) {
        throw 'Scratch DB has a published port'
    }
    if ($inspect.NetworkSettings.Networks.Count -ne 1 -or
        -not $inspect.NetworkSettings.Networks.Contains($network) -or
        'academic-db' -cnotin $inspect.NetworkSettings.Networks[$network].Aliases) {
        throw 'Scratch DB network attachment or service alias differs'
    }
    Assert-ScratchMounts $inspect.Mounts $env:ACADEMIC_SCRATCH_PASSWORD_FILE
    $net = Read-ScratchInspect @('network','inspect',$network) 'Scratch network inspect'
    if ($net.Id -cnotmatch '^[0-9a-f]{64}$' -or $net.Name -cne $network -or
        $net.Id -cne $inspect.NetworkSettings.Networks[$network].NetworkID -or
        $net.Driver -cne 'bridge' -or $net.Scope -cne 'local' -or $net.Internal -ne $true -or
        @($net.IPAM.Config).Count -ne 1 -or $net.IPAM.Config[0].Subnet -cne $scratchSubnet -or
        $net.Containers.Count -ne 1 -or -not $net.Containers.Contains($inspect.Id) -or
        $net.Containers[$inspect.Id].Name -cne $db -or
        $net.Containers[$inspect.Id].EndpointID -cne $inspect.NetworkSettings.Networks[$network].EndpointID) {
        throw 'Scratch bridge identity, subnet, isolation or endpoint differs'
    }
    $runner = @(Invoke-ScratchDocker ($cli + @('image','inspect','--format','{{.Id}}',$image)))
    if ($runner.Count -ne 1 -or $runner[0] -cnotmatch '^sha256:[0-9a-f]{64}$') {
        throw 'Scratch runner image identity differs'
    }
    "$($inspect.Id)|$dbImage|$network|gbcw-academic-storage_pgdata", "$($net.Id)|$scratchSubnet", $runner[0]
}

if ((Get-Item -LiteralPath $snapshot -Force).Attributes -band [IO.FileAttributes]::ReparsePoint -or
    (Get-FileHash -LiteralPath $manifest).Hash -cne '18A40F1645F080BF9F40E35BECA8E3A3522AF31F5B1FC0FF114A0C89DE1640F3') {
    throw 'Accepted snapshot path or manifest hash differs'
}
$originalSnapshot = $env:ACADEMIC_SNAPSHOT_DIR
$originalSecret = $env:ACADEMIC_SCRATCH_PASSWORD_FILE
$env:ACADEMIC_SNAPSHOT_DIR = $snapshot
$env:ACADEMIC_SCRATCH_PASSWORD_FILE = Join-Path $scratch 'scratch-password'
try {
    if ($Mode -eq 'Provision') {
        if (Test-Path -LiteralPath $scratch) { throw 'Scratch control directory already exists' }
        $containers = @(Invoke-ScratchDocker ($cli + @('ps', '-a', '--filter',
                    'label=com.docker.compose.project=gbcw-academic-storage', '--format', '{{.Names}}')))
        $names = @(Invoke-ScratchDocker ($cli + @('ps', '-a', '--format', '{{.Names}}')))
        $networks = @(Invoke-ScratchDocker ($cli + @('network', 'ls', '--format', '{{.Name}}')))
        $volumes = @(Invoke-ScratchDocker ($cli + @('volume', 'ls', '--format', '{{.Name}}')))
        $images = @(Invoke-ScratchDocker ($cli + @('image', 'ls', '--format', '{{.Repository}}:{{.Tag}}')))
        if ($containers.Count -or $db -in $names -or $network -in $networks -or $image -in $images -or
            @($volumes | Where-Object { $_ -in 'gbcw-academic-storage_pgdata','gbcw-academic-storage_parquetwork' }).Count) {
            throw 'Existing scratch resources detected; no reuse or automatic cleanup'
        }
        Invoke-ScratchDocker ($cli + @('image', 'inspect', '--format', '{{.Id}}', $dbImage)) | Out-Null
        $null = New-Item -ItemType Directory -Path $scratch
        $acl = [Security.AccessControl.DirectorySecurity]::new()
        $acl.SetOwner($sid)
        $acl.SetAccessRuleProtection($true, $false)
        foreach ($who in @($sid, $system)) {
            $rule = [Security.AccessControl.FileSystemAccessRule]::new(
                $who, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
            $acl.AddAccessRule($rule)
        }
        Set-Acl -LiteralPath $scratch -AclObject $acl
        Assert-ScratchAcl $scratch $true
        $random = [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
        try {
            New-ScratchFile $env:ACADEMIC_SCRATCH_PASSWORD_FILE ($utf8.GetBytes([Convert]::ToHexString($random)))
        } finally { [Array]::Clear($random) }
        Invoke-ScratchCompose @('config', '--quiet')
        Invoke-ScratchCompose @('build', 'academic-runner')
        Invoke-ScratchCompose @('up', '-d', '--wait', '--wait-timeout', '45', '--no-build', 'academic-db')
        $identity = @(Get-ScratchIdentity)
        New-ScratchFile (Join-Path $scratch 'identity.txt') ($utf8.GetBytes(($identity -join [char]10)))
        'SCRATCH READY | internal, zero published ports, isolated credential and volume'
    } else {
        Assert-ScratchAcl $scratch $true
        Assert-ScratchAcl $env:ACADEMIC_SCRATCH_PASSWORD_FILE $false
        $identityPath = Join-Path $scratch 'identity.txt'
        Assert-ScratchAcl $identityPath $false
        $identity = @(Get-ScratchIdentity)
        if (($identity -join [char]10) -cne [IO.File]::ReadAllText($identityPath, $utf8)) {
            throw 'Provisioned scratch identity differs'
        }
        $volumes = @(Invoke-ScratchDocker ($cli + @('volume', 'ls', '--format', '{{.Name}}')))
        if ('gbcw-academic-storage_parquetwork' -in $volumes) { throw 'Scratch output volume already exists' }
        New-ScratchFile (Join-Path $scratch 'benchmark-dispatch.txt') ($utf8.GetBytes(
            [DateTimeOffset]::UtcNow.ToString('o', [Globalization.CultureInfo]::InvariantCulture)))
        Invoke-ScratchCompose @('run', '--rm', '--no-deps', '-T', 'academic-runner')
    }
} finally {
    $env:ACADEMIC_SNAPSHOT_DIR = $originalSnapshot
    $env:ACADEMIC_SCRATCH_PASSWORD_FILE = $originalSecret
}
