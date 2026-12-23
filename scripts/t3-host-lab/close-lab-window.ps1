# Chrome can refuse window.close() after navigation. Ask only the dedicated
# Chrome app window displaying this shutdown's one-time title to close.
$ErrorActionPreference = 'Stop'
if ($boxaTag -cnotmatch '\A[a-f0-9]{32}\z') { return }
$local = [Environment]::GetFolderPath('LocalApplicationData')
$dir = Join-Path $local 'Boxa\T3Lab'
$profile = [regex]::Escape((Join-Path $dir 'Chrome'))
$app = [regex]::Escape([Uri]::new((Join-Path $dir 'open-lab.html')).AbsoluteUri)
$title = 'Boxa T3 ' + $boxaTag
for ($n = 0; $n -lt 12; $n++) {
    Start-Sleep -Milliseconds 250
    foreach ($window in @(Get-Process -Name chrome -ErrorAction SilentlyContinue)) {
        if (!$window.MainWindowHandle -or !$window.MainWindowTitle.StartsWith($title)) { continue }
        $info = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $window.Id)
        $cmd = $info.CommandLine
        if (!$cmd -or $cmd -notmatch ('(?:^|\s)\x22?--user-data-dir=\x22?' + $profile + '\x22?(?:\s|$)') -or
            $cmd -notmatch ('(?:^|\s)\x22?--app=\x22?' + $app + '\x22?(?:\s|$)')) { continue }
        $window.Refresh()
        if ($window.MainWindowTitle.StartsWith($title)) { [void]$window.CloseMainWindow() }
        return
    }
}
