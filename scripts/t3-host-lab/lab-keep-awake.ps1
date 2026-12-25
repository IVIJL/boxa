# Only the Lab picker's pipe owns this child. Never look up or stop an
# existing service, terminal daemon or tray by PID, port or executable name.
$ErrorActionPreference = 'Stop'
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Boxa'
$exe = Join-Path $root 'keep-awake.exe'
$logFile = Join-Path $root 'keep-awake.log'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { exit 2 }
$arguments = @('-port', '17777', '-log-file', ('"' + $logFile + '"'))
# Same WSL-only interface selection as ensure-keep-awake.sh. No firewall edits.
$gateway = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.InterfaceAlias -like 'vEthernet (WSL*' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1 -ExpandProperty IPAddress
if ($gateway) {
    $arguments += @('-listen-address', $gateway, '-listen-unsafe')
}
$loginSession = [Diagnostics.Process]::GetCurrentProcess().SessionId
function Test-Terminal {
    return [bool](Get-Process -Name 'wezterm-gui' -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq $loginSession })
}
function Get-HolderCount {
    $reply = $null
    try {
        $probe = [Net.HttpWebRequest]::Create('http://127.0.0.1:17777/v1/status')
        $probe.Proxy = $null
        $probe.AllowAutoRedirect = $false
        $probe.Timeout = 1000
        $probe.ReadWriteTimeout = 1000
        $reply = $probe.GetResponse()
        if ([int]$reply.StatusCode -ne 200) { return -1 }
        $reader = [IO.StreamReader]::new($reply.GetResponseStream())
        $state = ConvertFrom-Json -InputObject $reader.ReadToEnd()
        if ($state.activeHolders -is [array]) { return $state.activeHolders.Count }
    } catch {
        return -1
    } finally {
        if ($reply) { $reply.Dispose() }
    }
    return -1
}
$daemon = Start-Process -FilePath $exe -WindowStyle Hidden -ArgumentList $arguments -PassThru
try {
    if ($daemon.WaitForExit(400)) { exit 1 }
    $inputReader = [IO.StreamReader]::new([Console]::OpenStandardInput())
    $request = $inputReader.ReadToEndAsync()
    while (-not $request.Wait(1000)) {
        if ($daemon.HasExited) { exit 1 }
    }
    # The confirmed quit path has stopped all Boxas. Preserve the service
    # for a terminal launched later, whose duplicate daemon lost the bind.
    $word = $request.Result.Trim()
    if ($word -ne 'stop' -and ($word -ne 'quit' -or (Test-Terminal))) {
        $misses = 0
        while (-not $daemon.HasExited) {
            if (-not (Test-Terminal)) {
                $count = Get-HolderCount
                if ($count -lt 0) { $misses++ } else { $misses = 0 }
                if ($count -eq 0 -or $misses -ge 24) { break }
            }
            [void]$daemon.WaitForExit(5000)
        }
    }
} finally {
    if (-not $daemon.HasExited) {
        $daemon.Kill()
        [void]$daemon.WaitForExit(3000)
    }
    $daemon.Dispose()
}
