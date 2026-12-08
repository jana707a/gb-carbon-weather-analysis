#Requires -Version 7.4
[CmdletBinding()]
param(
    [string]$PrivateDirectory = (Join-Path $env:LOCALAPPDATA 'gbcw-day5-i02'),
    [switch]$ResumeEmptyVolume,
    [switch]$RepairRuntimeAuthentication,
    [switch]$VerifyMetabaseOnly,
    [switch]$RegisterMetabaseAnalytics
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$project = 'gbcw-day5-i02'
$db = "$project-db-1"
$metabase = "$project-metabase-1"
$projectDatabase = 'gbcw_day5_project'
$appDatabase = 'gbcw_day5_metabase'
$bootstrap = 'gbcw_day5_bootstrap'
$collector = 'gbcw_day5_collector'
$reader = 'gbcw_day5_bi'
$app = 'gbcw_day5_mb_app'
$url = 'http://127.0.0.1:5305'
$docker = @('--context', 'desktop-linux')
$compose = $docker + @('compose', '--project-directory', $root, '-p', $project,
    '-f', (Join-Path $root 'compose.day5.yaml'))
$images = @(
    'postgres:18.7@sha256:eb63372c1e05c755f55fa30cbd07aecc443676fc6c0fa90b9002d01537841e1a'
    'metabase/metabase:v0.65.7@sha256:f8dbde1aa67b525ed64637f1903a79c9320319360a9d7a3b995d68b8c0f3c2bb'
)

function Invoke-Docker {
    param([string]$Step, [string[]]$Arguments, [switch]$ReportComposeFailure)
    $result = @(& docker @Arguments 2>&1)
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        # Detached Compose startup reports engine errors without attaching service logs.
        if ($ReportComposeFailure) { $result | Select-Object -Last 8 | ForEach-Object { Write-Host $_ } }
        throw "$Step failed (Docker exit $exitCode)."
    }
    $result
}

function Invoke-OwnerSql {
    param([string]$Step, [string]$Database, [string]$Sql, [string[]]$PsqlArgs = @())
    $shell = 'export PGPASSWORD="$(cat /run/secrets/bootstrap_password)"; exec psql -X -w -v ON_ERROR_STOP=1 "$@"'
    $argsForDocker = $docker + @('exec', '-i', $db, 'sh', '-ec', $shell, 'psql',
        '-U', $bootstrap, '-d', $Database, '-At') + $PsqlArgs
    $result = @($Sql | & docker @argsForDocker 2>$null)
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (psql or Docker exit $LASTEXITCODE)." }
    $result
}

function Test-Login {
    param([string]$Role, [string]$Password, [string]$Database, [string]$Sql, [switch]$Denied)
    $shell = 'IFS= read -r PGPASSWORD; PGPASSWORD=$(printf %s "$PGPASSWORD" | tr -d "\r"); export PGPASSWORD LC_ALL=C; exec psql -X -w -h 127.0.0.1 -At -v ON_ERROR_STOP=1 "$@"'
    $result = @($Password | & docker @docker exec -i $db sh -ec $shell psql -U $Role -d $Database -c $Sql 2>&1)
    $exitCode = $LASTEXITCODE
    if ($Denied) {
        if ($exitCode -ne 2 -or ($result -join ' ') -cnotmatch 'permission denied for database') {
            throw "Expected database CONNECT denial for $Role on $Database."
        }
        return
    }
    if ($exitCode -ne 0 -or $result.Count -ne 1 -or $result[0] -cne 't') {
        throw "Verification failed for $Role on $Database."
    }
}

function New-PrivateValue {
    param([string]$Name)
    $value = 'D5a!' + [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    [IO.File]::WriteAllText((Join-Path $PrivateDirectory $Name), $value)
    $value
}

function Read-PrivateValue {
    param([string]$Name)
    $value = [IO.File]::ReadAllText((Join-Path $PrivateDirectory $Name))
    if ($value -cnotmatch '^D5a![A-Za-z0-9+/]{43}=$') {
        throw "Unexpected retained credential format for $Name."
    }
    $value
}

function Assert-PrivateDirectory {
    param([switch]$Initialized)
    $credentialNames = @('analytics-password', 'bootstrap-password', 'collector-password',
        'metabase-admin-password', 'metabase-db-password', 'metabase-encryption-key')
    if ($Initialized) { $credentialNames += 'collector-provisional.env' }
    $directory = Get-Item -LiteralPath $PrivateDirectory -Force
    $files = @(Get-ChildItem -LiteralPath $PrivateDirectory -Force)
    if (-not $directory.PSIsContainer -or (Compare-Object $credentialNames @($files.Name))) {
        throw 'Unexpected files in the retained credential directory.'
    }
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    foreach ($item in (@($directory) + $files)) {
        $acl = Get-Acl -LiteralPath $item.FullName
        $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @($owner, 'S-1-5-18') -or
            ($item.PSIsContainer -and -not $acl.AreAccessRulesProtected) -or
            ($item.FullName -ne $directory.FullName -and ($item.PSIsContainer -or
                ($item.Name -ne 'collector-provisional.env' -and $item.Length -ne 48))) -or
            $rules.Count -ne 2 -or $rules.IdentityReference.Value -notcontains $owner -or
            $rules.IdentityReference.Value -notcontains 'S-1-5-18' -or
            ($rules | Where-Object { $_.AccessControlType -ne 'Allow' -or $_.FileSystemRights -ne 'FullControl' })) {
            throw 'Unexpected ownership, ACL, or file type in the retained credential directory.'
        }
    }
}

function Set-RuntimePasswords {
    param([string]$CollectorPassword, [string]$ReaderPassword, [string]$AppPassword)
    $noAudit = Invoke-OwnerSql 'Check for PostgreSQL audit extensions' 'postgres' @'
SELECT current_setting('shared_preload_libraries') = ''
   AND current_setting('session_preload_libraries') = ''
   AND current_setting('local_preload_libraries') = '';
'@
    if ($noAudit -cne 't') { throw 'Unexpected PostgreSQL audit or preload configuration.' }
    # Non-TTY stdin contains only prompt responses. SQL is supplied separately.
    $shell = 'export PGPASSWORD="$(cat /run/secrets/bootstrap_password)"; tr -d "\r" | psql -X -w -q -v ON_ERROR_STOP=1 "$@"'
    $settings = @'
BEGIN;
SET LOCAL password_encryption = 'scram-sha-256';
SET LOCAL log_statement = 'none';
SET LOCAL log_min_messages = 'panic';
SET LOCAL log_min_error_statement = 'panic';
SET LOCAL log_duration = off;
SET LOCAL log_min_duration_statement = -1;
SET LOCAL log_min_duration_sample = -1;
SET LOCAL log_transaction_sample_rate = 0;
'@
    $arguments = $docker + @('exec', '-i', $db, 'sh', '-ec', $shell, 'psql', '-U', $bootstrap, '-d', 'postgres',
        '-c', $settings, '-c', "\password $collector", '-c', "\password $reader", '-c', "\password $app", '-c', 'COMMIT')
    $responses = @($CollectorPassword, $CollectorPassword, $ReaderPassword, $ReaderPassword, $AppPassword, $AppPassword)
    $null = $responses | & docker @arguments 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL native password transaction failed. Inspect state before retry.' }
}

function Invoke-Metabase {
    param([string]$Path, [hashtable]$Body, [hashtable]$Headers = @{}, [switch]$InspectQueryError)
    # Send the JSON verbatim on stdin and keep curl configuration on a separate descriptor.
    $endpoint = 'http://127.0.0.1:3000' + $Path
    $request = @('silent', 'max-time = 30', 'noproxy = "*"', 'write-out = "\n%{http_code}"',
        ('url = "{0}"' -f $endpoint), 'header = "Accept: application/json"')
    foreach ($key in $Headers.Keys) {
        $header = "$($key): $($Headers[$key])".Replace('\', '\\').Replace('"', '\"')
        $request += ('header = "{0}"' -f $header)
    }
    $json = ''
    if ($Body) {
        $json = ConvertTo-Json -InputObject $Body -Depth 8 -Compress
        $request += @('header = "Content-Type: application/json"', 'data-binary = "@-"')
    }
    $shell = 'IFS= read -r json; exec 3<&0; printf %s "$json" | tr -d "\r" | curl --disable --config /dev/fd/3'
    $response = @(((@($json) + $request) -join "`n") |
        & docker @docker exec -i $metabase sh -ec $shell 2>$null)
    if ($LASTEXITCODE -ne 0) {
        throw "Internal Metabase request failed for $Path. Check instance state before retrying any write."
    }
    $status = $response[-1]
    $bodyLines = @($response | Select-Object -SkipLast 1)
    if ($InspectQueryError -and $status -eq '400') {
        $errorBody = $bodyLines -join "`n"
        $result = $null
        if ($errorBody.TrimStart().StartsWith('{')) {
            try { $result = ConvertFrom-Json -InputObject $errorBody -AsHashtable -ErrorAction Stop } catch { }
        }
        $errorType = if ($result) { $result['error_type'] }
        if ([string]$errorType -cnotmatch '^[A-Za-z][A-Za-z0-9_-]{0,39}$') { $errorType = 'unspecified' }
        $category = switch -Regex ($errorBody) {
            'missing or invalid Database ID|invalid :database' { 'missing or invalid query database ID'; break }
            'password authentication failed|connection refused|database .*does not exist' { 'database connection'; break }
            'missing (?:required )?key' { 'missing query field'; break }
            'invalid dispatch' { 'invalid query type'; break }
            'invalid request body' { 'invalid HTTP request body'; break }
            'query validation|invalid query|invalid input|schema' { 'query schema validation'; break }
            'permission denied|insufficient privilege' { 'query permission'; break }
            'csrf|forgery' { 'request token validation'; break }
            'accept.header|content.type|media type' { 'HTTP media negotiation'; break }
            'invalid json|malformed json|parse (?:json|request)' { 'JSON request parsing'; break }
            default { 'unclassified' }
        }
        $schemaKeys = [regex]::Matches($errorBody,
            '(?i):(?:lib/type|database|stages|native|query|template-tags|parameters|settings|format_rows|pivot_results)\b'
        ).Value | Sort-Object -Unique
        $checks = @('disallowed key', 'extra key', 'missing required key', 'missing key', 'invalid type', 'should be a map',
            'expected map', 'unknown field', 'invalid dispatch', 'does not match schema', 'query must be', 'not allowed')
        $reason = @($checks | Where-Object { $errorBody.Contains($_, [StringComparison]::OrdinalIgnoreCase) })
        return @{ status = 'http-400'; errorType = $errorType; category = $category;
            schemaKeys = $schemaKeys; reason = $reason }
    }
    if ($status -notmatch '^2[0-9][0-9]$') {
        if ($status -notmatch '^[0-9]{3}$') { throw "Missing Metabase HTTP status for $Path." }
        throw "Internal Metabase request for $Path returned HTTP $status."
    }
    try { ($bodyLines -join "`n") | ConvertFrom-Json -ErrorAction Stop }
    catch { throw "Invalid internal Metabase response for $Path." }
}

function Complete-MetabaseSetup {
    param([string]$AdminPassword, [string]$ReaderPassword)
    $settings = Invoke-Metabase '/api/session/properties'
    if (-not $settings.'setup-token') { throw 'Expected a fresh Metabase setup token.' }
    $setup = Invoke-Metabase '/api/setup' @{
        token = $settings.'setup-token'
        user = @{ first_name = 'Day'; last_name = 'Five'; email = 'admin@day5.example'; password = $adminPassword }
        prefs = @{ site_name = 'GB Carbon Weather Day 5' }
    }
    if (-not $setup.id) { throw 'Metabase setup acknowledgement missing. Inspect app state before retrying.' }
    Add-MetabaseAnalytics -ReaderPassword $ReaderPassword -SessionId $setup.id
    Test-MetabaseConnection -SessionId $setup.id
}

function Add-MetabaseAnalytics {
    param([string]$ReaderPassword, [string]$SessionId)
    if (-not $SessionId) { throw 'An authenticated Metabase admin session is required.' }
    $eligible = Invoke-OwnerSql 'Check application owner and absence of the named analytics connection' $appDatabase @'
SELECT EXISTS (
    SELECT FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner
    WHERE c.oid = 'public.metabase_database'::regclass AND r.rolname = 'gbcw_day5_mb_app'
) AND EXISTS (
    SELECT FROM public.core_user WHERE email = 'admin@day5.example' AND is_superuser
) AND NOT EXISTS (
    SELECT FROM public.metabase_database WHERE name = 'Day 5 Analytics'
);
'@
    if ($eligible -cne 't') {
        throw 'Existing analytics registration or unexpected app ownership. No registration was submitted.'
    }
    $created = Invoke-Metabase '/api/database' @{
        engine = 'postgres'; name = 'Day 5 Analytics'; is_full_sync = $false
        details = @{
            host = 'db'; port = 5432; dbname = $projectDatabase; user = $reader
            password = $ReaderPassword; ssl = $false
        }
    } @{ 'X-Metabase-Session' = $SessionId }
    if ([string]$created.id -cnotmatch '^[1-9][0-9]*$') {
        throw 'Analytics registration acknowledgement was missing. Inspect app state before retrying.'
    }
    "Metabase accepted analytics registration $($created.id)."
}

function Test-MetabaseConnection {
    param([string]$AdminPassword, [string]$SessionId)
    $registeredIds = @(Invoke-OwnerSql 'Verify persistent Metabase application data' $appDatabase @'
SELECT d.id FROM public.metabase_database d
JOIN pg_class c ON c.oid = 'public.metabase_database'::regclass
JOIN pg_roles r ON r.oid = c.relowner
WHERE d.name = 'Day 5 Analytics' AND d.engine = 'postgres' AND r.rolname = 'gbcw_day5_mb_app'
  AND EXISTS (SELECT FROM public.core_user u WHERE u.email = 'admin@day5.example' AND u.is_superuser);
'@)
    $connectionId = 0
    if ($registeredIds.Count -ne 1 -or $registeredIds[0] -cnotmatch '^[1-9][0-9]*$' -or
        -not [int]::TryParse($registeredIds[0], [ref]$connectionId)) {
        throw 'Expected exactly one positive integer ID for the persisted analytics connection.'
    }
    if (-not $SessionId) {
        $session = Invoke-Metabase '/api/session' @{ username = 'admin@day5.example'; password = $AdminPassword }
        $SessionId = $session.id
    }
    if (-not $SessionId) { throw 'The established Metabase admin login did not return a session.' }
    $headers = @{ 'X-Metabase-Session' = $SessionId }
    $connection = Invoke-Metabase "/api/database/$connectionId" -Headers $headers
    if (($connection.id -isnot [int] -and $connection.id -isnot [long]) -or $connection.id -ne $connectionId -or
        $connection.name -cne 'Day 5 Analytics' -or $connection.engine -cne 'postgres') {
        throw 'Metabase API database identity did not match the persisted PostgreSQL registration.'
    }
    "Metabase API confirms persisted PostgreSQL connection $connectionId."
    $query = 'SELECT current_database() AS database_name, current_user AS reader_name, count(*) AS fuel_count FROM public.fuel_types'
    $formats = [ordered]@{
        'MBQL 5' = @{
            database = $connectionId; 'lib/type' = 'mbql/query'
            stages = @(@{ 'lib/type' = 'mbql.stage/native'; native = $query })
        }
        'legacy native' = @{ database = $connectionId; type = 'native'; native = @{ query = $query; 'template-tags' = @{} } }
    }
    $failures = @()
    foreach ($format in $formats.GetEnumerator()) {
        if ($format.Key -eq 'MBQL 5') {
            $data = Invoke-Metabase '/api/dataset' $format.Value $headers -InspectQueryError
            $rows = @(foreach ($row in $data.data.rows) {
                @{ database_name = $row[0]; reader_name = $row[1]; fuel_count = $row[2] }
            })
        } else {
            $payload = @{ query = (ConvertTo-Json -InputObject $format.Value -Depth 8 -Compress) }
            $data = Invoke-Metabase '/api/dataset/json' $payload $headers -InspectQueryError
            $rows = @($data)
        }
        if ($rows.Count -eq 1 -and $rows[0].database_name -ceq $projectDatabase -and
            $rows[0].reader_name -ceq $reader -and $rows[0].fuel_count -eq 9) {
            "Metabase connection $connectionId verified through JDBC as $reader with nine seeded fuel rows ($($format.Key))."
            "Metabase application state is stored in $appDatabase."
            return
        }
        if ($data.status -ceq 'http-400') {
            $details = @($data.reason) + @($data.schemaKeys)
            $failures += "$($format.Key) HTTP 400 ($($data.category), $($data.errorType); $($details -join ', '))"
        } else {
            $failures += "$($format.Key) did not return the expected row"
        }
    }
    throw "Neither Metabase query returned the expected database, reader, and nine seeded fuel rows: $($failures -join '; ')."
}

$mutex = [Threading.Mutex]::new($false, "$project-bootstrap")
if (-not $mutex.WaitOne(0)) { $mutex.Dispose(); throw 'Day 5 bootstrap is already running.' }
try {
    if ($VerifyMetabaseOnly -or $RegisterMetabaseAnalytics) {
        if ($ResumeEmptyVolume -or $RepairRuntimeAuthentication -or ($VerifyMetabaseOnly -and $RegisterMetabaseAnalytics)) {
            throw 'Choose one bootstrap operation.'
        }
        Assert-PrivateDirectory -Initialized
        if ((Invoke-Metabase '/api/health').status -cne 'ok') { throw 'Metabase container-local health failed.' }
        $session = Invoke-Metabase '/api/session' @{
            username = 'admin@day5.example'; password = (Read-PrivateValue 'metabase-admin-password')
        }
        if ($RegisterMetabaseAnalytics) {
            Add-MetabaseAnalytics -ReaderPassword (Read-PrivateValue 'analytics-password') -SessionId $session.id
        }
        Test-MetabaseConnection -SessionId $session.id
        $binding = Invoke-Docker 'Inspect actual Metabase port publication' ($docker + @('container', 'inspect',
            '--format', '{{json .NetworkSettings.Ports}}', $metabase))
        "Actual Metabase port publication: $binding"
        return
    }
    $platform = Invoke-Docker 'Linux engine check' ($docker + @('info', '--format', '{{.OSType}}/{{.Architecture}}'))
    if ($platform -notin @('linux/x86_64', 'linux/amd64')) { throw 'Day 5 requires the Linux amd64 engine.' }
    $running = @(Invoke-Docker 'Running container check' ($docker + @('ps', '--format', '{{.Names}}')))
    if ($RepairRuntimeAuthentication) {
        if ($ResumeEmptyVolume -or $running.Count -ne 1 -or $running[0] -cne $db) {
            throw 'Authentication repair requires only the initialized Day 5 database to be running.'
        }
        $dbImageId = Invoke-Docker 'Pinned PostgreSQL image ID' ($docker + @('image', 'inspect', '--format', '{{.Id}}', $images[0]))
        $identity = Invoke-Docker 'Initialized database identity' ($docker + @('container', 'inspect', '--format',
            '{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.Image}}|{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Name}}{{end}}{{end}}', $db))
        if ($identity -cne "$project|db|$dbImageId|${project}_pgdata") {
            throw 'Running PostgreSQL container does not match the approved project, image, and volume.'
        }
        $network = Invoke-Docker 'Initialized network identity' ($docker + @('network', 'inspect', '--format',
            '{{.Internal}}|{{range .IPAM.Config}}{{.Subnet}}{{end}}|{{len .Containers}}', "${project}_backend"))
        if ($network -cne 'true|10.251.53.0/28|1') { throw 'Unexpected Day 5 network state.' }
        $priorApp = @(Invoke-Docker 'Metabase prior state check' ($docker + @('ps', '-a', '--filter',
            "name=^/$metabase$", '--format', '{{.Names}}')))
        if ($priorApp.Count) { throw 'Metabase already has a container. Inspect it before a phase-specific continuation.' }
        $priorFrontend = @(Invoke-Docker 'Frontend network collision check' ($docker + @('network', 'ls', '--filter',
            "name=^${project}_frontend$", '--format', '{{.Name}}')))
        if ($priorFrontend.Count) { throw 'An existing frontend network requires inspection before continuing.' }
    } else {
        if ($running.Count) { throw "Existing containers are running: $($running -join ', ')." }
        foreach ($query in @(
            @('container', 'ls', '-a', '--filter', "label=com.docker.compose.project=$project", '--format', '{{.Names}}'),
            @('container', 'ls', '-a', '--filter', "name=$db", '--format', '{{.Names}}'),
            @('container', 'ls', '-a', '--filter', "name=$metabase", '--format', '{{.Names}}'),
            @('network', 'ls', '--filter', "name=${project}_backend", '--format', '{{.Name}}'),
            @('network', 'ls', '--filter', "name=${project}_frontend", '--format', '{{.Name}}')
        )) {
            if (@(Invoke-Docker 'Resource collision check' ($docker + $query)).Count) {
                throw 'An existing Day 5 resource requires inspection before bootstrap.'
            }
        }
    }
    $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if ($listeners.Port -contains 5305) { throw 'TCP port 5305 is occupied.' }
    $privatePath = [IO.Path]::GetFullPath($PrivateDirectory)
    if ($privatePath.Equals($root, [StringComparison]::OrdinalIgnoreCase) -or
        $privatePath.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Choose a private directory outside the checkout.'
    }
    $PrivateDirectory = $privatePath
    $parent = Get-Item -LiteralPath (Split-Path -Parent $PrivateDirectory)
    if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Private parent is a reparse point.' }
    $volumeName = "${project}_pgdata"
    $volumes = @(Invoke-Docker 'Volume collision check' ($docker + @('volume', 'ls', '--filter',
        "name=^$volumeName$", '--format', '{{.Name}}')))
    if ($RepairRuntimeAuthentication) {
        if ($volumes.Count -ne 1 -or $volumes[0] -cne $volumeName) { throw 'The original Day 5 volume is required.' }
        Assert-PrivateDirectory -Initialized
    } elseif ($ResumeEmptyVolume) {
        if ($volumes.Count -ne 1 -or $volumes[0] -cne $volumeName -or -not (Test-Path -LiteralPath $PrivateDirectory)) {
            throw 'The expected retained volume and credential directory are required for recovery.'
        }
        $identity = Invoke-Docker 'Retained volume ownership check' ($docker + @('volume', 'inspect', '--format',
            '{{.Driver}}|{{.Mountpoint}}|{{index .Labels "com.docker.compose.project"}}|{{index .Labels "com.docker.compose.volume"}}',
            $volumeName))
        if ($identity -cne "local|/var/lib/docker/volumes/$volumeName/_data|$project|pgdata") {
            throw 'Retained volume metadata does not match the Day 5 local volume.'
        }
        $users = @(Invoke-Docker 'Retained volume attachment check' ($docker + @('ps', '-a', '--filter',
            "volume=$volumeName", '--format', '{{.Names}}')))
        if ($users.Count) { throw 'The retained volume is attached to an existing container.' }
        $volumePath = "/mnt/docker-desktop-disk/data/docker/volumes/$volumeName/_data"
        $probe = 'test -d "$1" && test ! -L "$1"; contents=$(ls -A -- "$1"); test -z "$contents"'
        $null = & wsl -d docker-desktop -u root -- sh -ec $probe probe $volumePath 2>$null
        if ($LASTEXITCODE -ne 0) { throw 'Retained volume is nonempty or could not be read safely.' }
        Assert-PrivateDirectory
        'Verified retained Day 5 volume is empty and credential ACLs remain private.'
    } elseif ($volumes.Count -or (Test-Path -LiteralPath $PrivateDirectory)) {
        throw 'Existing Day 5 volume or credential directory. Fresh bootstrap stopped.'
    }
    foreach ($image in $images) {
        $identity = Invoke-Docker 'Pinned image check' ($docker + @('image', 'inspect', '--format',
            '{{.Os}}/{{.Architecture}} {{json .RepoDigests}}', $image))
        $digest = ($image -split '@')[1]
        if ($identity -notmatch '^linux/amd64 ' -or $identity -notlike "*@$digest*") {
            throw 'Cached image does not match the approved platform and digest.'
        }
        "Verified image $identity"
    }

    if ($ResumeEmptyVolume -or $RepairRuntimeAuthentication) {
        $null = Read-PrivateValue 'bootstrap-password'
        $collectorPassword = Read-PrivateValue 'collector-password'
        $readerPassword = Read-PrivateValue 'analytics-password'
        $appPassword = Read-PrivateValue 'metabase-db-password'
        $null = Read-PrivateValue 'metabase-encryption-key'
        $adminPassword = Read-PrivateValue 'metabase-admin-password'
    } else {
        $null = New-Item -Path $PrivateDirectory -ItemType Directory
        $acl = Get-Acl -LiteralPath $PrivateDirectory
        $acl.SetAccessRuleProtection($true, $false)
        foreach ($rule in @($acl.Access)) { $acl.RemoveAccessRuleAll($rule) }
        foreach ($sid in @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value, 'S-1-5-18') | Select-Object -Unique) {
            $principal = [Security.Principal.SecurityIdentifier]::new($sid)
            $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
                $principal, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'))
        }
        Set-Acl -LiteralPath $PrivateDirectory -AclObject $acl
        if (-not (Get-Acl -LiteralPath $PrivateDirectory).AreAccessRulesProtected) {
            throw 'Could not protect the private credentials directory.'
        }
        $null = New-PrivateValue 'bootstrap-password'
        $collectorPassword = New-PrivateValue 'collector-password'
        $readerPassword = New-PrivateValue 'analytics-password'
        $appPassword = New-PrivateValue 'metabase-db-password'
        $null = New-PrivateValue 'metabase-encryption-key'
        $adminPassword = New-PrivateValue 'metabase-admin-password'
    }
    $env:DAY5_SECRET_DIR = $PrivateDirectory

    $null = Invoke-Docker 'Compose configuration check' ($compose + @('config', '--quiet'))
    if (-not $RepairRuntimeAuthentication) {
        $null = Invoke-Docker 'Start the fresh Day 5 PostgreSQL service' (
            $compose + @('up', '-d', '--no-deps', '--no-recreate', 'db')) -ReportComposeFailure
        $ready = $false
        for ($step = 0; $step -lt 60; $step++) {
            $null = & docker @docker exec $db pg_isready -h 127.0.0.1 -U $bootstrap -d postgres 2>$null
            if ($LASTEXITCODE -eq 0) { $ready = $true; break }
            Start-Sleep -Seconds 2
        }
        if (-not $ready) { throw 'Day 5 PostgreSQL did not become TCP-ready.' }
        $cluster = @(Invoke-OwnerSql 'Verify the fresh cluster' 'postgres' @'
SELECT current_setting('server_version_num');
SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database;
SELECT count(*) FROM pg_roles WHERE rolname LIKE 'gbcw_day5_%' OR rolname IN
        ('gb_collector','gb_analytics_reader','gb_carbon_writer','gb_dataset_lineage_writer');
'@)
        if (($cluster -join '|') -cne '180007|postgres,template0,template1|1') {
            throw 'Unexpected PostgreSQL version, database, or role state.'
        }
        $null = Invoke-OwnerSql 'Create the two new databases' 'postgres' @"
CREATE DATABASE $projectDatabase;
CREATE DATABASE $appDatabase;
"@
        $sqlFiles = @(
            'schema.sql'
            'migrations/001_ingestion_metadata.sql'
            'migrations/002_ingestion_grants.sql'
            'migrations/003_fetch_execution.sql'
            'migrations/004_carbon_reconciliation.sql'
            'migrations/005_executed_lineage.sql'
            'migrations/006_generation_weather_lineage.sql'
        )
        foreach ($sqlFile in $sqlFiles) {
            $null = Invoke-OwnerSql "Apply $sqlFile" $projectDatabase '' @('-f', "/day5/$sqlFile")
            "Applied $sqlFile"
        }
        $accessSql = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'access.sql')
        $null = Invoke-OwnerSql 'Configure database and schema ACLs' $projectDatabase $accessSql
    } else {
        $appEmpty = Invoke-OwnerSql 'Verify that Metabase has not initialized its database' $appDatabase @'
SELECT NOT EXISTS (
    SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
);
'@
        if ($appEmpty -cne 't') { throw 'The Metabase application database already contains objects.' }
    }

    $deployment = Invoke-OwnerSql 'Verify initial deployment policy' $projectDatabase @'
SELECT deployment_id FROM carbon_private.policy
WHERE NOT history_enabled AND floor_utc IS NULL AND lookback_minutes IS NULL AND grace_minutes IS NULL
  AND active_cycle IS NULL AND active_pid IS NULL AND active_login IS NULL AND anchor IS NULL;
'@
    if ($deployment -cnotmatch '^[0-9a-f-]{36}$') { throw 'Missing clear deployment policy.' }
    if ($RepairRuntimeAuthentication) {
        $storedConfig = Get-Content -LiteralPath (Join-Path $PrivateDirectory 'collector-provisional.env')
        if ($storedConfig -cnotcontains "CARBON_EXPECTED_DEPLOYMENT_ID=$deployment") {
            throw 'The initialized project does not match the retained deployment UUID.'
        }
    }
    $verifySql = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'verify.sql')
    $null = Invoke-OwnerSql 'Verify effective access and serving columns' $projectDatabase $verifySql
    'Verified effective role privileges, database isolation, and required serving columns.'
    Set-RuntimePasswords $collectorPassword $readerPassword $appPassword
    $nowUtc = [DateTime]::UtcNow
    $cutover = $nowUtc.Date.AddHours($nowUtc.Hour + 1).ToString(
        'yyyy-MM-ddTHH:00:00Z', [Globalization.CultureInfo]::InvariantCulture)
    [IO.File]::WriteAllLines((Join-Path $PrivateDirectory 'collector-provisional.env'), @(
        'PGHOST=db', 'PGPORT=5432', "PGDATABASE=$projectDatabase", "PGUSER=$collector",
        "CARBON_EXPECTED_DEPLOYMENT_ID=$deployment", "GENERATION_HISTORY_FROM_UTC=$cutover"))
    "Deployment UUID: $deployment. History disabled; latch clear. Provisional Generation cutover: $cutover."
    Test-Login $collector $collectorPassword $projectDatabase "SELECT ingestion_meta.carbon_ready('$deployment'::uuid) AND current_user = session_user;"
    'Collector login and read-only deployment guard: PASS'
    Test-Login $reader $readerPassword $projectDatabase @'
SELECT current_user = session_user AND current_setting('transaction_read_only') = 'on'
AND (SELECT count(*) FROM public.fuel_types) = 9
AND (SELECT array_agg(source_name ORDER BY source_name)::text FROM public.data_sources) = '{carbon_intensity,open_meteo}'
AND (SELECT count(*) FROM public.locations) = 3;
'@
    'Analytics reader login and seeded dimensions: PASS'
    Test-Login $app $appPassword $appDatabase "SELECT current_user = session_user AND has_schema_privilege(current_user,'public','CREATE');"
    'Metabase application database login: PASS'
    foreach ($database in @($projectDatabase, $appDatabase, 'postgres')) {
        if ($database -ne $projectDatabase) {
            Test-Login $collector $collectorPassword $database 'SELECT true' -Denied
            Test-Login $reader $readerPassword $database 'SELECT true' -Denied
        }
        if ($database -ne $appDatabase) { Test-Login $app $appPassword $database 'SELECT true' -Denied }
    }
    'Authenticated cross-database CONNECT denials: PASS'

    $null = Invoke-OwnerSql 'Install the bundled Metabase citext prerequisite' $appDatabase @'
CREATE EXTENSION citext WITH SCHEMA public;
'@
    $null = Invoke-Docker 'Start the Day 5 Metabase service' (
        $compose + @('up', '-d', '--no-deps', '--no-recreate', 'metabase')) -ReportComposeFailure
    $ready = $false
    for ($step = 0; $step -lt 120; $step++) {
        try {
            $health = Invoke-Metabase '/api/health'
            if ($health.status -ceq 'ok') { $ready = $true; break }
        } catch { }
        if ((Invoke-Docker 'Inspect Metabase startup state' ($docker + @('container', 'inspect',
                '--format', '{{.State.Status}}', $metabase))) -ne 'running') {
            throw 'Metabase exited during startup. Inspect its application database and scoped logs before continuing.'
        }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Day 5 Metabase did not become healthy inside its container.' }

    Complete-MetabaseSetup -AdminPassword $adminPassword -ReaderPassword $readerPassword
    "Running: $db and $metabase only. Stop with the Day 5 Compose project and 'stop'."
    try { $hostHealth = Invoke-RestMethod -Uri "$url/api/health" -NoProxy -MaximumRedirection 0 -TimeoutSec 4 }
    catch { throw 'Internal Metabase checks passed but the required host loopback endpoint is unreachable.' }
    if ($hostHealth.status -cne 'ok') { throw 'The required host loopback endpoint is not healthy.' }
    'Metabase host loopback health: PASS'
}
finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
