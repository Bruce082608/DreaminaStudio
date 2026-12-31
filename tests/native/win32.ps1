param([string]$Mode, [string]$Out, [int]$ProcId, [int]$Margin = 0, [int]$Backdrop = 0x00D9D4CE)
Add-Type -ReferencedAssemblies System.Drawing @"
using System; using System.Drawing; using System.Runtime.InteropServices;
public static class W {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll", SetLastError=true)] public static extern bool SystemParametersInfo(uint a, uint b, IntPtr c, uint d);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern bool SystemParametersInfoW(uint a, uint b, string c, uint d);
  [DllImport("user32.dll")] public static extern bool SetSysColors(int n, int[] i, int[] c);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string c, string t);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  // The runner's own notice about its paging file sits over the client.
  public static void HideNotice() { foreach (string t in new[] { "System Properties", "Performance Options" }) { IntPtr n = FindWindow(null, t); if (n != IntPtr.Zero) ShowWindow(n, 0); } }
  [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int a, out RECT r, int s);
  public static string Shot(IntPtr h, string path, int m) {
    SetThreadDpiAwarenessContext(new IntPtr(-4));
    RECT r; if (DwmGetWindowAttribute(h, 9, out r, 16) != 0) GetWindowRect(h, out r);
    int x = Math.Max(0, r.L - m), y = Math.Max(0, r.T - m), w = Math.Min(1920, r.R + m) - x, t = Math.Min(1080, r.B + m) - y;
    using (var b = new Bitmap(w, t)) { using (var g = Graphics.FromImage(b)) g.CopyFromScreen(x, y, 0, 0, new Size(w, t)); b.Save(path); }
    return string.Format("window {0},{1} {2}x{3} dpi {4}", r.L, r.T, r.R - r.L, r.B - r.T, GetDpiForWindow(h));
  }
}
"@
[W]::HideNotice()
if ($Mode -eq 'desktop') {
  try { Set-DisplayResolution -Width 1920 -Height 1080 -Force } catch { Write-Host "resolution: $_" }
  [W]::SystemParametersInfoW(20, 0, "", 3) | Out-Null
  [W]::SetSysColors(1, @(1), @($Backdrop)) | Out-Null
  Write-Host "scale 125%: $([W]::SystemParametersInfo(0x009F, 1, [IntPtr]::Zero, 1))"
  (New-Object -ComObject Shell.Application).MinimizeAll()
  Add-Type -AssemblyName System.Windows.Forms
  [W]::SetThreadDpiAwarenessContext([IntPtr](-4)) | Out-Null
  Write-Host "screen $([System.Windows.Forms.Screen]::PrimaryScreen.Bounds)"
  exit 0
}
$h = (Get-Process -Id $ProcId).MainWindowHandle
[W]::SetForegroundWindow($h) | Out-Null
Start-Sleep -Milliseconds 250
Write-Host "$(Split-Path -Leaf $Out): $([W]::Shot($h, $Out, $Margin))"
