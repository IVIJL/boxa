# Windows PowerShell 5.1. Test the same script text that WSL passes to -Command.
$ErrorActionPreference = 'Stop'
$source = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'open-chrome.ps1') -Raw
$source = $source.Replace('$local = [Environment]::GetFolderPath(''LocalApplicationData'')', '$local = $testDir')
$source = $source.Replace('$url = [Console]::In.ReadToEnd()', '$url = $dummy')
$source = $source.Replace('Start-Process -FilePath $chrome', 'Test-BoxaChromeCommand -FilePath $chrome')
if ($source.Contains('Start-Process') -or !$source.Contains('$local = $testDir') -or !$source.Contains('$url = $dummy')) {
    throw 'Review the test stand-ins for the updated launcher.'
}
function Test-BoxaChromeCommand {
    param($FilePath, $ArgumentList, $WorkingDirectory, $WindowStyle, $ErrorAction)
    $line = $ArgumentList -join ' '
    if ($line.Contains('launch=') -or $line.Contains('--remote-debugging') -or !$line.Contains('--user-data-dir="' + $WorkingDirectory + '\Chrome"') -or
        $WindowStyle -ne 'Normal' -or !(Test-Path -LiteralPath $FilePath) -or !$ArgumentList[-1].StartsWith('--app=file:///')) {
        throw 'Invalid Chrome command.'
    }
    $path = [Uri]::new($ArgumentList[-1].Substring(6)).LocalPath
    if ($path -ne (Join-Path $testDir 'Boxa\T3Lab\open-lab.html') -or ![IO.File]::ReadAllText($path).Contains($dummy)) {
        throw 'Expected the new link in the private redirect.'
    }
    $acl = [IO.File]::GetAccessControl($path)
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
    if (!$acl.AreAccessRulesProtected -or $rules.Count -ne 1 -or $rules[0].IdentityReference -ne $owner -or
        $rules[0].AccessControlType -ne 'Allow') { throw 'Expected a user-only file.' }
    $script:launches++
}
$run = [ScriptBlock]::Create($source)
$script:launches = 0
$temp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$testDir = Join-Path $temp ('Boxa Chrome test ' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testDir | Out-Null
try {
    # The launcher looks for a real Chrome installation first. Neither path is executed.
    $fixture = Join-Path $testDir 'Google\Chrome\Application'
    [void][IO.Directory]::CreateDirectory($fixture)
    [IO.File]::WriteAllText((Join-Path $fixture 'chrome.exe'), '')
    foreach ($n in @('a','b')) {
        $dummy = 'http://127.0.0.1:39831/#launch=0000000000.' + ($n*32) + '.' + ($n*64)
        & $run
    }
    if ($script:launches -ne 2) { throw 'Expected first launch and replacement.' }
    # Check Windows Shell's saved app identity, including switching back to the system browser.
    $helper = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'windows-lab.ps1') -Raw
    . ([ScriptBlock]::Create($helper))
    $id = Get-BoxaChromeAppId 'C:\Users\Example\AppData\Local\Boxa\T3Lab'
    if ($id -cne 'Chrome._/C:/Usersn-lab.html.Chrome.Default') { throw 'Incorrect Chrome app identity.' }
    $linkPath = Join-Path $testDir 'Boxa T3 Lab.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($linkPath)
    $link.TargetPath = Join-Path $fixture 'chrome.exe'
    $link.Save()
    $folder = (New-Object -ComObject Shell.Application).Namespace($testDir)
    foreach ($value in @($id,'')) {
        [BoxaT3AppId]::Set($linkPath, $value)
        $saved = $folder.ParseName('Boxa T3 Lab.lnk').ExtendedProperty('System.AppUserModel.ID')
        if ([string]$saved -cne $value) { throw 'Unexpected saved AppUserModelID.' }
    }
    Write-Output 'Private Chrome handoff, replacement and app identity OK'
} finally {
    $target = (Resolve-Path -LiteralPath $testDir).ProviderPath
    if ($target -ne $testDir -or [IO.Path]::GetDirectoryName($target) -ne $temp.TrimEnd('\')) {
        throw 'Unexpected test directory.'
    }
    Remove-Item -LiteralPath $target -Recurse -Force
}
