using System.Diagnostics;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;

namespace TradeBotDesktop;

/// <summary>Updates come from the bot server: GitHub CI builds the installer, the server's
/// auto-update copies it to data/app/windows/, and this checks {server}/app/windows/version.json.
/// The installer is only run if its SHA-256 matches version.json.</summary>
public static class Updater
{
    public static int VersionCode => Assembly.GetExecutingAssembly().GetName().Version?.Minor ?? 0;
    public static string VersionName => "1." + VersionCode;

    static readonly HttpClient Http = new() { Timeout = TimeSpan.FromMinutes(5) };

    public record Info(int versionCode, string? versionName, string sha256);

    /// <summary>Returns the newer version on the server, or null if this one is current.
    /// Throws FileNotFoundException if the server has no Windows app yet.</summary>
    public static async Task<Info?> CheckAsync(string server)
    {
        using var r = await Http.GetAsync(server + "/app/windows/version.json");
        if (r.StatusCode == System.Net.HttpStatusCode.NotFound) throw new FileNotFoundException();
        r.EnsureSuccessStatusCode();
        var info = JsonSerializer.Deserialize<Info>(await r.Content.ReadAsStringAsync())
                   ?? throw new InvalidDataException("empty version.json");
        return info.versionCode > VersionCode ? info : null;
    }

    /// <summary>Downloads and starts the installer silently. Returns false if the file didn't match.
    /// The caller then closes the app; the installer reopens it when done.</summary>
    public static async Task<bool> InstallAsync(string server, Info info)
    {
        var bytes = await Http.GetByteArrayAsync(server + "/app/TradeBot-Setup.exe");
        if (!Convert.ToHexString(SHA256.HashData(bytes)).Equals(info.sha256, StringComparison.OrdinalIgnoreCase))
            return false;
        var dir = Path.Combine(Path.GetTempPath(), "TradeBot-update");
        Directory.CreateDirectory(dir);
        var file = Path.Combine(dir, $"TradeBot-Setup-{info.versionCode}.exe");
        await File.WriteAllBytesAsync(file, bytes);
        Process.Start(new ProcessStartInfo(file, "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LANG=" + (S.Lang == "ko" ? "korean" : "english"))
            { UseShellExecute = false });
        return true;
    }
}
