// English / 한국어 for the dashboard.
// The page is written in English. In Korean mode this file translates what's on screen as it
// appears (labels, buttons, messages), using the exact-text table and patterns below.
// Text that comes from the bot itself (trade reasons, Claude's answers, server notes) stays English.
// Switching language reloads the page. The choice is stored per device; the Windows app keeps it too.
(function () {
  const KEY = 'tb_lang';
  const desktop = window.TradeBotDesktop;
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  const lang = (saved === 'ko' || saved === 'en') ? saved
    : (desktop && (desktop.lang === 'ko' || desktop.lang === 'en')) ? desktop.lang
    : (/^ko\b/i.test(navigator.language || '') ? 'ko' : 'en');
  document.documentElement.lang = lang;
  if (desktop && desktop.lang !== lang && desktop.setLanguage) desktop.setLanguage(lang);

  function setLang(l) {
    try { localStorage.setItem(KEY, l); } catch (e) {}
    if (desktop && desktop.setLanguage) desktop.setLanguage(l);
    location.reload();
  }
  window.I18N = {lang, set: setLang, toggle: () => setLang(lang === 'ko' ? 'en' : 'ko')};

  // Paragraphs whose word order changes in Korean: whole HTML, by data-i18n key.
  const HTML = {
    kill_help: '모든 보유 종목을 시장가로 매도하고 봇을 일시정지합니다. 확인하려면 <b>SELL ALL</b>을 입력하세요.',
    reset_help: '모의투자 계좌를 처음부터 다시 시작합니다. 브로커에서는 아무것도 청산하지 않고, 모의 포지션과 거래 기록만 지우고 현금을 초기화합니다. 거래소를 바꾼 뒤에 유용합니다. 확인하려면 <b>RESET</b>을 입력하세요.',
    et_steps: '1. <a id="etLink" href="#" target="_blank" rel="noopener noreferrer" style="color:var(--acc);font-weight:600">E*TRADE 로그인 페이지 열기</a> → 로그인한 뒤 <b>Accept</b>를 누르세요.<br>2. E*TRADE가 짧은 코드를 보여 줍니다. 코드를 복사해서 여기로 돌아와 아래에 붙여 넣으세요.',
  };

  const KO = {
    // sign-in
    'Sign in to this device.': '이 기기에서 로그인하세요.', 'Dashboard password': '대시보드 비밀번호',
    '6-digit code from your authenticator app': '인증 앱의 6자리 코드', 'Sign in': '로그인',
    'Please sign in.': '로그인해 주세요.', 'Sign-in failed': '로그인 실패',
    // header / overview
    'PAPER': '모의투자', 'PAPER · DEMO DATA': '모의투자 · 데모 데이터', 'LIVE': '실거래',
    'Equity': '평가금액', 'Today': '오늘', 'Total': '누적', 'From peak': '고점 대비', 'Cash': '현금',
    'Open risk': '보유 위험', 'In USD': '달러 비중', 'FX effect': '환율 효과', 'not enough data yet': '아직 데이터가 부족합니다',
    'never': '없음', 'Controls': '제어', 'Pause': '일시정지', 'Resume': '재개', 'Check now': '지금 확인',
    'Kill switch — sell everything': '긴급 정지 — 전부 매도', 'Confirm': '확인', 'No positions.': '보유 종목 없음.',
    'Claude review on': 'Claude 검토 켜짐', 'AI key missing': 'AI 키 없음', 'AI review off': 'AI 검토 꺼짐',
    'Market conditions': '시장 상황', 'Open positions': '보유 종목', 'Long-term holdings': '장기 보유', 'Watchlist': '관심 종목',
    'No open positions.': '보유 종목이 없습니다.', 'market filter off': '시장 필터 꺼짐', 'off': '꺼짐', 'inverse': '인버스',
    'passes test': '검증 통과', 'fails test': '검증 실패', 'market open': '장중', 'market closed': '장 마감',
    'VIX (US fear gauge)': 'VIX (미국 공포지수)', 'Fed / CPI / jobs days': '연준 / CPI / 고용지표 발표일',
    'Bitcoin ETF flows': '비트코인 ETF 자금 흐름', 'Crypto funding rate': '암호화폐 펀딩비', 'Coinbase premium': '코인베이스 프리미엄',
    'Upbit premium': '업비트 프리미엄', 'Crypto Fear & Greed': '암호화폐 공포·탐욕 지수',
    'Market-condition filters are off.': '시장 상황 필터가 꺼져 있습니다.', 'weekend: crypto size reduced': '주말: 암호화폐 매수 규모 축소',
    'Core': '코어', 'DCA': '적립식', 'Grid': '그리드', 'stopped': '중지됨', 'first check at the next US market open': '다음 미국 장 개장 때 첫 점검',
    'US': '미국', 'day': '일봉', 'paper': '모의', 'live': '실거래',
    '🔑 E*TRADE login needed today — stock trades are paused (Settings → E*TRADE)': '🔑 오늘 E*TRADE 로그인이 필요합니다 — 주식 매매가 일시정지되었습니다 (설정 → E*TRADE)',
    // journal / signals
    'Trade journal': '매매 일지', 'tap a trade for its chart': '거래를 누르면 차트가 보입니다', 'All orders': '전체 주문',
    'No closed trades yet.': '아직 청산된 거래가 없습니다.', 'No orders yet.': '아직 주문이 없습니다.', 'loading…': '불러오는 중…',
    'entry is older than the loaded candles': '진입 시점이 불러온 캔들보다 오래되었습니다', 'buy': '매수', 'sell': '매도',
    'BUY': '매수', 'SELL': '매도', 'Signals & decisions': '신호와 결정',
    'No signals yet. Rules only fire on real setups — this can take hours or days.': '아직 신호가 없습니다. 규칙은 실제 조건이 맞을 때만 작동하며, 몇 시간에서 며칠이 걸릴 수 있습니다.',
    // insights
    'Ask Claude about your bot': '봇에 대해 Claude에게 질문하기',
    "e.g. Why did you buy NVDA? What's my worst symbol this month?": '예: 왜 NVDA를 샀나요? 이번 달 가장 나쁜 종목은?',
    'Ask': '질문', 'Thinking…': '생각 중…', "Claude's weekly review": 'Claude 주간 리뷰', 'Write one now': '지금 작성',
    'Claude is writing your review…': 'Claude가 리뷰를 작성하고 있습니다…',
    'The first review arrives Sunday at 20:00 KST (needs ANTHROPIC_API_KEY).': '첫 리뷰는 일요일 20:00(한국 시간)에 도착합니다 (ANTHROPIC_API_KEY 필요).',
    'Worst-case outlook': '최악의 경우 전망', 'Side-by-side paper accounts': '비교용 모의 계좌', 'swing-trade P&L': '스윙 매매 손익',
    'Are the filters earning their keep?': '필터가 제 역할을 하고 있나요?',
    'Every blocked setup is followed as if it had been taken. Results in R (1R = the amount a trade risks).': '차단된 모든 매매를 실제로 했다고 가정하고 추적합니다. 결과는 R 단위입니다 (1R = 한 거래가 감수하는 위험 금액).',
    'Execution quality': '체결 품질', 'Monthly strategy re-test': '월간 전략 재검증', 'Run now': '지금 실행',
    'Result (unlucky / typical)': '결과 (불운 / 보통)', 'Worst drop (typical)': '최대 하락 (보통)', 'Worst drop (1 in 20)': '최대 하락 (20번 중 1번)',
    'Losing streak (unlucky)': '연속 손실 (불운)', 'Chance of ending down': '손실로 끝날 확률', 'error': '오류',
    'Avg slippage (last 50)': '평균 슬리피지 (최근 50건)', 'Recent profit factor': '최근 손익비(PF)', '— (needs 20 trades)': '— (거래 20건 필요)',
    'Drawdown from peak': '고점 대비 하락', 'Real-time stops': '실시간 손절', 'Last backup': '마지막 백업',
    'not yet (03:00 KST nightly)': '아직 없음 (매일 03:00 KST)', 'on server only': '서버에만 보관', 'Guardian (2nd machine)': '가디언 (보조 기기)',
    'not set up': '설정 안 됨', 'Position check': '포지션 점검', 'not run yet': '아직 실행 안 됨', 'live mode only': '실거래 모드 전용',
    'PASS': '통과', 'FAIL': '실패', 'not tested yet': '아직 검증 안 됨',
    'Re-test started — results arrive here and as an alert (can take a few minutes).': '재검증을 시작했습니다 — 결과는 여기와 알림으로 도착합니다 (몇 분 걸릴 수 있음).',
    'A re-test is already running.': '재검증이 이미 실행 중입니다.',
    // settings: risk
    'Risk limits': '위험 한도', 'saved': '저장됨', 'Market-regime filter': '시장 추세 필터', 'Claude reviews buys': 'Claude가 매수 검토',
    'Market-condition filters (VIX, Fed days, ETF flows…)': '시장 상황 필터 (VIX, 연준 발표일, ETF 자금 흐름…)',
    'Only buy the top-ranked symbols': '상위 순위 종목만 매수', 'Save risk settings': '위험 설정 저장',
    'Max per position': '종목당 최대', '% of equity': '평가금액 대비 %', 'Risk per trade': '거래당 위험', '% lost if the stop hits': '손절 시 손실 %',
    'Max open positions': '최대 보유 종목 수', 'Daily loss stop': '일일 손실 한도', '% — no new buys after': '% — 넘으면 신규 매수 중단',
    'Max buys per day': '하루 최대 매수 횟수', 'Initial stop': '초기 손절', '× ATR below entry': '× ATR (진입가 아래)',
    'Trailing stop': '추적 손절', '× ATR below high (0 = off)': '× ATR (고점 아래, 0 = 끔)', 'Break-even at': '본전 손절 전환',
    '+R (0 = off)': '+R (0 = 끔)', 'Take-profit': '익절', '× ATR (0 = none)': '× ATR (0 = 없음)', 'Total risk cap': '총 위험 한도',
    '% lost if every stop hit (0 = off)': '모든 손절 시 손실 % (0 = 끔)', 'Weekend crypto size': '주말 암호화폐 규모',
    '× normal, Sat–Mon 09:00 KST': '× 평소, 토–월 09:00 KST', 'Partial profit at': '부분 익절 시점', '…selling': '…매도 비율',
    '% of the position': '포지션의 %', 'Add to winners at': '수익 종목 추가 매수 시점', '+R, stop at break-even (0 = off)': '+R, 손절가가 본전일 때 (0 = 끔)',
    '…adding': '…추가 비율', '% of the original size': '처음 규모의 %',
    // settings: watchlist
    'Add a symbol': '종목 추가', 'Symbol (e.g. SOLUSDT, 000660, MSFT)': '종목 코드 (예: BTC-USD, 000660, MSFT)',
    'Coinbase (crypto, USD — e.g. BTC-USD)': '코인베이스 (암호화폐, USD — 예: BTC-USD)', 'E*TRADE (US stock)': 'E*TRADE (미국 주식)',
    'Binance (crypto, USDT)': '바이낸스 (암호화폐, USDT)', 'Upbit (crypto, KRW)': '업비트 (암호화폐, KRW)', 'KRX (Korean stock)': 'KRX (한국 주식)',
    'US stock (KIS)': '미국 주식 (한국투자증권)', 'auto (switches trend/dip by market type)': 'auto (시장 상황에 따라 추세/눌림 매매 전환)',
    '60m (crypto only)': '60분 (암호화폐만)', '240m (crypto only)': '240분 (암호화폐만)',
    'Inverse ETF (only bought when the market is falling)': '인버스 ETF (시장 하락 시에만 매수)', 'Add': '추가',
    'default settings': '기본 설정', 'position open': '보유 중', 'remove': '삭제',
    // settings: alerts, tax, backups, devices
    'Alerts & checks': '알림 및 점검', 'Send test alert': '테스트 알림 보내기', 'Check positions vs broker': '브로커와 포지션 대조',
    'Alert channels': '알림 채널', 'none set up': '설정 안 됨', 'Two-step login': '2단계 로그인', 'on': '켜짐', 'OFF': '꺼짐',
    'Positions match the broker ✓': '브로커와 포지션이 일치합니다 ✓', '2-step on': '2단계 켜짐', '2-step off': '2단계 꺼짐',
    'Tax export': '세금 자료 내보내기',
    'Closed trades with cost basis and gains in KRW and USD (exchange rate on each trade date). Have a tax professional review it.': '청산된 거래의 취득가와 손익을 원화와 달러로 정리합니다 (거래일 환율 기준). 세무 전문가의 검토를 받으세요.',
    'Download CSV': 'CSV 다운로드', 'All years': '전체 연도', 'Open positions at a loss': '손실 중인 보유 종목',
    '(could offset gains if sold before Dec 31):': '(12월 31일 전에 매도하면 이익과 상계할 수 있음):',
    'No open positions at a loss.': '손실 중인 보유 종목이 없습니다.',
    'Backups': '백업', 'Nightly at 03:00 KST (last 14 kept; sent to Telegram if set up).': '매일 밤 03:00 KST (최근 14개 보관, 설정 시 텔레그램으로 전송).',
    'Back up now': '지금 백업', 'kept on the server': '서버에 보관',
    'Signed-in devices': '로그인된 기기', 'this device': '이 기기', 'Sign out': '로그아웃',
    'Sign out all other devices': '다른 모든 기기 로그아웃', 'Sign out this device': '이 기기에서 로그아웃',
    // apps
    'Android app': '안드로이드 앱', 'Server': '서버', 'Fingerprint / PIN lock': '지문 / PIN 잠금',
    'Asks for your fingerprint or screen lock each time the app opens.': '앱을 열 때마다 지문이나 화면 잠금을 요청합니다.',
    'App version': '앱 버전', 'Updates download from your bot server and install by themselves when you leave the app.': '업데이트는 봇 서버에서 내려받아 앱을 나갈 때 자동으로 설치됩니다.',
    'Check for updates': '업데이트 확인', 'Change server': '서버 변경', 'On — turn off': '켜짐 — 끄기', 'Off — turn on': '꺼짐 — 켜기',
    'Windows app': '윈도우 앱', 'Language': '언어',
    'Install TradeBot on this PC: it opens your dashboard in its own window, and updates itself from your bot server.': '이 PC에 TradeBot을 설치하세요. 대시보드가 별도 창으로 열리고, 봇 서버에서 자동으로 업데이트됩니다.',
    'Download for Windows': '윈도우용 다운로드',
    'Updates download from your bot server; the app asks before installing one.': '업데이트는 봇 서버에서 내려받으며, 설치 전에 앱이 먼저 묻습니다.',
    'Uninstall it any time from Windows Settings → Apps → Installed apps.': '언제든지 Windows 설정 → 앱 → 설치된 앱에서 제거할 수 있습니다.',
    // E*TRADE
    'E*TRADE needs you to log in once a day (the connection ends every night at midnight New York time, 2 PM in Korea). Paper trading doesn\'t need it: it uses free delayed prices.': 'E*TRADE는 하루에 한 번 로그인이 필요합니다 (연결은 매일 밤 뉴욕 시간 자정, 한국 시간 오후 2시에 끊깁니다). 모의투자에는 필요 없습니다: 무료 지연 시세를 사용합니다.',
    'E*TRADE symbols trade on paper with free delayed prices. To use your real account, the E*TRADE keys have to be added to the server first.': 'E*TRADE 종목은 무료 지연 시세로 모의투자합니다. 실제 계좌를 쓰려면 먼저 서버에 E*TRADE 키를 추가해야 합니다.',
    'Log in to E*TRADE': 'E*TRADE 로그인', 'Disconnect': '연결 해제', 'Verification code': '인증 코드', 'Connect': '연결',
    'connected': '연결됨', 'connected (sandbox)': '연결됨 (샌드박스)', 'not logged in today': '오늘 로그인 안 됨', 'Disconnected.': '연결이 해제되었습니다.',
    // paper account, nav
    'Paper account': '모의투자 계좌', 'Start paper account over': '모의투자 계좌 초기화', 'Done — fresh paper account.': '완료 — 새 모의 계좌가 준비되었습니다.',
    // labels the bot sends (filter names, account names, outcomes)
    'Claude vetoes': 'Claude 거부', 'Market-regime blocks': '시장 추세 차단', 'Strategy filters': '전략 필터',
    'VIX (fear gauge)': 'VIX (공포지수)', 'Bitcoin ETF outflows': '비트코인 ETF 자금 유출', 'Crowded funding rates': '과열된 펀딩비',
    'Momentum ranking': '모멘텀 순위', 'Extreme greed (crypto)': '극단적 탐욕 (암호화폐)',
    'Foreign/institution selling (KRX)': '외국인·기관 매도 (KRX)', 'US earnings dates': '미국 실적 발표일',
    'no finished examples yet': '아직 완료된 사례 없음', 'Main bot': '메인 봇', 'paper — your real settings': '모의 — 실제 설정',
    'live — your real settings': '실거래 — 실제 설정', 'filtered': '필터로 제외', 'approved': '승인됨',
    'Updated to the latest version': '최신 버전으로 업데이트되었습니다',
    'Updates': '업데이트', 'Running now:': '현재 실행 중:', 'Open preview': '미리보기 열기', 'Approve — put it live': '승인 — 실제 봇에 적용',
    'Undo last update': '마지막 업데이트 되돌리기', 'Goes back to:': '되돌아갈 버전:',
    'Nothing waiting: your bot has the newest tested version.': '대기 중인 변경 없음: 봇이 테스트를 통과한 최신 버전입니다.',
    'The preview is a test copy with fake prices and its own empty account. Log in there with your normal password.': '미리보기는 가짜 시세와 별도의 빈 계좌를 쓰는 테스트용 사본입니다. 평소 비밀번호로 로그인하세요.',
    'Going back to the previous version… Your bot restarts in about a minute.': '이전 버전으로 되돌리는 중… 봇이 약 1분 후 다시 시작됩니다.',
    'Installing the approved update… Your bot restarts in about a minute.': '승인한 업데이트를 설치하는 중… 봇이 약 1분 후 다시 시작됩니다.',
    'Put the preview version on your real bot? It restarts in about a minute.': '미리보기 버전을 실제 봇에 적용할까요? 봇이 약 1분 후 다시 시작됩니다.',
    'Go back to the previous version of your bot? It restarts in about a minute.': '봇을 이전 버전으로 되돌릴까요? 봇이 약 1분 후 다시 시작됩니다.',
    'PREVIEW — a test copy with fake prices. Nothing here affects your real bot.': '미리보기 — 가짜 시세를 쓰는 테스트용 사본입니다. 여기서 하는 일은 실제 봇에 영향을 주지 않습니다.',
    'an update is already in progress': '이미 업데이트가 진행 중입니다', 'nothing to undo': '되돌릴 업데이트가 없습니다',
    // "Is everything OK?" card
    'Everything is OK': '모두 정상입니다', 'Needs your attention': '확인이 필요합니다', 'Something is wrong': '문제가 있습니다',
    'Running': '실행 중', 'Paused': '일시정지됨', 'not checked yet': '아직 확인 전', 'Nothing needs your attention.': '확인할 일이 없습니다.',
    'Fix': '해결', 'Set up': '설정',
    "The bot hasn't checked the markets for a while": '봇이 한동안 시장을 확인하지 않았습니다',
    "The bot hasn't checked the markets yet": '봇이 아직 시장을 확인하지 않았습니다',
    "Kill switch was used: the bot is paused. Press Resume when you're ready": '긴급 정지가 사용되어 봇이 일시정지되었습니다. 준비되면 재개를 누르세요',
    'Paused: no new trades until you press Resume': '일시정지됨: 재개를 누르기 전까지 새 거래를 하지 않습니다',
    'Log in to E*TRADE today': '오늘 E*TRADE에 로그인하세요',
    'Claude review is on, but no Anthropic key is saved on the server': 'Claude 검토가 켜져 있지만 서버에 Anthropic 키가 저장되어 있지 않습니다',
    'Korean stock symbols are waiting for KIS keys': '한국 주식 종목은 KIS 키를 기다리는 중입니다',
    'No alerts set up: you only hear about problems when you open the app': '알림이 설정되지 않았습니다: 앱을 열 때만 문제를 알 수 있습니다',
    '2-step login is off': '2단계 로그인이 꺼져 있습니다',
    // Settings sections
    'Trading': '매매', 'Risk limits, filters, watchlist': '위험 한도, 필터, 관심 종목',
    'Alerts & safety': '알림 및 안전', 'Alerts, broker check, backups': '알림, 브로커 대조, 백업',
    'Brokers & paper account': '브로커 및 모의투자 계좌', 'E*TRADE daily login, start the paper account over': 'E*TRADE 일일 로그인, 모의투자 계좌 초기화',
    'Apps & language': '앱 및 언어', 'Language, Windows app, Android app': '언어, 윈도우 앱, 안드로이드 앱',
    'Security & devices': '보안 및 기기', 'Signed-in devices, 2-step login': '로그인된 기기, 2단계 로그인',
    'Tax': '세금', 'Export closed trades for your tax return': '세금 신고용으로 청산된 거래 내보내기',
    'Overview': '개요', 'Journal': '일지', 'Signals': '신호', 'Insights': '분석', 'Settings': '설정',
  };

  const STOP = {'🔒 trailing stop': '🔒 추적 손절', '↑ stop': '↑ 손절', 'stop': '손절'};
  const PATTERNS = [
    [/^checked in (.+)$/, m => tr(m[1]) + ' 확인됨'],
    [/^checked (.+)$/, m => tr(m[1]) + ' 확인'],
    [/^(\d+)s ago$/, m => m[1] + '초 전'],
    [/^(\d+)m ago$/, m => m[1] + '분 전'],
    [/^LIVE · (.+) cap$/, m => '실거래 · 한도 ' + m[1]],
    [/^(🔒 trailing stop|↑ stop|stop) (.+)$/, m => STOP[m[1]] + ' ' + m[2]],
    [/^target (.+)$/, m => '목표 ' + m[1]],
    [/^high (.+)$/, m => '고점 ' + m[1]],
    [/^Needs at least 10 closed trades \(have (\d+)\)\. Until then:$/, m => `청산 거래가 최소 10건 필요합니다 (현재 ${m[1]}건). 그 전에는:`],
    [/^([\d,]+) random re-orderings of your (\d+) trades\.$/, m => `거래 ${m[2]}건의 순서를 무작위로 ${m[1]}번 바꿔 본 결과입니다.`],
    [/^Chance of a (.+) drop$/, m => m[1] + ' 하락 확률'],
    [/^(\d+) in a row$/, m => m[1] + '연속'],
    [/^(\d+) finished$/, m => `완료 ${m[1]}건`],
    [/^(\d+) still open$/, m => `진행 중 ${m[1]}건`],
    [/^would-be win rate (.+)$/, m => '가상 승률 ' + m[1]],
    [/^avg (.+)$/, m => '평균 ' + m[1]],
    [/^(\d+) closed trades$/, m => `청산 거래 ${m[1]}건`],
    [/^(\d+) closed$/, m => `청산 ${m[1]}건`],
    [/^win (.+)$/, m => '승률 ' + m[1]],
    [/^max DD (.+)$/, m => '최대 낙폭 ' + m[1]],
    [/^(\d+) open$/, m => `보유 ${m[1]}건`],
    [/^(\d+) trades$/, m => `거래 ${m[1]}건`],
    [/^(.+): unseen (.+) vs hold (.+)$/, m => `${m[1]}: 검증 구간 ${m[2]} vs 보유 ${m[3]}`],
    [/^suggested: (.+)$/, m => '추천: ' + m[1]],
    [/^params (.+)$/, m => '설정값 ' + m[1]],
    [/^last used (.+)$/, m => '마지막 사용 ' + m[1]],
    [/^Realized in (\d+):$/, m => m[1] + '년 실현 손익:'],
    [/^(.+) days held$/, m => m[1] + '일 보유'],
    [/^In: (.*)$/, m => '진입: ' + m[1]],
    [/^Out: (.*)$/, m => '청산: ' + m[1]],
    [/^slip (.+)$/, m => '슬리피지 ' + m[1]],
    [/^OK (.+)$/, m => '정상 ' + m[1]],
    [/^⚠ (\d+) problem\(s\)$/, m => `⚠ 문제 ${m[1]}건`],
    [/^Sent via (.+)$/, m => m[1] + '(으)로 보냄'],
    [/^Good until (.+)$/, m => m[1] + '까지 유효'],
    [/^Remove (.+) from the watchlist\?$/, m => `관심 종목에서 ${m[1]}을(를) 삭제할까요?`],
    [/^(\d+) step\(s\) filled$/, m => m[1] + '단계 체결'],
    [/^Version (.+)$/, m => '버전 ' + m[1]],
    [/^no event today$/, () => '오늘 일정 없음'],
    [/^today (\d+) buys?, (\d+) sells?$/, m => `오늘 매수 ${m[1]}건, 매도 ${m[2]}건`],
    [/^(\d+) open positions?$/, m => `보유 종목 ${m[1]}개`],
    [/^(\d+) suggestions?$/, m => `제안 ${m[1]}개`],
    [/^The last check hit a problem: (.+)$/, m => '마지막 확인 중 문제 발생: ' + m[1]],
    [/^Broker check found (\d+) mismatch\(es\) with your holdings$/, m => `브로커 대조에서 보유 내역 불일치 ${m[1]}건 발견`],
    [/^Daily loss limit reached \((.+)\): no new buys today$/, m => `일일 손실 한도 도달 (${m[1]}): 오늘은 새로 매수하지 않습니다`],
    [/^Daily buy limit reached \((\d+)\): no new buys today$/, m => `일일 매수 한도 도달 (${m[1]}건): 오늘은 새로 매수하지 않습니다`],
    [/^(\d+) update\(s\) waiting for your approval$/, m => `승인을 기다리는 업데이트 ${m[1]}건`],
    [/^Last backup was (\d+) days ago$/, m => `마지막 백업이 ${m[1]}일 전입니다`],
    [/^(\d+) changes? waiting in preview:$/, m => `미리보기에서 대기 중인 변경 ${m[1]}건:`],
    [/^next: (.+) on (\d{4}-\d\d-\d\d)$/, m => `다음: ${m[2]} ${m[1]}`],
    [/^funding (.+)$/, m => '펀딩비 ' + m[1]],
    [/^Core \((\d+)% of account\): holding$/, m => `코어 (계좌의 ${m[1]}%): 보유 중`],
    [/^since check on (\d{4}-\d\d-\d\d)$/, m => `${m[1]} 점검 이후`],
    [/^DCA (\S+): (.+) every day \(more on dips\)$/, m => `적립식 ${m[1]}: 매일 ${m[2]} (하락 시 더 많이)`],
    [/^last (\d{4}-\d\d-\d\d)$/, m => '최근 ' + m[1]],
    [/^too early to judge \((\d+) finished\)$/, m => `아직 판단하기 이른 단계 (완료 ${m[1]}건)`],
    [/^helping: blocked trades would have lost (.+) in total$/, m => `도움이 됨: 차단된 거래들은 총 ${m[1]} 손실을 냈을 것`],
    [/^costing you: blocked trades would have made (.+) in total$/, m => `손해를 봄: 차단된 거래들은 총 ${m[1]} 이익을 냈을 것`],
  ];

  function tr(t) {
    if (Object.prototype.hasOwnProperty.call(KO, t)) return KO[t];
    for (const [re, fn] of PATTERNS) { const m = t.match(re); if (m) return fn(m); }
    if (t.endsWith(' ·')) return tr(t.slice(0, -2)) + ' ·';
    if (t.includes(' · ')) {
      const parts = t.split(' · ');
      const out = parts.map(p => { const q = p.trim(); return q ? p.replace(q, tr(q)) : p; });
      return out.join(' · ');
    }
    return t;
  }
  window.I18N.t = s => lang === 'ko' ? tr(s) : s;
  if (lang !== 'ko') return;

  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'INPUT', 'CODE']);
  function textNode(n) {
    const s = n.data, t = s.trim();
    if (!t || !/[A-Za-z]/.test(t)) return;
    const out = tr(t);
    if (out !== t) n.data = s.replace(t, out);
  }
  function attrs(el) {
    for (const a of ['placeholder', 'title', 'aria-label']) {
      const v = el.getAttribute && el.getAttribute(a);
      if (v) { const o = tr(v.trim()); if (o !== v.trim()) el.setAttribute(a, o); }
    }
  }
  function walk(root) {
    if (root.nodeType === 3) {
      const p = root.parentElement;
      if (p && !SKIP.has(p.tagName) && !p.closest('[data-notr]')) textNode(root);
      return;
    }
    if (root.nodeType !== 1 || SKIP.has(root.tagName) || root.closest('[data-notr]')) { if (root.nodeType === 1) attrs(root); return; }
    if (root.dataset && root.dataset.i18n && HTML[root.dataset.i18n] && !root.dataset.done) {
      root.innerHTML = HTML[root.dataset.i18n]; root.dataset.done = '1';
    }
    attrs(root);
    root.querySelectorAll('[placeholder],[title],[aria-label]').forEach(attrs);
    root.querySelectorAll('[data-i18n]').forEach(el => { if (HTML[el.dataset.i18n] && !el.dataset.done) { el.innerHTML = HTML[el.dataset.i18n]; el.dataset.done = '1'; } });
    const it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: n => (n.parentElement && (SKIP.has(n.parentElement.tagName) || n.parentElement.closest('[data-notr]')))
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
    const nodes = []; while (it.nextNode()) nodes.push(it.currentNode);
    nodes.forEach(textNode);
  }
  const origConfirm = window.confirm.bind(window);
  window.confirm = msg => origConfirm(tr(String(msg)));
  const start = () => {
    walk(document.body);
    new MutationObserver(muts => muts.forEach(m => {
      if (m.type === 'characterData') walk(m.target);
      else m.addedNodes.forEach(walk);
    })).observe(document.body, {childList: true, subtree: true, characterData: true});
  };
  if (document.body) start(); else document.addEventListener('DOMContentLoaded', start);
})();
