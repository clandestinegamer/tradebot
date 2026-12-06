using System.Diagnostics;
using System.Net;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace TradeBotDesktop;

public sealed class MainForm : Form
{
    readonly AppSettings settings = AppSettings.Load();
    readonly WebView2 web = new() { Dock = DockStyle.Fill };
    readonly MenuStrip menu = new();
    readonly System.Windows.Forms.Timer updateTimer = new() { Interval = 6 * 60 * 60 * 1000 };
    string? shimId;
    int offeredVersion;

    public MainForm()
    {
        S.Lang = settings.Lang;
        Text = "TradeBot";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        MinimumSize = new Size(420, 500);
        BackColor = ColorTranslator.FromHtml("#0d1117");
        web.DefaultBackgroundColor = BackColor;
        LoadWindowBounds();
        Controls.Add(web);
        Controls.Add(menu);
        MainMenuStrip = menu;
        BuildMenu();
        Load += async (_, _) => await StartAsync();
        FormClosing += (_, _) => SaveBounds();
        updateTimer.Tick += async (_, _) => await CheckForUpdateAsync(quiet: true);
    }

    // ── menu (rebuilt when the language changes) ──
    void BuildMenu()
    {
        menu.Items.Clear();
        var app = new ToolStripMenuItem(S.Get("menu_app"));
        app.DropDownItems.Add(new ToolStripMenuItem(S.Get("reload"), null, (_, _) => web.CoreWebView2?.Reload()) { ShortcutKeys = Keys.F5 });
        app.DropDownItems.Add(new ToolStripMenuItem(S.Get("server"), null, (_, _) => ChangeServer()));
        app.DropDownItems.Add(new ToolStripMenuItem(S.Get("update"), null, async (_, _) => await CheckForUpdateAsync(quiet: false)));
        app.DropDownItems.Add(new ToolStripSeparator());
        app.DropDownItems.Add(new ToolStripMenuItem(S.Get("about"), null, (_, _) =>
            MessageBox.Show(this, S.Get("about_text", Updater.VersionName, settings.Server), "TradeBot")));
        app.DropDownItems.Add(new ToolStripMenuItem(S.Get("exit"), null, (_, _) => Close()));
        var lang = new ToolStripMenuItem(S.Get("menu_lang"));
        lang.DropDownItems.Add(new ToolStripMenuItem("English", null, (_, _) => SetLanguage("en", fromPage: false)) { Checked = S.Lang == "en" });
        lang.DropDownItems.Add(new ToolStripMenuItem("한국어", null, (_, _) => SetLanguage("ko", fromPage: false)) { Checked = S.Lang == "ko" });
        menu.Items.Add(app);
        menu.Items.Add(lang);
    }

    async Task StartAsync()
    {
        if (string.IsNullOrEmpty(settings.Server) && !AskServer()) { Close(); return; }
        try
        {
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(AppSettings.DataDir, "WebView2"));
            await web.EnsureCoreWebView2Async(env);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            if (MessageBox.Show(this, S.Get("no_webview"), "TradeBot", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes)
                OpenExternal("https://developer.microsoft.com/microsoft-edge/webview2/");
            Close();
            return;
        }
        var core = web.CoreWebView2;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.AreBrowserAcceleratorKeysEnabled = true;
        core.NavigationStarting += OnNavigationStarting;
        core.NewWindowRequested += (_, e) => { e.Handled = true; OpenExternal(e.Uri); };
        core.NavigationCompleted += OnNavigationCompleted;
        core.WebMessageReceived += OnWebMessage;
        core.DocumentTitleChanged += (_, _) => Text = string.IsNullOrWhiteSpace(core.DocumentTitle) || core.DocumentTitle.StartsWith("data:") ? "TradeBot" : core.DocumentTitle;
        await RegisterShimAsync();
        core.Navigate(settings.Server + "/");
        updateTimer.Start();
        await Task.Delay(15000);
        await CheckForUpdateAsync(quiet: true);
    }

    // ── what the dashboard can call: window.TradeBotDesktop (only on the bot server's own pages) ──
    async Task RegisterShimAsync()
    {
        var core = web.CoreWebView2;
        if (core == null) return;
        if (shimId != null) core.RemoveScriptToExecuteOnDocumentCreated(shimId);
        string js(string s) => JsonSerializer.Serialize(s);
        shimId = await core.AddScriptToExecuteOnDocumentCreatedAsync($$"""
            (() => {
              if (location.origin !== {{js(settings.Server)}}) return;
              const post = (cmd, value) => window.chrome.webview.postMessage({ cmd, value: value || '' });
              window.TradeBotDesktop = Object.freeze({
                version: {{js(Updater.VersionName)}}, server: {{js(settings.Server)}}, lang: {{js(S.Lang)}},
                checkForUpdate: () => post('update'),
                changeServer: () => post('server'),
                setLanguage: l => post('lang', l),
              });
            })();
            """);
    }

    void OnWebMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!SameServer(e.Source)) return;                       // ignore anything not from the bot server
        string cmd, value;
        try
        {
            using var doc = JsonDocument.Parse(e.WebMessageAsJson);
            cmd = doc.RootElement.GetProperty("cmd").GetString() ?? "";
            value = doc.RootElement.GetProperty("value").GetString() ?? "";
        }
        catch { return; }
        switch (cmd)
        {
            case "update": _ = CheckForUpdateAsync(quiet: false); break;
            case "server": BeginInvoke(ChangeServer); break;
            case "lang": if (value is "en" or "ko") SetLanguage(value, fromPage: true); break;
        }
    }

    void SetLanguage(string lang, bool fromPage)
    {
        if (lang != S.Lang)
        {
            S.Lang = settings.Lang = lang;
            settings.Save();
            BuildMenu();
            _ = RegisterShimAsync();
        }
        // The page switches itself (and reloads) when the change came from the menu.
        if (!fromPage && web.CoreWebView2 != null)
            _ = web.CoreWebView2.ExecuteScriptAsync($"window.I18N && I18N.lang !== '{lang}' && I18N.set('{lang}')");
    }

    // ── keep the window on the bot server; everything else opens in the normal browser ──
    bool SameServer(string? uri) =>
        Uri.TryCreate(uri, UriKind.Absolute, out var u) && u.GetLeftPart(UriPartial.Authority) == settings.Server;

    void OnNavigationStarting(object? sender, CoreWebView2NavigationStartingEventArgs e)
    {
        if (SameServer(e.Uri) || e.Uri.StartsWith("data:") || e.Uri == "about:blank") return;
        e.Cancel = true;
        OpenExternal(e.Uri);
    }

    void OnNavigationCompleted(object? sender, CoreWebView2NavigationCompletedEventArgs e)
    {
        if (e.IsSuccess || e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
        var msg = WebUtility.HtmlEncode(S.Get("load_failed", settings.Server)).Replace("\n", "<br>");
        web.CoreWebView2.NavigateToString($"""
            <!doctype html><meta charset="utf-8"><body style="background:#0d1117;color:#e6edf3;font:15px 'Segoe UI','Malgun Gothic',sans-serif;
            display:flex;align-items:center;justify-content:center;height:90vh;text-align:center"><div><p>{msg}</p>
            <p><a href="{WebUtility.HtmlEncode(settings.Server)}/" style="color:#58a6ff">{WebUtility.HtmlEncode(S.Get("retry"))}</a></p></div>
            """);
    }

    static void OpenExternal(string uri)
    {
        if (Uri.TryCreate(uri, UriKind.Absolute, out var u) && (u.Scheme == Uri.UriSchemeHttps || u.Scheme == Uri.UriSchemeHttp || u.Scheme == Uri.UriSchemeMailto))
            Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true });
    }

    // ── server address ──
    bool AskServer()
    {
        using var dlg = new ServerDialog(settings.Server);
        if (dlg.ShowDialog(this.Visible ? this : null) != DialogResult.OK || dlg.Server == null) return false;
        settings.Server = dlg.Server;
        settings.Save();
        return true;
    }

    async void ChangeServer()
    {
        if (!AskServer()) return;
        await RegisterShimAsync();
        web.CoreWebView2?.Navigate(settings.Server + "/");
    }

    // ── updates ──
    async Task CheckForUpdateAsync(bool quiet)
    {
        Updater.Info? info;
        try { info = await Updater.CheckAsync(settings.Server); }
        catch (FileNotFoundException) { if (!quiet) MessageBox.Show(this, S.Get("no_update_info"), "TradeBot"); return; }
        catch (Exception ex) { if (!quiet) MessageBox.Show(this, S.Get("update_failed", ex.Message), "TradeBot"); return; }
        if (info == null) { if (!quiet) MessageBox.Show(this, S.Get("up_to_date", Updater.VersionName), "TradeBot"); return; }
        if (quiet && offeredVersion == info.versionCode) return;  // asked once already; don't nag
        offeredVersion = info.versionCode;
        var name = info.versionName ?? "1." + info.versionCode;
        if (MessageBox.Show(this, S.Get("update_ready", name, Updater.VersionName), "TradeBot",
                MessageBoxButtons.YesNo, MessageBoxIcon.Information) != DialogResult.Yes) return;
        try
        {
            UseWaitCursor = true;
            if (!await Updater.InstallAsync(settings.Server, info)) { MessageBox.Show(this, S.Get("update_bad_file"), "TradeBot"); return; }
            Close();                                             // the installer reopens TradeBot when it's done
        }
        catch (Exception ex) { MessageBox.Show(this, S.Get("update_failed", ex.Message), "TradeBot"); }
        finally { UseWaitCursor = false; }
    }

    // ── window size and position ──
    void LoadWindowBounds()
    {
        var b = settings.Bounds;
        if (b is { Length: 4 } && Screen.AllScreens.Any(s => s.WorkingArea.IntersectsWith(new Rectangle(b[0], b[1], b[2], b[3]))))
        {
            StartPosition = FormStartPosition.Manual;
            Bounds = new Rectangle(b[0], b[1], Math.Max(b[2], 420), Math.Max(b[3], 500));
        }
        else
        {
            StartPosition = FormStartPosition.CenterScreen;
            Size = new Size(1100, 860);
        }
        if (settings.Maximized) WindowState = FormWindowState.Maximized;
    }

    void SaveBounds()
    {
        var r = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
        settings.Bounds = [r.X, r.Y, r.Width, r.Height];
        settings.Maximized = WindowState == FormWindowState.Maximized;
        settings.Save();
    }
}
