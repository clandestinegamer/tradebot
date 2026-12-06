namespace TradeBotDesktop;

/// <summary>The app's own words (menus and dialogs) in English and Korean.
/// The dashboard inside the window translates itself (dashboard/i18n.js) and stays in step with this.</summary>
public static class S
{
    public static string Lang = "en";

    static readonly Dictionary<string, (string en, string ko)> T = new()
    {
        ["menu_app"] = ("&TradeBot", "TradeBot(&T)"),
        ["reload"] = ("&Reload", "새로고침(&R)"),
        ["server"] = ("Change &server…", "서버 변경(&S)…"),
        ["update"] = ("Check for &updates", "업데이트 확인(&U)"),
        ["about"] = ("&About TradeBot", "TradeBot 정보(&A)"),
        ["exit"] = ("E&xit", "종료(&X)"),
        ["menu_lang"] = ("&Language", "언어(&L)"),
        ["server_title"] = ("TradeBot server", "TradeBot 서버"),
        ["server_prompt"] = ("Your bot server's address (the same one you open in your phone's browser):",
                             "봇 서버 주소 (휴대폰 브라우저에서 여는 주소와 같습니다):"),
        ["server_bad"] = ("That address doesn't look right. It should start with https://",
                          "주소가 올바르지 않습니다. https:// 로 시작해야 합니다."),
        ["ok"] = ("OK", "확인"),
        ["cancel"] = ("Cancel", "취소"),
        ["no_webview"] = ("TradeBot needs Microsoft Edge WebView2, which isn't installed on this PC.\n\nOpen the download page now?",
                          "TradeBot을 실행하려면 Microsoft Edge WebView2가 필요한데 이 PC에 설치되어 있지 않습니다.\n\n지금 다운로드 페이지를 열까요?"),
        ["up_to_date"] = ("You have the newest version ({0}).", "최신 버전입니다 ({0})."),
        ["no_update_info"] = ("The server has no Windows app published yet.", "서버에 아직 Windows 앱이 게시되지 않았습니다."),
        ["update_failed"] = ("Couldn't check for updates: {0}", "업데이트를 확인하지 못했습니다: {0}"),
        ["update_ready"] = ("TradeBot {0} is ready (you have {1}).\n\nInstall it now? TradeBot will close and reopen by itself.",
                            "TradeBot {0} 버전을 설치할 수 있습니다 (현재 {1}).\n\n지금 설치할까요? TradeBot이 닫혔다가 자동으로 다시 열립니다."),
        ["update_bad_file"] = ("The downloaded update didn't match its checksum, so it was not installed.",
                               "다운로드한 업데이트의 체크섬이 맞지 않아 설치하지 않았습니다."),
        ["about_text"] = ("TradeBot for Windows {0}\n\nServer: {1}\n\nUninstall from Windows Settings → Apps → Installed apps.",
                          "TradeBot for Windows {0}\n\n서버: {1}\n\n제거: Windows 설정 → 앱 → 설치된 앱"),
        ["load_failed"] = ("Couldn't reach {0}.\n\nCheck your internet connection, or the server address (TradeBot menu → Change server).",
                           "{0}에 연결할 수 없습니다.\n\n인터넷 연결이나 서버 주소를 확인하세요 (TradeBot 메뉴 → 서버 변경)."),
        ["retry"] = ("Try again", "다시 시도"),
    };

    public static string Get(string key, params object[] args)
    {
        var (en, ko) = T[key];
        var s = Lang == "ko" ? ko : en;
        return args.Length > 0 ? string.Format(s, args) : s;
    }
}
