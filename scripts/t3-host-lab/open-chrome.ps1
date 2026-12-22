# Called by the WSL Lab launcher. Never put a pairing fragment in a process
# argument, shortcut, or profile path. Boxa issues a single-use two-minute URL.
$ErrorActionPreference = 'Stop'
$local = [Environment]::GetFolderPath('LocalApplicationData')
$roots = @([Environment]::GetFolderPath('ProgramFiles'), [Environment]::GetFolderPath('ProgramFilesX86'), $local)
$chrome = $null
foreach ($root in $roots) {
    if (!$root) { continue }
    $candidate = Join-Path $root 'Google\Chrome\Application\chrome.exe'
    if ([IO.File]::Exists($candidate)) { $chrome = $candidate; break }
}
if ($probeBoxaChrome) {
    if ($chrome) { Write-Output 'available' }
    return
}
$url = [Console]::In.ReadToEnd()
if ($url -cnotmatch '\Ahttp://127\.0\.0\.1:39831/#launch=[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}\z') {
    throw 'Invalid Boxa launch URL.'
}
if (!$chrome) { throw 'Google Chrome is unavailable.' }

# Use a private, stable path for Chrome's app identity across launches.
$dir = $local
foreach ($name in @('Boxa', 'T3Lab', 'Chrome')) {
    $dir = Join-Path $dir $name
    if (![IO.Directory]::Exists($dir)) { [void][IO.Directory]::CreateDirectory($dir) }
    if ([IO.File]::GetAttributes($dir) -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Redirected application directory.'
    }
}
$profile = $dir
$dir = [IO.Path]::GetDirectoryName($profile)
$start = Join-Path $dir 'open-lab.html'
$prefix = '<meta name="referrer" content="no-referrer"><meta http-equiv="refresh" content="0;url='
$html = $prefix + $url + '"><title>Boxa T3</title>'
if ([IO.File]::Exists($start)) {
    $item = Get-Item -LiteralPath $start -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 1024 -or
        ![IO.File]::ReadAllText($start).StartsWith($prefix + 'http://127.0.0.1:39831/#launch=')) {
        throw 'Refusing to overwrite an unmanaged file.'
    }
}
# Restrict the bootstrap to the current Windows user, even under inherited ACLs.
$owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
$acl = New-Object Security.AccessControl.FileSecurity
$acl.SetAccessRuleProtection($true, $false)
$acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($owner, 'FullControl', 'Allow'))
$tmp = Join-Path $dir ([IO.Path]::GetRandomFileName())
$file = [IO.File]::Create($tmp, 4096, [IO.FileOptions]::None, $acl)
try {
    $bytes = [Text.Encoding]::ASCII.GetBytes($html)
    $file.Write($bytes, 0, $bytes.Length)
} finally { $file.Dispose() }
if ([IO.File]::Exists($start)) {
    # Windows PowerShell converts $null to an empty file name for this overload.
    [IO.File]::Replace($tmp, $start, [System.Management.Automation.Language.NullString]::Value)
} else {
    [IO.File]::Move($tmp, $start)
}
$app = [Uri]::new($start).AbsoluteUri
$argsForChrome = @('--no-first-run','--no-default-browser-check','--profile-directory=Default',('--user-data-dir="' + $profile + '"'),('--app=' + $app))
Start-Process -FilePath $chrome -ArgumentList $argsForChrome -WorkingDirectory $dir -WindowStyle Normal -ErrorAction Stop
