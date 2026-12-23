# Windows PowerShell, in-memory stand-ins only. No real process queries or closes.
$ErrorActionPreference = 'Stop'
$source = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'close-lab-window.ps1') -Raw
$source = $source.Replace('Get-Process ', 'Test-Window ').Replace('Get-CimInstance ', 'Test-Info ').Replace('Start-Sleep -Milliseconds 250', '')
if ($source -match 'Get-Process|Get-CimInstance|Start-Process|Stop-Process') { throw 'Review stand-ins' }
function Test-Window {
    param($Name,$ErrorAction)
    $window = [pscustomobject]@{ Id=22; MainWindowTitle=$testTitle; MainWindowHandle=42 }
    $window | Add-Member ScriptMethod Refresh { }
    $window | Add-Member ScriptMethod CloseMainWindow { $script:count++ }
    return $window
}
function Test-Info {
    param($ClassName,$Filter)
    if ($Filter -ne 'ProcessId=22') { throw 'Wrong process filter' }
    return [pscustomobject]@{CommandLine=$testCommand}
}
$script:count=0
$boxaTag='0123456789abcdef0123456789abcdef'
$base = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Boxa\T3Lab'
$redirect = [Uri]::new((Join-Path $base 'open-lab.html')).AbsoluteUri
$full = 'chrome.exe --user-data-dir="' + $base + '\Chrome" --app=' + $redirect
$code = [ScriptBlock]::Create($source)
$testTitle='Boxa T3 different'
$testCommand=$full
& $code
$testTitle='Boxa T3 ' + $boxaTag
foreach ($testCommand in @('chrome.exe', $full.Replace('\Chrome','\Chrome2'), $full.Replace('open-lab','other'))) { & $code }
if ($script:count -ne 0) { throw 'Unexpected close' }
$testCommand=$full
& $code
if ($script:count -ne 1) { throw 'Expected exactly one app close' }
Write-Output 'OK: only the matching app, profile and title qualified'
