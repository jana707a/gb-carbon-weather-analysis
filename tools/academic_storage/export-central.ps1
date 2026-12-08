#Requires -Version 7.4
param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$Dependencies,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
$private = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'gbcw-day5-i02'
$credential = Join-Path $private 'analytics-password'
$baseline = Join-Path $private 'ac03-ac06-batch2-install-baseline-v01.json'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
foreach ($path in @($private, $credential, $baseline)) {
    $item = Get-Item -LiteralPath $path -Force
    $acl = Get-Acl -LiteralPath $path
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($path -eq $private -and (!$item.PSIsContainer -or !$acl.AreAccessRulesProtected)) -or
        ($path -ne $private -and $item.PSIsContainer) -or
        $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @($sid,'S-1-5-18') -or
        $rules.Count -ne 2 -or $rules.IdentityReference.Value -notcontains $sid -or
        $rules.IdentityReference.Value -notcontains 'S-1-5-18' -or
        @($rules | Where-Object {$_.AccessControlType -ne 'Allow' -or $_.FileSystemRights -ne 'FullControl'}).Count) {
        throw 'Private directory or credential/baseline permissions differ'
    }
}
if ((Get-FileHash -LiteralPath $baseline).Hash -cne '67BD9509D9428573A514AE3DB27542380765895C3EAFDEC50F79C0D065D672BD') {
    throw 'Accepted recovery baseline hash differs'
}
$identity = ((Get-Content -LiteralPath $baseline -Raw | ConvertFrom-Json -AsHashtable -Depth 100).runtime.postgres -split '\|')[0]
if ($identity -cnotmatch '^[0-9a-f]{64}$') { throw 'Retained container identity unavailable' }
$env:PYTHONPATH = (Resolve-Path -LiteralPath $Dependencies).Path
$secret = [IO.File]::ReadAllText($credential).TrimEnd([char]13,[char]10)
try {
    $secret | & $Python -B (Join-Path $PSScriptRoot 'export.py') --container-id $identity --output $Output
    if ($LASTEXITCODE) { throw "Academic export exited $LASTEXITCODE" }
} finally {
    $secret = $null
    Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
}
