using System.Text.Json;
using Microsoft.Win32;

namespace TradeBotDesktop;

/// <summary>Saved in %APPDATA%\TradeBot\settings.json (deleted by the uninstaller). Holds no secrets:
/// the dashboard login lives in WebView2's own storage under %LOCALAPPDATA%\TradeBot.</summary>
public sealed class AppSettings
{
    public string Server { get; set; } = "";
    public string Lang { get; set; } = "";          // "en" or "ko"
    public int[]? Bounds { get; set; }              // x, y, width, height
    public bool Maximized { get; set; }

    public static string Dir => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "TradeBot");
    public static string DataDir => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TradeBot");
    static string FilePath => Path.Combine(Dir, "settings.json");

    public static AppSettings Load()
    {
        AppSettings s;
        try { s = JsonSerializer.Deserialize<AppSettings>(File.ReadAllText(FilePath)) ?? new(); }
        catch { s = new(); }
        if (s.Lang != "en" && s.Lang != "ko")
        {
            // First run: use the language picked in the installer, else the Windows language.
            var installed = Registry.GetValue(@"HKEY_CURRENT_USER\Software\TradeBot", "InstallLang", null) as string;
            s.Lang = installed == "korean" ? "ko"
                   : installed == "english" ? "en"
                   : System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ko" ? "ko" : "en";
        }
        return s;
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(Dir);
            var tmp = FilePath + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
            File.Move(tmp, FilePath, true);
        }
        catch { /* not fatal: settings are just remembered for next time */ }
    }

    /// <summary>Returns the cleaned-up address (https://host[:port]) or null if it isn't usable.
    /// Plain http is only allowed for this PC (testing), so the dashboard login never crosses the internet unencrypted.</summary>
    public static string? NormalizeServer(string input)
    {
        var t = input.Trim().TrimEnd('/');
        if (t.Length == 0) return null;
        if (!t.Contains("://")) t = "https://" + t;
        if (!Uri.TryCreate(t, UriKind.Absolute, out var u)) return null;
        bool local = u.IsLoopback;
        if (u.Scheme != Uri.UriSchemeHttps && !(local && u.Scheme == Uri.UriSchemeHttp)) return null;
        return u.GetLeftPart(UriPartial.Authority);
    }
}
