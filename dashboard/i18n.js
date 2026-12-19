// English / 한국어 for the dashboard.
// The page is written in English. In Korean mode this file translates what's on screen as it
// appears (labels, buttons, messages), using the exact-text table and patterns below.
// Messages the bot writes itself (signal and trade reasons, market readings) are translated by the patterns too; Claude answers in Korean when asked from Korean mode.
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
    // scoreboard
    'Your bot is worth': '봇 평가금액', 'In won': '원화', 'sold up': '이익 매도', 'sold down': '손실 매도', 'now': '지금',
    'Win rate,': '승률,', 'the honest way': '정직하게 보기', 'Profit after fees': '수수료 뒤 수익', 'Fees paid': '낸 수수료',
    'Avg win / avg loss': '평균 이익 / 평균 손실', 'Per trade': '거래당', 'Last closed trades, after fees': '최근 청산 거래 (수수료 뒤)',
    'since the start': '시작 이후', 'in the last 24 hours': '최근 24시간', 'in the last 7 days': '최근 7일', 'in the last 30 days': '최근 30일',
    'average profit per trade, after fees': '수수료 뒤 거래당 평균 수익', 'The chart fills in as the bot runs': '봇이 돌아가면 차트가 채워집니다',
    'Equity': '평가금액', 'Today': '오늘', 'Total': '누적', 'From peak': '고점 대비', 'Cash': '현금',
    'Open risk': '보유 위험', 'In USD': '달러 비중', 'FX effect': '환율 효과', 'not enough data yet': '아직 데이터가 부족합니다',
    'Claude cost vs profit': 'Claude 비용 대비 수익', 'in US dollars': '미국 달러 기준',
    'Put on API key': 'API 키 충전액', 'Claude used': 'Claude 사용액', 'Left': '남은 금액',
    'Account started': '시작 금액', 'Now worth': '현재 가치', 'Profit / loss': '손익',
    'Total profit after paying for Claude': 'Claude 비용을 뺀 총 수익',
    'The bot is earning more than Claude costs.': '봇이 Claude 비용보다 더 많이 벌고 있습니다.',
    'So far Claude costs more than the bot has made.': '지금까지는 Claude 비용이 봇의 수익보다 많습니다.',
    'Even so far.': '지금까지는 본전입니다.',
    'Added money to the API key? Record it here': 'API 키에 돈을 충전했나요? 여기에 기록하세요',
    '$ amount': '$ 금액', 'Add': '추가', 'Enter the amount you added, in dollars.': '충전한 금액을 달러로 입력하세요.',
    "Claude's cost is worked out from Anthropic's prices for every call. Check the real balance now and then at console.anthropic.com → Billing.": 'Claude 비용은 호출할 때마다 Anthropic 가격표로 계산한 추정치입니다. 실제 잔액은 가끔 console.anthropic.com → Billing에서 확인하세요.',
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
    'Sandbox key: E*TRADE only sends sample prices, so the bot keeps using Yahoo prices.': '샌드박스 키: E*TRADE는 샘플 시세만 보내므로 봇은 계속 Yahoo 시세를 사용합니다.',
    'E*TRADE is sending delayed prices, so the bot uses Yahoo prices instead. To get real-time prices, sign the market data agreement in your E*TRADE account.': 'E*TRADE가 지연 시세를 보내고 있어 봇은 대신 Yahoo 시세를 사용합니다. 실시간 시세를 받으려면 E*TRADE 계정에서 시장 데이터 약관에 서명하세요.',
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
    "Kill switch was used: Auto trade is off. Turn it back on when you're ready": '긴급 정지가 사용되어 자동매매가 꺼졌습니다. 준비되면 다시 켜세요',
    "Auto trade is off: the bot won't open new trades until you turn it on": '자동매매 꺼짐: 다시 켜기 전까지 봇이 새 거래를 시작하지 않습니다',
    'Auto trade': '자동매매', 'Auto trade on': '자동매매 켜짐', 'Auto trade off': '자동매매 꺼짐', 'Auto trade is off': '자동매매 꺼짐',
    'Not opening new trades. Coins you already hold keep their stop-loss and take-profit, so the bot can still sell them. Your own Trade-tab buys and sells still work.':
      '새 거래를 시작하지 않습니다. 이미 보유한 코인은 손절·익절이 그대로 유지되어 봇이 매도할 수 있습니다. 거래 탭에서 직접 하는 매수·매도는 계속 됩니다.',
    'The kill switch sold everything. Turn this on to trade again.': '긴급 정지로 모두 매도했습니다. 다시 거래하려면 켜세요.',
    'Turn Auto trade on (Overview or Trade tab) to trade again.': '다시 거래하려면 자동매매를 켜세요 (개요 또는 거래 탭).',
    'The kill switch was used. Turn Auto trade back on to trade again.': '긴급 정지가 사용되었습니다. 다시 거래하려면 자동매매를 켜세요.',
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
    // plain language: strategies, timeframes, explanations
    'Trend following': '추세 추종', 'Breakout': '돌파', 'Buy the dip': '눌림목 매수', 'Auto (trend or dip)': '자동 (추세 또는 눌림목)', 'Slow trend confluence': '느린 추세 합의', '60-second check': '60초 점검',
    'daily': '일봉', 'hourly': '1시간봉', '4-hourly': '4시간봉', '1-minute': '1분봉',
    'Trend following (rides uptrends)': '추세 추종 (상승 추세를 따라감)', 'Breakout (quick trades on sudden jumps)': '돌파 (급등 시 짧은 매매)',
    'Buy the dip (buys short drops, sells the bounce)': '눌림목 매수 (짧은 하락에 사서 반등에 팖)', 'Auto (picks trend or dip by itself)': '자동 (추세/눌림목을 스스로 선택)', 'Slow trend confluence (few trades, built for high fees)': '느린 추세 합의 (매매 적음, 높은 수수료에 맞춤)', '60-second check (1-minute candles, crypto only)': '60초 점검 (1분봉, 암호화폐만)', 'Change strategy': '전략 바꾸기',
    'Daily candles': '일봉', 'Hourly candles (crypto only)': '1시간봉 (암호화폐만)', '4-hourly candles (crypto only)': '4시간봉 (암호화폐만)', '1-minute candles (crypto only)': '1분봉 (암호화폐만)',
    'Buys when a price is rising steadily and has just paused, and sells when the rise ends. Rides uptrends; sits out choppy markets.': '가격이 꾸준히 오르다 잠시 쉬었을 때 사고, 상승이 끝나면 팝니다. 상승 추세를 따라가고, 방향 없는 장에서는 쉽니다.',
    'Buys when the price suddenly jumps past its usual daily range on strong volume, and sells at the start of the next candle. Short, quick trades.': '거래량이 많은 가운데 가격이 평소 하루 변동폭을 갑자기 넘어서면 사고, 다음 봉이 시작될 때 팝니다. 짧고 빠른 매매입니다.',
    'Buys a sharp short drop while the longer trend is still up, and sells on the bounce. Works best in sideways markets.': '긴 추세는 아직 상승인데 짧게 급락했을 때 사고, 반등하면 팝니다. 횡보장에서 가장 잘 맞습니다.',
    'Looks at every 1-minute candle: buys the minute the price breaks its 24-hour high while the last few hours are rising, and sells at +6%, at the stop (about 4% down, then trailing) or after 3 days. No Claude review and no 50-day market check. In tests it lost money after Coinbase fees, so keep it on paper.':
      '1분봉마다 확인합니다: 최근 몇 시간이 오르는 중에 가격이 24시간 최고가를 넘는 순간 사고, +6%나 손절가(약 4% 아래, 이후 추적)에서 또는 3일 뒤에 팝니다. Claude 검토와 50일 시장 점검은 하지 않습니다. 테스트에서 Coinbase 수수료를 빼면 손실이었으니 모의투자로만 쓰세요.',
    'Buys only when five trend signals agree and the price breaks its 1-week high, then holds for days or weeks. Few trades, so fees and Claude reviews stay low.': '다섯 가지 추세 신호가 모두 맞고 가격이 1주일 최고가를 넘을 때만 사서 며칠~몇 주 보유합니다. 매매가 적어 수수료와 Claude 검토 비용이 적습니다.',
    'Picks for itself: Trend following when the market is trending, Buy the dip when it is moving sideways.': '스스로 고릅니다: 추세가 있을 때는 추세 추종, 횡보할 때는 눌림목 매수.',
    'How far your account is below the highest value it has reached.': '계좌가 지금까지의 최고치보다 얼마나 낮은지입니다.',
    'How much you would lose in total if every open position hit its stop-loss at the same time.': '보유 중인 모든 종목이 동시에 손절가에 닿으면 잃게 되는 총액입니다.',
    'How much of your account is in US dollars (US stocks and dollar crypto), so the won–dollar rate changes its value.': '계좌 중 달러로 된 비중(미국 주식, 달러 암호화폐)입니다. 원·달러 환율에 따라 가치가 바뀝니다.',
    'How much of your profit or loss came only from the won–dollar exchange rate moving.': '손익 중 원·달러 환율 변동만으로 생긴 부분입니다.',
    'Money won divided by money lost. Above 1 means winning overall; 1.5 or more is good.': '번 돈을 잃은 돈으로 나눈 값입니다. 1보다 크면 전체적으로 이익이고, 1.5 이상이면 좋습니다.',
    'The biggest fall from a high point to a low point along the way.': '도중에 고점에서 저점까지 가장 크게 떨어진 폭입니다.',
    'How the strategy did on recent prices it was NOT tuned on, compared with simply buying and holding the same amount.': '전략을 맞추는 데 쓰지 않은 최근 가격에서의 성과를, 같은 금액을 그냥 사서 보유한 경우와 비교한 것입니다.',
    'One bar on a price chart: the prices for one period (one hour, or one day).': '가격 차트의 막대 하나로, 한 기간(1시간 또는 하루)의 가격입니다.',
    'profit factor': '손익비', 'worst drop': '최대 낙폭', 'on new data': '새 데이터 기준',
    'TradeBot app on Android': '안드로이드 TradeBot 앱', 'Unknown device': '알 수 없는 기기', 'Android phone': '안드로이드 휴대폰', 'Windows PC': '윈도우 PC', 'Browser': '브라우저', 'TradeBot Windows app': 'TradeBot 윈도우 앱',
    // market conditions in plain words
    'The VIX measures how nervous US stock investors are. Above about 30 means fear. It affects US and Korean stock buys.': 'VIX는 미국 주식 투자자들이 얼마나 불안한지를 나타냅니다. 약 30을 넘으면 공포 상태입니다. 미국·한국 주식 매수에 적용됩니다.',
    'Stock markets are calm.': '주식 시장이 안정적입니다.', 'Stock markets are nervous: stock buys are half size.': '주식 시장이 불안합니다: 주식 매수를 절반 규모로 합니다.',
    'Stock markets are in panic: no new stock buys.': '주식 시장이 공포 상태입니다: 주식을 새로 매수하지 않습니다.',
    'Big US announcements (Fed interest-rate decisions, inflation and jobs reports) can swing every market sharply on the day.': '미국의 큰 발표(연준 금리 결정, 물가·고용 지표)는 그날 모든 시장을 크게 흔들 수 있습니다.',
    'No big US announcement today.': '오늘은 미국의 큰 발표가 없습니다.', 'Big US announcement today: no new buys until it has passed.': '오늘 미국의 큰 발표가 있습니다: 지나갈 때까지 새로 매수하지 않습니다.',
    'Money moving in or out of US Bitcoin funds. Large outflows often come before crypto prices fall.': '미국 비트코인 펀드로 들어오고 나가는 돈입니다. 큰 유출은 흔히 암호화폐 하락에 앞서 나타납니다.',
    'Money is flowing into Bitcoin funds normally.': '비트코인 펀드 자금 흐름이 정상입니다.', 'Big investors are pulling money out of Bitcoin funds: no new crypto buys.': '큰 투자자들이 비트코인 펀드에서 돈을 빼고 있습니다: 암호화폐를 새로 매수하지 않습니다.',
    'What crypto traders pay to bet on rising prices. When it is high, too many people are betting the same way and a sudden drop gets more likely.': '암호화폐 트레이더가 상승에 베팅하려고 내는 비용입니다. 높으면 너무 많은 사람이 같은 방향에 베팅한 것이라 급락 가능성이 커집니다.',
    'Crypto traders are not over-betting on a rise.': '암호화폐 트레이더들이 상승에 과하게 베팅하지 않았습니다.', 'Too many crypto traders are betting on a rise: no new crypto buys.': '너무 많은 암호화폐 트레이더가 상승에 베팅했습니다: 암호화폐를 새로 매수하지 않습니다.',
    "Compares Bitcoin's price on Coinbase (where US investors buy) with the rest of the world. A discount means US investors are selling.": '코인베이스(미국 투자자들이 사는 곳)의 비트코인 가격을 세계 가격과 비교합니다. 더 싸면 미국 투자자들이 팔고 있다는 뜻입니다.',
    'US crypto buyers look normal.': '미국 암호화폐 매수세가 정상입니다.', 'US investors are selling crypto: no new crypto buys.': '미국 투자자들이 암호화폐를 팔고 있습니다: 암호화폐를 새로 매수하지 않습니다.',
    'Compares crypto prices in Korea (Upbit) with the rest of the world. A big premium means the Korean market is overheated.': '한국(업비트)의 암호화폐 가격을 세계 가격과 비교합니다. 프리미엄이 크면 한국 시장이 과열된 것입니다.',
    'Korean crypto prices are in line with the world.': '한국 암호화폐 가격이 세계 가격과 비슷합니다.', 'Korean crypto prices are overheated: no new Upbit buys.': '한국 암호화폐 가격이 과열되었습니다: 업비트에서 새로 매수하지 않습니다.',
    "A 0–100 score of the crypto market's mood. Extreme greed often comes before a fall.": '암호화폐 시장 분위기를 0~100으로 나타낸 점수입니다. 극단적 탐욕은 흔히 하락에 앞서 나타납니다.',
    'The crypto mood is normal.': '암호화폐 시장 분위기가 정상입니다.', 'The crypto market is extremely greedy: no new crypto buys.': '암호화폐 시장이 극단적 탐욕 상태입니다: 암호화폐를 새로 매수하지 않습니다.',
    "Couldn't get this data right now, so this check is skipped.": '지금은 이 데이터를 가져올 수 없어 이 점검을 건너뜁니다.',
    'Tap a line to see what it measures.': '항목을 누르면 무엇을 측정하는지 볼 수 있습니다.', 'Reading:': '측정값:',
    'Overview': '개요', 'Journal': '일지', 'Signals': '신호', 'Insights': '분석', 'Settings': '설정',
    // strategy showdown (Lab tab)
    'Lab': '실험실', 'Replay again now': '지금 다시 돌려보기', 'with no fees': '수수료 없이', 'after Coinbase fees': '코인베이스 수수료 후',
    'after fees': '수수료 후', 'About the 90% goal': '90% 목표에 대해', '🏆 Best after fees': '🏆 수수료 후 1위',
    'the 90% goal: win 9 of 10 and make money': '90% 목표: 10번 중 9번 이기고 돈도 버는 것',
    // quick trade (Trade tab)
    'Trade': '거래', 'Buy': '매수', 'Sell': '매도', 'Market': '시장가', 'Limit': '지정가', 'Limit price': '지정가격',
    'Spend': '사용 금액', 'Max': '최대', 'PAPER MONEY': '모의 자금', 'Open orders': '미체결 주문', 'Cancel': '취소',
    'Your quick trades': '내 빠른 거래', 'Sell half': '절반 매도', 'Close all at market': '시장가로 전부 매도',
    'Stop-loss below buy': '매수가 아래 손절', 'Take-profit above buy': '매수가 위 익절',
    'fills if the price drops below this': '가격이 이 아래로 내려가면 체결', 'fills if the price rises above this': '가격이 이 위로 올라가면 체결',
    'Pick how much to sell.': '매도할 양을 고르세요.', 'Nothing yet. Pick an amount and tap Buy.': '아직 없습니다. 금액을 고르고 매수를 누르세요.',
    // trade radar
    'Radar': '레이더', 'Scanning…': '살펴보는 중…', 'every setup the rules found': '규칙이 찾은 모든 조건',
    'ready to buy': '매수 준비됨', 'getting closer': '가까워지는 중', 'blocked': '차단됨', 'holding': '보유 중',
    'Ready': '준비됨', 'Watching': '지켜보는 중', 'Blocked': '차단됨', 'Holding': '보유 중', 'Warming up': '데이터 수집 중', 'No data': '데이터 없음',
    'Buy trigger': '매수 기준가', 'Stop-loss': '손절가', 'Key level': '핵심 가격',
    'The closer a dot is to the middle, the more of its buy rules pass right now. Tap a dot for its checklist.': '점이 가운데에 가까울수록 지금 통과한 매수 규칙이 많습니다. 점을 누르면 점검표가 보입니다.',
    'Tap to see every rule for every coin.': '눌러서 코인별 모든 규칙을 확인하세요.',
    'Up over the last week': '지난 1주 상승', 'Up over the last month': '지난 1달 상승', 'Above its trend line': '추세선 위',
    'Short trend above long trend': '단기 추세가 장기 추세 위', 'More buying than selling': '매도보다 매수가 많음',
    'Breaks its 1-week high': '1주 최고가 돌파', 'Last 4 hours trending up': '최근 4시간 상승 추세', 'Not overbought': '과매수 아님',
    'In an uptrend': '상승 추세', 'Above its long-term average': '장기 평균 위', 'Trend is strong': '추세가 강함', 'Fresh trigger': '새 매수 신호',
    'Still above its long-term average': '여전히 장기 평균 위', 'Sharp short drop': '짧고 급한 하락', 'Jumps past today\'s range': '오늘 변동폭 돌파',
    'Market regime': '시장 국면', 'Market conditions': '시장 상황', 'Bot paused': '봇 일시정지',
  };

  const STOP = {'🔒 trailing stop': '🔒 추적 손절', '↑ stop': '↑ 손절', 'stop': '손절'};
  // Messages the bot writes itself (signal reasons, outcomes, exit reasons, market readings).
  // Prefixes translate the rest recursively, e.g. "skipped: blocked by risk: max open positions reached (3)".
  const EVENTS = {'FOMC rate decision': 'FOMC 금리 결정', 'CPI inflation report': 'CPI 물가 발표', 'US jobs report': '미국 고용 보고서'};
  const FG = {'Extreme Fear': '극단적 공포', 'Fear': '공포', 'Neutral': '중립', 'Greed': '탐욕', 'Extreme Greed': '극단적 탐욕'};
  const EVERY = {daily: '매일', weekly: '매주', monthly: '매월'};
  const LIMITER = {'risk-per-trade / total-risk cap': '거래당 위험 / 전체 위험 한도', 'max position size': '최대 포지션 크기', 'available cash': '사용 가능한 현금'};
  const BOT = {
    'indicators not ready': '지표 준비 중', 'trend reversed: fast EMA crossed below slow EMA': '추세 반전: 단기 EMA가 장기 EMA 아래로 내려감',
    'holding: trend intact': '보유 중: 추세 유지', 'no setup': '진입 조건 없음', 'fast EMA crossed above slow EMA': '단기 EMA가 장기 EMA 위로 올라감',
    'RSI recovered above 40 in an uptrend': '상승 추세에서 RSI가 40 위로 회복', 'breakout hold period over (new candle)': '돌파 보유 기간 종료 (새 캔들)',
    'holding breakout': '돌파 후 보유 중', 'no breakout': '돌파 없음', 'waiting for the bounce': '반등 기다리는 중', 'no dip': '하락 없음',
    'yesterday closed below the fast EMA': '어제 종가가 단기 EMA 아래', 'no valid price/volatility': '유효한 가격/변동성 정보 없음',
    'stop-loss would be below zero (volatility too high)': '손절가가 0보다 낮아짐 (변동성이 너무 큼)', 'bot paused': '봇 일시정지 중',
    '3 day trades in 5 days already (US pattern-day-trader rule, under $25k)': '최근 5일간 이미 당일 매매 3회 (미국 패턴 데이 트레이더 규칙, 2만5천 달러 미만 계좌)',
    'failed the last walk-forward re-test (allocation 0)': '최근 워크포워드 재검증 실패 (배분 0)',
    'market turned back up — closing the inverse (falling-market) position': '시장이 다시 오름 — 인버스(하락장용) 포지션 청산',
    'kill switch': '긴급 정지', 'KIS keys not set': 'KIS 키 미설정', 'E*TRADE login needed today': '오늘 E*TRADE 로그인 필요',
    'E*TRADE login needed today (Settings → E*TRADE)': '오늘 E*TRADE 로그인 필요 (설정 → E*TRADE)',
    'Core rebalance': '코어 리밸런싱', 'Parking: releasing cash': '파킹: 현금 회수', 'Parking idle cash (money-market ETF)': '남는 현금 파킹 (MMF ETF)',
    'normal amount': '기본 금액', 'regime filter off': '시장 국면 필터 꺼짐', 'no upcoming events': '예정된 일정 없음',
    'executed': '체결됨', 'AI review disabled in config': '설정에서 AI 검토 꺼짐',
    'Claude review is off for the 1-minute strategy': '1분 전략은 Claude 검토를 하지 않음',
    'holding: short trend intact': '보유 중: 단기 추세 유지', 'the last 4 hours are not trending up': '최근 4시간이 상승 추세가 아님',
    'short trend broke: 20-minute EMA fell below the 60-minute EMA': '단기 추세 꺾임: 20분 EMA가 60분 EMA 아래로 내려감',
    'set FINNHUB_API_KEY (free) to check earnings dates': '실적 발표일을 확인하려면 FINNHUB_API_KEY(무료)를 설정하세요',
    'demo: polling every few seconds': '데모: 몇 초마다 가격 확인',
    'Same rules, Claude review off': '같은 규칙, Claude 검토 끔',
    'Stops 1.5×ATR, trailing 2×ATR (Claude off — compare with no-claude)': '손절 1.5×ATR, 추적 손절 2×ATR (Claude 끔 — no-claude와 비교)',
    'The first review arrives Sunday at 20:00 KST (needs ANTHROPIC_API_KEY).': '첫 리뷰는 일요일 20:00(한국 시간)에 도착합니다 (ANTHROPIC_API_KEY 필요)',
    'Not tax advice. Selling a loser before Dec 31 can offset gains; US wash-sale rules may disallow the loss if you buy the same security back within 30 days. Korea and the US tax these differently — check with a tax professional who handles both.':
      '세무 조언이 아닙니다. 12월 31일 전에 손실 종목을 팔면 이익과 상계할 수 있습니다. 단, 30일 안에 같은 종목을 다시 사면 미국 워시세일 규칙에 따라 손실이 인정되지 않을 수 있습니다. 한국과 미국은 세금 처리 방식이 다르니 두 나라를 모두 다루는 세무 전문가와 상의하세요.',
  };
  Object.assign(KO, BOT);
  Object.assign(KO, {                       // Settings → Updates messages from the server's update script
    'The preview copy failed to start; your live bot is unaffected.': '미리보기 사본이 시작되지 않았습니다. 실제 봇에는 영향이 없습니다.',
    'That update failed to start, so your bot stayed on the version it had.': '그 업데이트가 시작되지 않아 봇은 기존 버전을 그대로 유지했습니다.',
    "Approve ignored: that version isn't one that passed the tests (or it's already live).": '승인 무시됨: 테스트를 통과한 버전이 아니거나 이미 적용된 버전입니다.',
    'Undo failed to start the older version, so your bot stayed on the version it had.': '되돌리기 중 이전 버전이 시작되지 않아 봇은 기존 버전을 그대로 유지했습니다.',
    'Nothing to undo.': '되돌릴 것이 없습니다.',
  });

  const BOT_PATTERNS = [
    [/^Grid (\S+) (.+ × \d+)$/, m => `그리드 ${m[1]} ${m[2]}`],
    [/^• (\S+) \((core|dca|grid|swing|park)\) (.+)$/, m => `• ${m[1]} (${({core: '코어', dca: '적립식', grid: '그리드', swing: '스윙', park: '파킹'})[m[2]]}) ${tr(m[3])}`],
    [/^Approved: (.+)$/, m => '승인됨: ' + m[1]],
    [/^Undone: back to (.+)$/, m => '되돌림: 이전 버전으로 복귀 — ' + m[1]],
    [/^(.+) \[real-time\]$/, m => tr(m[1]) + ' [실시간]'],
    [/^(.+) \[(risk ×.+)\]$/, m => `${tr(m[1])} [${m[2].split('; ').map(tr).join('; ')}]`],
    [/^broke the (\d+)-(minute|hour) high$/, m => `${m[1]}${m[2] === 'hour' ? '시간' : '분'} 최고가 돌파`],
    [/^broke the (\d+)-(minute|hour) high on (.+)× average volume \(RSI (\d+)\)$/, m => `${m[1]}${m[2] === 'hour' ? '시간' : '분'} 최고가 돌파, 거래량 평균의 ${m[3]}배 (RSI ${m[4]})`],
    [/^time limit: held (\d+) minutes$/, m => `보유 시간 한도: ${m[1]}분 보유`],
    [/^(trend|dip) mode \(ADX (\d+)\): (.+)$/, m => `${m[1] === 'trend' ? '추세' : '눌림목'} 모드 (ADX ${m[2]}): ${tr(m[3])}`],
    [/^(.+?), but (.+)$/, m => `${tr(m[1])}, 하지만 ${tr(m[2])}`],
    [/^(.+) \(RSI (\d+), ADX (\d+)\)$/, m => `${tr(m[1])} (RSI ${m[2]}, ADX ${m[3]})`],
    [/^warming up \((\d+)\/(\d+) candles\)$/, m => `준비 중 (캔들 ${m[1]}/${m[2]}개)`],
    [/^RSI (\d+) > 80, locking in gains$/, m => `RSI ${m[1]} > 80, 이익 확정`],
    [/^RSI (\d+) is overbought$/, m => `RSI ${m[1]} 과매수`],
    [/^price is below its (\d+)-candle average( \(falling, not dipping\))?$/, m => `가격이 ${m[1]}캔들 평균 아래` + (m[2] ? ' (일시 하락이 아닌 하락 추세)' : '')],
    [/^trend is weak \(ADX (.+)\)$/, m => `추세가 약함 (ADX ${m[1]})`],
    [/^volume (pace )?is light \((.+)× avg\)$/, m => `거래량${m[1] ? ' 속도가 느림' : '이 적음'} (평균의 ${m[2]}배)`],
    [/^price broke above (.+) \(open \+ (.+)×range\)$/, m => `가격이 ${m[1]} 돌파 (시가 + ${m[2]}×변동폭)`],
    [/^bounced back above the (\d+)-candle average$/, m => `${m[1]}캔들 평균 위로 반등`],
    [/^no bounce after (\d+) candles — exiting$/, m => `${m[1]}캔들 동안 반등 없음 — 청산`],
    [/^sharp dip: (.+)$/, m => '급락: ' + m[1]],
    [/^daily loss limit hit \((.+)\)$/, m => `일일 손실 한도 도달 (${m[1]})`],
    [/^max trades per day reached \((\d+)\)$/, m => `하루 최대 거래 횟수 도달 (${m[1]}회)`],
    [/^max open positions reached \((\d+)\)$/, m => `최대 보유 종목 수 도달 (${m[1]}개)`],
    [/^already holding (\d+) closely-related position\(s\) \(correlation limit\)$/, m => `서로 비슷하게 움직이는 종목을 이미 ${m[1]}개 보유 중 (상관관계 한도)`],
    [/^total open risk already at the (.+)% cap$/, m => `전체 보유 위험이 이미 한도 ${m[1]}%에 도달`],
    [/^order too small \(limited by (.+); (₩.+)\)$/, m => `주문 금액이 너무 작음 (제한 요인: ${LIMITER[m[1]] || m[1]}; ${m[2]})`],
    [/^skipped: (.+)$/, m => '건너뜀: ' + tr(m[1])],
    [/^inverse ETF only bought in a falling market: (.+)$/, m => '인버스 ETF는 하락장에서만 매수: ' + tr(m[1])],
    [/^blocked by market regime: (.+)$/, m => '시장 국면 때문에 차단: ' + tr(m[1])],
    [/^blocked by market conditions: (.+)$/, m => '시장 상황 때문에 차단: ' + tr(m[1])],
    [/^blocked by risk: (.+)$/, m => '위험 관리로 차단: ' + tr(m[1])],
    [/^risk ×(\S+): failed the last re-test$/, m => `위험 ×${m[1]}: 최근 재검증 실패`],
    [/^risk ×(\S+): strong re-test \(PF (.+)\)$/, m => `위험 ×${m[1]}: 재검증 결과 우수 (PF ${m[2]})`],
    [/^ranked #(\d+) of (\d+) by (\d+)-day strength \(only top (\d+) are bought\)$/, m => `${m[3]}일 상승 강도 순위 ${m[2]}개 중 ${m[1]}위 (상위 ${m[4]}개만 매수)`],
    [/^AI (reject|error|skipped|approve): (.+)$/, m => `AI ${({reject: '거절', error: '오류', skipped: '건너뜀', approve: '승인'})[m[1]]}: ${tr(m[2])}`],
    [/^AI unavailable, (proceeding \(fail_open\)|buy skipped): (.+)$/, m => `AI 사용 불가, ${m[1] === 'buy skipped' ? '매수 건너뜀' : '그대로 진행 (fail_open)'}: ${m[2]}`],
    [/^order failed: (.+)$/, m => '주문 실패: ' + tr(m[1])],
    [/^(stop-loss|trailing stop) hit \((.+)\)$/, m => `${m[1] === 'stop-loss' ? '손절가' : '추적 손절가'} 도달 (${m[2]})`],
    [/^take-profit hit \((.+)\)$/, m => `목표가 도달 (${m[1]})`],
    [/^partial profit: \+(.+)R reached, selling (.+)%$/, m => `부분 익절: +${m[1]}R 도달, ${m[2]}% 매도`],
    [/^adding to a winner: \+(.+)R with the stop at break-even$/, m => `수익 중인 종목 추가 매수: +${m[1]}R, 손절가는 본전`],
    [/^Core switch (.+) → (.+)$/, m => `코어 교체 ${m[1]} → ${m[2]}`],
    [/^Core \(dual momentum\) → (.+)$/, m => `코어 (듀얼 모멘텀) → ${m[1]}`],
    [/^DCA (daily|weekly|monthly) \((.+)\)$/, m => `적립식 ${EVERY[m[1]]} (${m[2].split(', ').map(tr).join(', ')})`],
    [/^RSI (\d+) \(oversold\) ×2$/, m => `RSI ${m[1]} (과매도) ×2`],
    [/^below 200-day average ×1\.5$/, () => '200일 평균 아래 ×1.5'],
    [/^Grid (\S+) stopped: price fell below (.+)$/, m => `그리드 ${m[1]} 중지: 가격이 ${m[2]} 아래로 하락`],
    [/^Grid (\S+) (take|buy) step (\d+)\/(\d+)$/, m => `그리드 ${m[1]} ${m[2] === 'take' ? '익절' : '매수'} 단계 ${m[3]}/${m[4]}`],
    [/^(\S+) (above|below) its (\d+)-day average \((.+)\)$/, m => `${m[1]}이(가) ${m[3]}일 평균 ${m[2] === 'above' ? '위' : '아래'} (${m[4]})`],
    [/^VIX (\S+) \((.+)% on the day\) — calm enough$/, m => `VIX ${m[1]} (당일 ${m[2]}%) — 안정적`],
    [/^VIX (\S+) \(up (\d+)% in a day\)$/, m => `VIX ${m[1]} (하루 ${m[2]}% 상승)`],
    [/^next: (.+) on (\d{4}-\d\d-\d\d)$/, m => `다음: ${m[2]} ${m[1].split(' + ').map(e => EVENTS[e] || e).join(' + ')}`],
    [/^(.+) \((\d{4}-\d\d-\d\d) US\)$/, m => `${m[1].split(' + ').map(e => EVENTS[e] || (e === 'custom event' ? '직접 추가한 일정' : e)).join(' + ')} (미국 ${m[2]})`],
    [/^built-in event dates have run out — add \[signals\] macro_extra$/, () => '내장된 일정 날짜가 끝났습니다 — [signals] macro_extra를 추가하세요'],
    [/^last 3 sessions (.+)M USD \(data: (.+)\)$/, m => `최근 3거래일 ${m[1]}백만 달러 (데이터: ${m[2]})`],
    [/^heavy ETF outflows: (.+)$/, m => 'ETF 대규모 자금 유출: ' + tr(m[1])],
    [/^funding (.+)\/8h — longs are crowded$/, m => `펀딩비 ${m[1]}/8시간 — 매수 포지션 과열`],
    [/^funding (.+)\/8h$/, m => `펀딩비 ${m[1]}/8시간`],
    [/^Coinbase premium (.+)% — US investors selling$/, m => `코인베이스 프리미엄 ${m[1]}% — 미국 투자자 매도 중`],
    [/^Coinbase premium (.+)%$/, m => `코인베이스 프리미엄 ${m[1]}%`],
    [/^Upbit premium (.+)% — Korean market overheated$/, m => `업비트 프리미엄 ${m[1]}% — 한국 시장 과열`],
    [/^Upbit premium (.+)% vs global$/, m => `업비트 프리미엄 (해외 대비) ${m[1]}%`],
    [/^Fear & Greed (\d+) \((.+)\) — data: (.+)$/, m => `공포·탐욕 지수 ${m[1]} (${FG[m[2]] || m[2]}) — 데이터: ${m[3]}`],
    [/^extreme greed: (.+)$/, m => '극단적 탐욕: ' + tr(m[1])],
    [/^foreigners \+ institutions (sold|bought) (.+) shares net over (\d+) days$/, m => `외국인+기관 ${m[3]}일간 ${m[2]}주 순${m[1] === 'sold' ? '매도' : '매수'}`],
    [/^(\S+) reports earnings on (\d{4}-\d\d-\d\d)$/, m => `${m[1]} 실적 발표일: ${m[2]}`],
    [/^no (\S+) earnings in the next (\d+) days$/, m => `앞으로 ${m[2]}일 안에 ${m[1]} 실적 발표 없음`],
    [/^data unavailable \((.+)\)$/, m => `데이터를 가져오지 못함 (${m[1]})`],
  ];
  const PATTERNS = [
    ...BOT_PATTERNS,
    [/^checked in (.+)$/, m => tr(m[1]) + ' 확인됨'],
    [/^checked (.+)$/, m => tr(m[1]) + ' 확인'],
    [/^(\d+)s ago$/, m => m[1] + '초 전'],
    [/^(\d+)m ago$/, m => m[1] + '분 전'],
    [/^LIVE · (.+) cap$/, m => '실거래 · 한도 ' + m[1]],
    [/^(🔒 trailing stop|↑ stop|stop) (.+)$/, m => STOP[m[1]] + ' ' + m[2]],
    [/^target (.+)$/, m => '목표 ' + m[1]],
    [/^Counting all (\S+) put on the API key: (\S+)$/, m => `API 키 충전액 ${m[1]} 전체를 빼면: ${m[2]}`],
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
    [/^In: (.*)$/, m => '진입: ' + tr(m[1])],
    [/^Out: (.*)$/, m => '청산: ' + tr(m[1])],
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
    [/^(.+) vs just holding (.+)$/, m => `${tr(m[1])} vs 단순 보유 ${m[2]}`],
    [/^(Chrome|Edge|Firefox|Safari|Opera|Samsung Internet|Browser) on (Windows|Android|iPhone|Mac|Linux)$/, m => `${m[2] === 'Android' ? '안드로이드' : m[2] === 'Windows' ? '윈도우' : m[2]}의 ${m[1] === 'Browser' ? '브라우저' : m[1]}`],
    [/^(\d+) suggestions?$/, m => `제안 ${m[1]}개`],
    [/^The last check hit a problem: (.+)$/, m => '마지막 확인 중 문제 발생: ' + m[1]],
    [/^Broker check found (\d+) mismatch\(es\) with your holdings$/, m => `브로커 대조에서 보유 내역 불일치 ${m[1]}건 발견`],
    [/^Daily loss limit reached \((.+)\): no new buys today$/, m => `일일 손실 한도 도달 (${m[1]}): 오늘은 새로 매수하지 않습니다`],
    [/^Daily buy limit reached \((\d+)\): no new buys today$/, m => `일일 매수 한도 도달 (${m[1]}건): 오늘은 새로 매수하지 않습니다`],
    [/^(\d+) update\(s\) waiting for your approval$/, m => `승인을 기다리는 업데이트 ${m[1]}건`],
    [/^Last backup was (\d+) days ago$/, m => `마지막 백업이 ${m[1]}일 전입니다`],
    [/^(\d+) changes? waiting in preview:$/, m => `미리보기에서 대기 중인 변경 ${m[1]}건:`],
    [/^funding (.+)$/, m => '펀딩비 ' + m[1]],
    [/^Core \((\d+)% of account\): holding$/, m => `코어 (계좌의 ${m[1]}%): 보유 중`],
    [/^since check on (\d{4}-\d\d-\d\d)$/, m => `${m[1]} 점검 이후`],
    [/^DCA (\S+): (.+) every day \(more on dips\)$/, m => `적립식 ${m[1]}: 매일 ${m[2]} (하락 시 더 많이)`],
    [/^last (\d{4}-\d\d-\d\d)$/, m => '최근 ' + m[1]],
    [/^Scanning (\d+) coins? every (.+?)\. The bot opens and closes its own trades( with paper money)?\.$/, m => `코인 ${m[1]}개를 ${m[2]}마다 확인합니다. 봇이 ${m[3] ? '모의 자금으로 ' : ''}직접 거래를 열고 닫습니다.`],
    [/^Turned off: (.+)\.$/, m => '꺼진 이유: ' + m[1] + '.'],
    [/^too early to judge \((\d+) finished\)$/, m => `아직 판단하기 이른 단계 (완료 ${m[1]}건)`],
    [/^helping: blocked trades would have lost (.+) in total$/, m => `도움이 됨: 차단된 거래들은 총 ${m[1]} 손실을 냈을 것`],
    [/^costing you: blocked trades would have made (.+) in total$/, m => `손해를 봄: 차단된 거래들은 총 ${m[1]} 이익을 냈을 것`],
  ];

  function tr(t) {
    if (Object.prototype.hasOwnProperty.call(KO, t)) return KO[t];
    for (const [re, fn] of PATTERNS) { const m = t.match(re); if (m) return fn(m); }
    if (t.endsWith(' ·')) return tr(t.slice(0, -2)) + ' ·';
    if (t.startsWith('· ')) return '· ' + tr(t.slice(2));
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
