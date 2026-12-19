$ErrorActionPreference = 'Stop'

# Match the Win32-Window controller in Snowbreak's interface.json.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

public static class SnowbreakWindow {
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern IntPtr FindWindowExW(IntPtr parent, IntPtr after, string className, string title);

    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int GetWindowTextW(IntPtr window, StringBuilder text, int capacity);

    private static readonly Regex Title = new Regex(@"^(尘白禁区|塵白禁域|Snowbreak[^\w]*Containment Zone)|Game  $");

    public static bool IsReady() {
        IntPtr window = IntPtr.Zero;
        var title = new StringBuilder(512);
        while ((window = FindWindowExW(IntPtr.Zero, window, "UnrealWindow", null)) != IntPtr.Zero) {
            title.Clear();
            if (GetWindowTextW(window, title, title.Capacity) > 0 && Title.IsMatch(title.ToString())) {
                return true;
            }
        }
        return false;
    }
}
'@

Start-Process -FilePath 'steam://rungameid/2668080'
$timer = [Diagnostics.Stopwatch]::StartNew()
do {
    if ([SnowbreakWindow]::IsReady()) {
        Write-Output ('Snowbreak game window ready after {0:F1}s.' -f $timer.Elapsed.TotalSeconds)
        return
    }
    Start-Sleep -Milliseconds 500
} while ($timer.Elapsed.TotalSeconds -lt 120)

throw 'Steam did not open a window matching the Snowbreak MFW controller within 120 seconds.'
