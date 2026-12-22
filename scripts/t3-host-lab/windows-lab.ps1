# AppUserModelID is an IShellLink property not exposed by WScript.Shell.
# Keep the WSL command, the app profile and the pinned window associated.
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class BoxaT3AppId {
 [StructLayout(LayoutKind.Sequential, Pack=4)] struct Key { public Guid fmtid; public uint pid; }
 [StructLayout(LayoutKind.Explicit, Size=24)] struct Value {
   [FieldOffset(0)] public ushort type;
   [FieldOffset(8)] public IntPtr str;
 }
 [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface IPropertyStore {
   void GetCount(out uint count);
   void GetAt(uint i, out Key key);
   void GetValue(ref Key key, out Value value);
   void SetValue(ref Key key, ref Value value);
   void Commit();
 }
 [DllImport("shell32.dll",CharSet=CharSet.Unicode,PreserveSig=false,ExactSpelling=true)]
 static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr context, uint flags, ref Guid iid, [MarshalAs(UnmanagedType.Interface)] out IPropertyStore store);
 [DllImport("shell32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
 static extern void SHChangeNotify(uint type, uint flags, [MarshalAs(UnmanagedType.LPWStr)] string path, IntPtr extra);
 public static void Set(string file, string id) {
   Guid iid=typeof(IPropertyStore).GUID;
   IPropertyStore store;
   SHGetPropertyStoreFromParsingName(file,IntPtr.Zero,2,ref iid,out store);
   Key key=new Key{fmtid=new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"),pid=5};
   Value value = new Value(); // VT_EMPTY removes a previous app ID.
   if (!String.IsNullOrEmpty(id)) {
     value.type=31; // VT_LPWSTR
     value.str=Marshal.StringToCoTaskMemUni(id);
   }
   try { store.SetValue(ref key,ref value);store.Commit(); }
   finally { Marshal.FreeCoTaskMem(value.str);Marshal.FinalReleaseComObject(store); }
   SHChangeNotify(0x00002000,0x0005,file,IntPtr.Zero);
 }
}
"@

function Get-BoxaChromeAppId([string]$folder) {
    # Chromium GenerateApplicationNameFromURL and ShellUtil::BuildAppUserModelId.
    # chromium/src chrome/installer/util/shell_util.cc, chrome/browser/shell_integration_win.cc
    # Three components share 64 characters, including two separators.
    $uri = [Uri]::new((Join-Path $folder 'open-lab.html')).AbsoluteUri
    if (!$uri.StartsWith('file:///')) { throw 'Expected a local Lab profile.' }
    $app = '_' + $uri.Substring('file://'.Length)
    if ($app.Length -gt 20) { $app = $app.Substring(0,10) + $app.Substring($app.Length-10) }
    return 'Chrome.' + $app + '.Chrome.Default'
}

function Install-BoxaLabIcon([string]$local, [string]$encoded) {
    foreach ($name in @('Boxa','T3Lab')) {
        $local = Join-Path $local $name
        [void][IO.Directory]::CreateDirectory($local)
        if ([IO.File]::GetAttributes($local) -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Redirected application directory.'
        }
    }
    $path = Join-Path $local 'Boxa-T3.ico'
    if (Test-Path -LiteralPath $path) {
        $item = Get-Item -LiteralPath $path -Force
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 1048576 -or
            [Convert]::ToBase64String([IO.File]::ReadAllBytes($path)) -cne $encoded) {
            throw 'Keeping unexpected Boxa-T3.ico. Move it before reinstalling.'
        }
    } else {
        $tmp = Join-Path $local ([IO.Path]::GetRandomFileName())
        [IO.File]::WriteAllBytes($tmp, [Convert]::FromBase64String($encoded))
        [IO.File]::Move($tmp,$path)
    }
    return $path
}
