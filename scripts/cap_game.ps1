
param([string]$Out = "D:\工作\Projects\BazaarCoach\data\game.png")
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class W2 {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  public static List<IntPtr> ForPid(uint pid) {
    var list = new List<IntPtr>();
    EnumWindows((h, l) => { uint p; GetWindowThreadProcessId(h, out p); if (p == pid) list.Add(h); return true; }, IntPtr.Zero);
    return list;
  }
}
"@
$p = Get-Process TheBazaar -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p) { Write-Output "NO_PROC"; exit 1 }
$best = [IntPtr]::Zero; $bestArea = 0; $info = @()
foreach ($h in [W2]::ForPid([uint32]$p.Id)) {
  $r = New-Object W2+RECT
  [void][W2]::GetWindowRect($h, [ref]$r)
  $sb = New-Object System.Text.StringBuilder 256
  [void][W2]::GetWindowText($h, $sb, 256)
  $w = $r.Right - $r.Left; $hh = $r.Bottom - $r.Top
  $info += ("h={0} {1}x{2} vis={3} title='{4}'" -f $h, $w, $hh, [W2]::IsWindowVisible($h), $sb.ToString())
  if ($w * $hh -gt $bestArea -and $w -gt 50) { $bestArea = $w * $hh; $best = $h }
}
$info | ForEach-Object { Write-Output $_ }
if ($best -eq [IntPtr]::Zero) { Write-Output "NO_BIG_WINDOW"; exit 1 }
$r = New-Object W2+RECT
[void][W2]::GetWindowRect($best, [ref]$r)
$w = $r.Right - $r.Left; $hh = $r.Bottom - $r.Top
$bmp = New-Object System.Drawing.Bitmap $w, $hh
$g = [System.Drawing.Graphics]::FromImage($bmp)
$dc = $g.GetHdc()
$ok = [W2]::PrintWindow($best, $dc, 2)
$g.ReleaseHdc($dc); $g.Dispose()
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
Write-Output ("PICK h={0} {1}x{2} printwindow={3} -> {4}" -f $best,$w,$hh,$ok,$Out)
