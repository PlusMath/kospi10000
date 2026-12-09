"""미국 AI·데이터센터 종목 페이지를 kospi10000 종목 페이지 디자인으로 만든다.

- 재무: SEC EDGAR XBRL(us/sec.py) — 연간 5년, 분기 8개(4분기는 연간−1~3분기), 현금흐름 TTM
- 시세·목표가: 네이버증권 해외주식 API(일봉 1년, 현재가·52주·시총, 애널리스트 평균 목표가)
- 레이아웃·CSS·JS: stocks/094_271560.html(오리온 표준 템플릿)에서 가져온다
- 같은 그룹 종목끼리 PER·PBR·ROE·영업이익률·매출성장률·FCF 수익률 비교

사용: python us/build_us.py [TICKER ...]   (생략하면 GROUPS 전체)
출력: us/{TICKER}.html, us/index.html, us/data/metrics.json
"""
import datetime as dt, html, json, os, re, statistics as st, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sec  # noqa: E402

TPL_PATH = os.path.join(ROOT, 'stocks', '094_271560.html')
GROUPS = {
    'GPU·가속기': ['NVDA', 'AMD', 'AVGO', 'MRVL'],
    '메모리·스토리지': ['MU', 'SNDK', 'WDC', 'STX'],
    '파운드리·장비': ['TSM', 'ASML', 'AMAT', 'LRCX', 'KLAC'],
    '네트워크·광통신': ['ANET', 'CIEN', 'COHR', 'LITE', 'CRDO', 'ALAB'],
    '서버': ['DELL', 'HPE', 'SMCI'],
    '전력·냉각': ['VRT', 'ETN', 'GEV', 'CEG', 'VST'],
    '데이터센터 리츠': ['EQIX', 'DLR'],
    'AI 클라우드': ['ORCL', 'CRWV', 'NBIS', 'SPCX'],
    '하이퍼스케일러': ['MSFT', 'GOOGL', 'AMZN', 'META'],
    '기타': ['TSLA'],
}
GROUP_OF = {t: g for g, ts in GROUPS.items() for t in ts}
UA = {'User-Agent': 'Mozilla/5.0'}
# SEC에 분기(10-Q) 공시가 없고 재무가 달러가 아닌 외국 기업(20-F) — 페이지 대신 목록에 사유 표시
EXCLUDE = {'TSM': '20-F 제출(대만 달러, 연간만)', 'ASML': '20-F 제출(유로, 연간만)', 'NBIS': '20-F 제출(연간만)'}
EXCH = {'NSQ': '나스닥', 'NYS': '뉴욕증권거래소', 'AMX': 'NYSE American'}
NAVER_CODE = {'BRK-B': 'BRKb'}          # 네이버 해외주식 코드가 티커와 다른 종목
CLASS_B_PER_A = {'BRK.B': 1500}          # SEC EPS가 A주 기준인 종목: A주 1주 = B주 1,500주
SECTOR_GROUP = {'미분류': '금융'}         # Top 100 업종이 비어 있는 종목(버크셔)의 비교 그룹
# 같은 세부 업종이 3곳 이상이면 그 안에서 비교한다(비자를 은행과 비교하지 않도록). 화면 표시용 한글 이름.
INDUSTRY_KO = {
    'Semiconductors': '반도체', 'Drug Manufacturers - General': '대형 제약', 'Software - Infrastructure': '인프라 소프트웨어',
    'Banks - Diversified': '대형 은행', 'Credit Services': '결제·카드', 'Capital Markets': '증권·자본시장',
    'Semiconductor Equipment & Materials': '반도체 장비', 'Telecom Services': '통신 서비스',
}


def top100_plan(stocks):
    """시총 Top 100 각 종목의 상세페이지 생성 계획. 해외 기업(ADR)은 외화 재무·ADR 비율 처리 전까지 보류한다.
    기존 AI·데이터센터 페이지(GROUP_OF)는 원래 생성기가 관리하므로 다시 쓰지 않고 비교 대상으로만 쓴다."""
    plan = []
    for s in stocks:
        t = s['ticker']
        foreign = s.get('country') != 'United States'
        plan.append({'ticker': t, 'sec': t.replace('.', '-'), 'group': SECTOR_GROUP.get(s['sector'], s['sector']),
                     'industry': s.get('industry'),
                     'build_page': t not in GROUP_OF and not foreign,
                     'skip': '해외 기업(ADR) — 외화 재무제표·ADR 환산 비율 검증 전이라 상세 보고서 보류' if foreign else None,
                     'company_cap': s.get('market_cap_usd')})
    return plan


def reconcile_shares(f, px, company_cap, ticker):
    """SEC 주식 수×주가가 회사 시총(Yahoo, Top 100 기준)과 10% 넘게 다르면 주식 수를 회사 시총÷주가로 맞춘다.
    여러 종류 주식을 가진 회사(마스터카드·블랙스톤·버크셔)에서 SEC 표지의 주식 수가 일부 종류만 담기 때문이다."""
    if not px or not company_cap:
        return None
    k = CLASS_B_PER_A.get(ticker)
    if k:
        for part in ('annual', 'quarter'):
            for r in f[part].values():
                if r.get('eps') is not None:
                    r['eps'] /= k
    if not k and f.get('shares') and abs(px * f['shares'] / company_cap - 1) <= 0.1:
        return None
    f['shares'] = company_cap / px
    note = '회사 시가총액÷주가'
    return note + (f' (EPS는 Class B 기준, A주 1주=B주 {k:,}주)' if k else '')


def fill_missing_eps(f):
    """최근 4분기 중 EPS가 빠진 분기가 있으면(비자: 주식 종류별 EPS만 공시, 버크셔: 최근 EPS 미공시)
    빠진 기간만 순이익÷현재 주식 수로 추정한다. 공시된 EPS는 그대로 둔다."""
    latest = [f['quarter'][k] for k in sorted(f['quarter'])[-4:]]
    if not f.get('shares') or (len(latest) == 4 and all(r.get('eps') is not None for r in latest)):
        return False
    for r in list(f['annual'].values()) + list(f['quarter'].values()):
        if r.get('eps') is None and r.get('ni') is not None:
            r['eps'] = r['ni'] / f['shares']
    return True


def top100_gate(m, f, company_cap):
    """상세 보고서를 게시해도 되는지 검사. 문제가 있으면 사유 문자열, 없으면 None."""
    if not m.get('mcap') or not company_cap or abs(m['mcap'] / company_cap - 1) > 0.1:
        return '계산한 시가총액이 회사 시가총액과 10% 넘게 달라 주식 수 검증 필요'
    if not f.get('annual'):
        return 'SEC 연간 재무(10-K) 없음 — 신규 상장·지주회사 전환 등'
    ttm = m.get('ttm') or {}
    if ttm.get('rev') is None:
        return 'SEC 매출 항목을 찾지 못함'
    if ttm.get('ni') is None:
        return 'SEC 순이익 항목을 찾지 못함'
    return None


def peer_window(group, ticker, size=9):
    """같은 업종에서 시가총액이 가까운 종목 size개(자기 자신 포함)를 비교 대상으로 쓴다."""
    ordered = sorted(group, key=lambda p: -(p.get('mcap') or 0))
    i = next(n for n, p in enumerate(ordered) if p['ticker'] == ticker)
    start = max(0, min(i - size // 2, len(ordered) - size))
    return ordered[start:start + size]


def peer_set(candidates, ticker, industry, min_size=3):
    """같은 세부 업종(industry)이 자신 포함 min_size곳 이상이면 그 안에서, 아니면 업종(sector) 전체에서 비교한다.
    반환: (비교 대상, 세부 업종 이름 또는 None)."""
    same = [c for c in candidates if industry and c.get('industry') == industry]
    if len(same) >= min_size:
        return peer_window(same, ticker), industry
    return peer_window(candidates, ticker), None


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return json.loads(r.read().decode('utf-8'))


def fnum(s):
    try:
        return float(str(s).replace(',', '').replace('배', '').replace('%', '').strip())
    except (TypeError, ValueError):
        return None


# ── 시세(네이버) ──
def quote(t):
    base = NAVER_CODE.get(t) or t
    for rc in (base + '.O', base, base + '.N', base + '.K'):
        try:
            b = get(f'https://api.stock.naver.com/stock/{rc}/basic')
        except Exception:  # noqa: BLE001
            continue
        if b.get('closePrice'):
            break
    else:
        raise KeyError(f'네이버에 {t} 없음')
    info = {x['code']: x['value'] for x in b.get('stockItemTotalInfos', [])}
    end = dt.date.today()
    ch = get(f'https://api.stock.naver.com/chart/foreign/item/{rc}/day?startDateTime={end - dt.timedelta(days=380):%Y%m%d}0000&endDateTime={end:%Y%m%d}2359')
    rows = [dict(d=x['localDate'], o=float(x['openPrice']), h=float(x['highPrice']), l=float(x['lowPrice']), c=float(x['closePrice']))
            for x in ch if x.get('closePrice') and x.get('openPrice')]
    try:
        ci = get(f'https://api.stock.naver.com/stock/{rc}/integration').get('consensusInfo') or {}
    except Exception:  # noqa: BLE001
        ci = {}
    return dict(rc=rc, name=b.get('stockName') or t, name_en=b.get('stockNameEng'), px=fnum(b['closePrice']),
                chg=fnum(b.get('fluctuationsRatio')), date=(b.get('localTradedAt') or '')[:10],
                exch=EXCH.get((b.get('stockExchangeType') or {}).get('code'), (b.get('stockExchangeType') or {}).get('nameKor', '')),
                industry=info.get('industryGroupKor', ''), mcap_naver=info.get('marketValue'),
                hi52=fnum(info.get('highPriceOf52Weeks')), lo52=fnum(info.get('lowPriceOf52Weeks')), candles=rows,
                tgt=fnum(ci.get('priceTargetMean')), tgt_hi=fnum(ci.get('priceTargetHigh')), tgt_lo=fnum(ci.get('priceTargetLow')),
                rec=fnum(ci.get('recommMean')), tgt_date=ci.get('createDate'))


# ── 지표 계산 ──
def last_n(d, n):
    ks = sorted(d)[-n:]
    return ks, [d[k] for k in ks]


def mcap_num(s):
    """'3조 3,453억 USD' → 3.3453e12."""
    if not s:
        return None
    v = 0
    for n, u in re.findall(r'([\d,.]+)\s*(조|억)', s):
        v += float(n.replace(',', '')) * (1e12 if u == '조' else 1e8)
    return v or None


def short(name):
    s = re.sub(r'\(.*?\)|ADR|Class [AB]|홀딩스?|그룹', '', name).strip()
    return s if len(s) <= 6 else s.split()[0]


def metrics(t, company_cap=None, display=None, group=None):
    f = sec.build(t)
    q = quote(t)
    qs = sorted(f['quarter'])
    an = sorted(f['annual'])
    nv = mcap_num(q['mcap_naver'])
    share_note = reconcile_shares(f, q['px'], company_cap, display or t) if company_cap else None
    if share_note:
        f['shares_date'] = q['date'] + f'({share_note})'
    elif company_cap:
        pass  # SEC 주식 수가 회사 시총과 맞음 — 네이버 시총 기반 분할 보정은 하지 않는다
    elif f.get('shares') and nv and q['px']:
        r = nv / (q['px'] * f['shares'])
        k = next((c for c in sec.SPLITS if abs(r / c - 1) < 0.06), None)
        if k:  # 최근 공시 뒤 주식분할
            sec.apply_split(f, k)
    elif nv and q['px']:
        f['shares'], f['shares_date'] = nv / q['px'], q['date'] + '(네이버 시총÷주가)'
    if company_cap and fill_missing_eps(f):
        f['shares_date'] = (f.get('shares_date') or q['date']) + ' · EPS는 순이익÷현재 주식 수 추정'
    m = dict(ticker=display or t, group=group or GROUP_OF.get(t, ''), name=q['name'], short=short(q['name']), px=q['px'], chg=q['chg'], date=q['date'])
    last4 = qs[-4:]
    ttm = {}
    if len(last4) == 4 and (dt.date.fromisoformat(last4[-1]) - dt.date.fromisoformat(last4[0])).days < 300:
        for k in ('rev', 'gp', 'oi', 'ni', 'eps', 'rd'):
            if all(k in f['quarter'][x] for x in last4):
                ttm[k] = sum(f['quarter'][x][k] for x in last4)
        ttm['end'] = last4[-1]
    elif an:  # 분기 자료가 없으면(20-F) 최근 연간
        ttm = dict(f['annual'][an[-1]], end=an[-1])
    prev4 = qs[-8:-4]
    ttm_prev = {}
    if len(prev4) == 4:
        for k in ('rev', 'oi', 'ni', 'eps'):
            if all(k in f['quarter'][x] for x in prev4):
                ttm_prev[k] = sum(f['quarter'][x][k] for x in prev4)
    full = [e for e, r in f['bs'].items() if 'equity' in r and 'assets' in r]
    bs_end = max(full) if full else None
    bs = f['bs'].get(bs_end, {}) if bs_end else {}
    shares = f.get('shares')
    mcap = q['px'] * shares if shares and q['px'] else None
    ocf, _ = sec.ttm_cf(f, 'ocf')
    capex, _ = sec.ttm_cf(f, 'capex')
    fcf = ocf - (capex or 0) if ocf is not None else None
    eq = bs.get('equity')
    eq_prev = None
    if bs_end:
        old = [e for e in f['bs'] if 'equity' in f['bs'][e] and abs((dt.date.fromisoformat(bs_end) - dt.date.fromisoformat(e)).days - 365) < 20]
        eq_prev = f['bs'][old[0]]['equity'] if old else None
    roe_base = (eq + eq_prev) / 2 if eq and eq_prev else eq
    m.update(
        ttm=ttm, ttm_prev=ttm_prev, bs=bs, bs_end=bs_end, shares=shares, mcap=mcap, ocf=ocf, capex=capex, fcf=fcf,
        per=(q['px'] / ttm['eps']) if ttm.get('eps') and ttm['eps'] > 0 else None,
        pbr=(mcap / eq) if mcap and eq and eq > 0 else None,
        roe=(ttm['ni'] / roe_base * 100) if ttm.get('ni') is not None and roe_base and roe_base > 0 else None,
        opm=(ttm['oi'] / ttm['rev'] * 100) if ttm.get('oi') is not None and ttm.get('rev') else None,
        gpm=(ttm['gp'] / ttm['rev'] * 100) if ttm.get('gp') is not None and ttm.get('rev') else None,
        growth=(ttm['rev'] / ttm_prev['rev'] - 1) * 100 if ttm.get('rev') and ttm_prev.get('rev') else None,
        eps_growth=(ttm['eps'] / ttm_prev['eps'] - 1) * 100 if ttm.get('eps') and ttm_prev.get('eps') and ttm_prev['eps'] > 0 else None,
        fcfy=(fcf / mcap * 100) if fcf is not None and mcap else None,
        debt_ratio=(bs['liab'] / eq * 100) if bs.get('liab') and eq and eq > 0 else None,
        net_cash=(bs.get('cash', 0) + bs.get('sti', 0) - bs.get('debt_sum', 0)) if bs else None,
        hi52=q['hi52'], lo52=q['lo52'], tgt=q['tgt'], rec=q['rec'],
        last_div=abs(f['annual'][max(f['annual'])].get('div') or 0) if f['annual'] else None,
    )
    return m, f, q


# ── 포맷 ──
def usd(v, digits=None):
    if v is None:
        return '—'
    a, s = abs(v), '-' if v < 0 else ''
    if a >= 1e12:
        return f'{s}{a / 1e12:.2f}조 달러'
    if a >= 1e8:
        return f'{s}{a / 1e8:,.0f}억 달러'
    return f'{s}{a / 1e6:,.0f}백만 달러'


def pct(v, sign=True, d=1):
    return '—' if v is None else (f'{v:+.{d}f}%' if sign else f'{v:.{d}f}%')


def chg(a, b):
    """a→b 증감 표기."""
    if a is None or b is None:
        return ''
    if a > 0 and b > 0:
        r = (b / a - 1) * 100
        return f'{"▲" if r >= 0 else "▼"}{abs(r):.1f}%'
    if a <= 0 < b:
        return '흑자전환'
    if a > 0 >= b:
        return '적자전환'
    return '적자지속'


def cls(a, b):
    if a is None or b is None:
        return ''
    return 'up' if b >= a else 'dn'


def fy(en):
    return f'FY{en[:4]}' if en else '—'


def ql(en):
    return f'{en[2:4]}.{en[5:7]}' if en else '—'


def esc(s):
    return html.escape(str(s), quote=False)


# ── 템플릿 조각 ──
def template_parts():
    t = open(TPL_PATH, 'rb').read().decode('utf-8').replace('\r\n', '\n')
    head = t[:t.index('<div id="right-ad-rail">')]
    js_a = t[t.index('const dpPeerData = {};'):t.index('// -- fund-report:start')]
    js_b = t[t.index('const qtrMetricLabel='):t.index('// -- fund-report:end')]
    js_b = re.sub(r"const qtrMetricLabel=\{[^}]*\};", "const qtrMetricLabel={rev:'매출액',gp:'매출총이익',oi:'영업이익',pretax:'세전이익',ni:'순이익'};", js_b)
    js_b = re.sub(r"const qtrMetricColor=\{[^}]*\};", "const qtrMetricColor={rev:'#8B93A0',gp:'#4E8FB8',oi:null,pretax:'#7C5CBF',ni:'#1D9E75'};", js_b)
    js_b = js_b.replace("'지배주주순이익'", "'순이익'")
    return head, js_a, js_b


def gauge(mid, name, note, val, scale, width, insight, active=False):
    return f'''        <div class="dp-gauge dp-metric-detail{' active' if active else ''}" data-metric="{mid}">
      <div class="dp-gauge-row">
        <div class="dp-gauge-nm">{name}</div>
        <div class="dp-gauge-note">{note}</div>
        <div class="dp-gauge-val">{val}</div>
        <div class="dp-gauge-bar">
          <div class="dp-gauge-scale"><span>{scale[0]}</span><span>{scale[1]}</span><span>{scale[2]}</span></div>
          <div class="dp-gauge-track"><div class="dp-gauge-fill" style="width:{max(2, min(100, round(width)))}%;"></div></div>
        </div>
      </div>
      <div class="dp-insight" style="margin-top:12px;">
        <div class="dp-insight-t">해석</div>
        <div class="dp-insight-b">{insight}</div>
      </div>
    </div>'''


def peer_block(mid, title, rows, fmt):
    rows = [r for r in rows if r[1] is not None]
    rows.sort(key=lambda r: -r[1])
    mx = max((abs(r[1]) for r in rows), default=1) or 1
    body = '\n'.join(f'''      <div class="dp-peercmp-row{' self' if r[2] else ''}">
        <div class="dp-peercmp-name">{esc(r[0])}</div>
        <div class="dp-peercmp-track"><div class="dp-peercmp-fill" style="width:{max(3, round(abs(r[1]) / mx * 100))}%;"></div></div>
        <div class="dp-peercmp-val">{fmt(r[1])}</div>
      </div>''' for r in rows)
    return f'''      <!-- dp-peercmp-{mid}:start -->
    <div class="dp-peercmp">
      <div class="dp-peercmp-h">{title}</div>
{body}
    </div>
    <!-- dp-peercmp-{mid}:end -->'''


def rel_txt(v, peers, higher_is='비싸다', lower_is='싸다', unit='배'):
    vals = [p for p in peers if p is not None]
    if v is None or len(vals) < 2:
        return ''
    med = st.median(vals)
    if med == 0:
        return ''
    if unit == '%p':
        d = v - med
        return f'그룹 중앙값 {med:.1f}% 대비 {d:+.1f}%p.'
    r = (v / med - 1) * 100
    word = higher_is if r > 0 else lower_is
    return f'그룹 중앙값 {med:.1f}{unit} 대비 {abs(r):.0f}% {word}.'


# ── 내재가치 박스(KOSPI 종목 페이지의 #dpBuffettBox와 같은 구성) ──
QHUE_N = {1: 150, 2: 195, 3: 300, 4: 60}
QNAME_N = {1: '1분기', 2: '2분기', 3: '3분기', 4: '4분기(연간)'}


def _d(s):
    return dt.date.fromisoformat(s)


def iv_hist(m, f, mon):
    """분기 말마다 그 분기까지의 재무(연간·분기 말 자본·최근 4분기)로 내재가치 범위를 다시 계산. [[YYYY-MM, lo, hi], ...]"""
    import qri
    Q, qs = f['quarter'], sorted(f['quarter'])
    cut = (dt.date.today() - dt.timedelta(days=5 * 365 + 100)).isoformat()
    out = []
    for i, e in enumerate(qs):
        if e < cut or i < 3 or (_d(e) - _d(qs[i - 3])).days >= 300:
            continue
        b = f['bs'].get(e)
        if not b or not b.get('equity'):
            continue
        l4 = qs[i - 3:i + 1]
        ttm = {k: sum(Q[x][k] for x in l4) for k in ('ni', 'eps') if all(Q[x].get(k) is not None for x in l4)}
        sh = ttm['ni'] / ttm['eps'] if (ttm.get('ni') or 0) > 0 and (ttm.get('eps') or 0) > 0 else m['shares']
        mm = dict(m, ttm=ttm, bs=b, shares=sh, fcf=None,
                  net_cash=(b.get('cash') or 0) + (b.get('sti') or 0) - (b.get('debt_sum') or 0))
        ff = dict(annual={k: v for k, v in f['annual'].items() if k <= e}, bs={k: v for k, v in f['bs'].items() if k <= e})
        try:
            iv = qri.intrinsic(mm, ff, None, mon)
        except Exception:  # noqa: BLE001
            iv = {}
        ok = 'low' in iv and len(iv.get('methods', [])) >= 2 and iv['low'] > 0
        out.append([e[:7], round(iv['low'], 2) if ok else None, round(iv['high'], 2) if ok else None])
    return out


def iv_box(t, m, f, q):
    """(박스 HTML, 그래프 스크립트). 평가 보류·불가면 사유만 담은 박스와 빈 스크립트."""
    import qri
    import render as R  # valuation/render.py — 스타일·그래프 스크립트·유형 설명 공유
    mon = qri.monthly(q['rc'])
    iv = qri.intrinsic(m, f, q, mon)
    head = '  <div class="dp-summary-l">내재가치 평가</div>\n'
    if iv.get('hold') or 'low' not in iv or iv['low'] <= 0:
        m['iv'] = {'status': 'hold' if iv.get('hold') else 'error', 'why': iv.get('model_reason') if iv.get('hold') else iv.get('error')}
        why = (f"{iv.get('model_type')}형({iv.get('model_reason', '')}) — 이익이 아직 안정되지 않은 단계라 이익 기반 내재가치(DCF·RIM·정상화 PER)를 계산하지 않았다. "
               '성장 기업의 미래 가치는 재무제표만으로 추정하기 어렵다.' if iv.get('hold') else
               f"내재가치를 계산하지 못했다: {iv.get('error', '유효한 범위 없음')}. 연간 보고서(10-K)가 3년 이상 쌓이고 자본이 플러스여야 계산한다.")
        return (f'<div class="dp-summary" id="dpBuffettBox">\n{head}  <div class="dp-logic-chart-note">{esc(why)} 투자 권고가 아니다.</div>\n</div>', '')
    lo, hi = iv['low'], iv['high']
    m['iv'] = {'status': 'ok', 'low': round(lo, 2), 'high': round(hi, 2), 'coverage': iv['method_coverage']}
    bands = iv_hist(m, f, mon)
    cur_q = (m.get('bs_end') or '')[:7]
    if bands and bands[-1][0] == cur_q:
        bands[-1] = [cur_q, round(lo, 2), round(hi, 2)]   # 마지막 분기는 현재 주식 수·순현금 기준 값으로
    else:
        bands.append([cur_q, round(lo, 2), round(hi, 2)])
    y0 = dt.date.today().year - 5
    hist = [[k[:4] + '-' + k[4:], round(v, 2)] for k, v in sorted(mon.items()) if int(k[:4]) >= y0]
    # 회계연도 결산월 기준 분기 번호(엔비디아처럼 1월 결산이면 4·7·10·1월이 1~4분기)
    fm = int(max(f['annual'])[5:7]) if f['annual'] else 12
    qn = lambda mo: ((mo - fm - 1) % 12) // 3 + 1
    qhue = {f'{mo:02d}': QHUE_N[qn(mo)] for mo in range(1, 13)}
    qname = {f'{mo:02d}': QNAME_N[qn(mo)] for mo in range(1, 13)}
    js = R.CHART_JS
    usd2 = "(v) => '$' + (+v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })"
    reps = [
        ("if (!box || !pEl) return;", "if (!box || !pEl || !box.dataset.bands) return;"),
        ("const won = (v) => Math.round(v).toLocaleString() + '원';", f"const won = {usd2};"),
        ("const QHUE = { '03': 150, '06': 195, '09': 300, '12': 60 };", f'const QHUE = {json.dumps(qhue)};'),
        ("const QNAME = { '03': '1분기', '06': '반기', '09': '3분기', '12': '사업보고서' };", f'const QNAME = {json.dumps(qname, ensure_ascii=False)};'),
        ("const fmtK = v => v >= 10000 ? (+(v / 10000).toFixed(1)).toLocaleString() + '만' : Math.round(v).toLocaleString();",
         "const fmtK = v => '$' + (+v.toFixed(v < 10 ? 1 : 0)).toLocaleString('en-US');"),
        ("${b[0].slice(0, 4)}년 ${QNAME[b[0].slice(5, 7)]} 기준", "${b[0].replace('-', '.')} 결산(${QNAME[b[0].slice(5, 7)]}) 기준"),
        ("'최근 4분기 적자로 이익 기반 내재가치 없음'", "'이 시점 재무로는 이익 기반 내재가치 없음(적자·고성장 단계 또는 연간 재무 3년 미만)'"),
    ]
    for a, b in reps:
        assert a in js, a
        js = js.replace(a, b)
    js = re.sub(r'Math\.round\((\w+)\)\.toLocaleString\(\)', r'won(\1)', js)
    tw = sum(iv['method_weights'].values())
    cards = '\n'.join(
        f'  <div class="dpb-card"><div class="dpb-card-h"><span>{esc(x["name"])}</span><span>가중 {round(iv["method_weights"][x["name"]] / tw * 100)}%</span></div>'
        f'<div class="dpb-card-v">${x["low"]:,.2f} ~ ${x["high"]:,.2f}</div>'
        f'<span class="dpb-card-w"><i style="width:{round(iv["method_weights"][x["name"]] / tw * 100)}%"></i></span>'
        f'<div class="dpb-m-note">{esc(x["note"])}</div></div>' for x in iv['method_detail'])
    cf = '단일 방식' if len(iv['methods']) == 1 else R.conf(iv['spread'])
    typ = iv['model_type']
    note = R.TYPE_NOTE.get(typ, '')
    for k, why in (iv.get('skipped_methods') or {}).items():
        note += f' {k}은(는) 뺐다({why}).'
    data_missing = [k for k in iv.get('missing_methods') or [] if k not in (iv.get('skipped_methods') or {})]
    if data_missing:
        note += f" 데이터 부족으로 {', '.join(data_missing)}은(는) 계산에서 빠졌다."
    if iv.get('missing_methods'):
        note += " 빠진 방식의 가중치는 나머지 방식에 비례 배분했다."
        if iv['method_coverage'] < 0.7:
            note += ' 평가방법 커버리지가 70% 미만이라 통합 매력도의 내재가치 점수에는 쓰지 않는다.'
    if cf == '낮음':
        note += ' 평가 방식 간 결과 차이가 커 신뢰도가 낮다.'
    note += (' 미국 종목은 요구수익률 10%, 과거 PER 상한 40배를 쓰고, 주주환원율(RIM 성장 계산)에 배당과 자사주 매입을 함께 넣었다.'
             ' DCF에는 순현금(현금+단기투자−차입금, 0 이상만)을 더했다.')
    ys = [e for e in sorted(f['annual']) if f['annual'][e].get('ni') is not None][-10:]
    sub = f"SEC 10-K 연간 재무 {fy(ys[0])}~{fy(ys[-1])} + {ql(m['bs_end'])} 결산 분기 재무·최근 4분기 실적 기준 · 요구수익률 10% · 안전마진 미적용"
    legend = ''.join(f'<span><i style="background:oklch(0.68 0.13 {QHUE_N[k]} / 0.5)"></i>{QNAME_N[k]}</span>' for k in (1, 2, 3, 4))
    chart = R.CHART.replace(R.CHART[R.CHART.index('<span><i style="background:oklch(0.68 0.13 150'):R.CHART.index('</div><div class="dpb-rng">')], legend)
    chart = chart.replace('분기 말 기준', '회계 분기 말 기준')
    conf_c = R.CONF_COLOR[cf]
    attrs = (f" data-hist='{json.dumps(hist, separators=(',', ':'))}' data-bands='{json.dumps(bands, separators=(',', ':'))}'"
             f' data-iv-low="{lo:.2f}" data-iv-high="{hi:.2f}" data-price="{m["px"]}"')
    box = f'''<div class="dp-summary" id="dpBuffettBox"{attrs}>
{R.STYLE}
{head}  <div class="dpb-sub">{esc(sub)}</div>
  <div class="dpb-say"><span class="dpb-badge" id="dpbBadge"></span><div class="dpb-verdict" id="dpbVerdict"></div></div>
  <div class="dpb-bar" id="dpbBar" role="img" aria-label="가중 내재가치와 현재가 위치: 하단 ${lo:,.2f}, 상단 ${hi:,.2f}"></div>
  <div class="dpb-h"><span class="dpb-type">{esc(typ)}형</span>평가 방식별 내재가치 <span style="font-weight:400">({esc(iv.get('model_reason', ''))})</span> · 방식 간 일치도 <span style="color:{conf_c}">{cf}</span></div>
  <div class="dpb-cards">
{cards}
  </div>
  <div class="dpb-h">분기별 내재가치와 월말 주가</div>
{chart}  <div class="dp-logic-chart-note">{esc(note)} 가중 내재가치는 방식별 하단·상단을 종목 유형에 따른 가중치로 평균한 값이다. 주가 예측이 아니라 재무제표로 추정한 기업 가치이며, 투자 권고가 아니다.</div>
</div>'''
    return box, js


# ── 페이지 ──
def page(t, m, f, q, peers):
    head, js_a, js_b = template_parts()
    try:
        ivb, ivjs = iv_box(t, m, f, q)
    except Exception as e:  # noqa: BLE001
        print(f'  내재가치 박스 실패 {t}: {type(e).__name__} {e}')
        ivb, ivjs = '', ''
    name = q['name']
    group = m['group']
    plabel = m.get('peer_label') or group  # 비교 대상 이름(세부 업종으로 좁힌 경우 그 이름)
    px = q['px']
    an = sorted(f['annual'])[-5:]
    qs = sorted(f['quarter'])[-8:]
    A = f['annual']
    Q = f['quarter']
    ttm = m['ttm']
    hi52, lo52 = q['hi52'], q['lo52']
    candles = q['candles']
    c_last = candles[-1] if candles else None
    # 52주 최고·최저 날짜(일봉 기준)
    yr = candles[-252:]
    hi_d = max(yr, key=lambda r: r['h']) if yr else None
    lo_d = min(yr, key=lambda r: r['l']) if yr else None
    ma = {n: (sum(r['c'] for r in candles[-n:]) / n if len(candles) >= n else None) for n in (5, 20, 60, 120)}
    from_hi = (px / hi52 - 1) * 100 if hi52 else None
    from_lo = (px / lo52 - 1) * 100 if lo52 else None
    upd = dt.date.today().isoformat()

    # FUND 데이터(템플릿 차트 함수가 쓰는 형식)
    fund = dict(cats=[fy(e) for e in an], rev=[A[e].get('rev') for e in an], oi=[A[e].get('oi') for e in an],
                nip=[A[e].get('ni') for e in an], qLabels=[ql(e) for e in qs],
                q={k: [Q[e].get(k) for e in qs] for k in ('rev', 'gp', 'oi', 'pretax', 'ni')},
                cfCats=[fy(e) for e in an], ocf=[A[e].get('ocf') for e in an], capex=[A[e].get('capex') for e in an],
                fcf=[(A[e]['ocf'] - A[e].get('capex', 0)) if A[e].get('ocf') is not None else None for e in an],
                buyback=[A[e].get('buyback') for e in an], div=[A[e].get('div') for e in an])
    candle_js = ',\n'.join(','.join("{d:'%s-%s-%s',o:%s,h:%s,l:%s,c:%s}" % (r['d'][:4], r['d'][4:6], r['d'][6:], r['o'], r['h'], r['l'], r['c'])
                                     for r in candles[i:i + 6]) for i in range(0, len(candles), 6))

    # 연간 요약
    la = an[-1] if an else None
    pa = an[-2] if len(an) >= 2 else None
    a1, a0 = (A[la] if la else {}), (A[pa] if pa else {})
    opm1 = a1['oi'] / a1['rev'] * 100 if a1.get('oi') is not None and a1.get('rev') else None
    opm0 = a0['oi'] / a0['rev'] * 100 if a0.get('oi') is not None and a0.get('rev') else None
    gpm1 = a1['gp'] / a1['rev'] * 100 if a1.get('gp') and a1.get('rev') else None
    rd1 = a1['rd'] / a1['rev'] * 100 if a1.get('rd') and a1.get('rev') else None
    rev_cagr = ((a1['rev'] / A[an[0]]['rev']) ** (1 / (len(an) - 1)) - 1) * 100 if len(an) > 1 and A[an[0]].get('rev') and a1.get('rev') else None

    def row(l, v, c=''):
        return f'<div class="dp-row2"><span class="l">{l}</span><span class="v {c}">{v}</span></div>'

    annual_rows_l = [row(f'{fy(la)} 매출액', f'{usd(a1.get("rev"))} ({chg(a0.get("rev"), a1.get("rev"))})', cls(a0.get('rev'), a1.get('rev'))),
                     row(f'{fy(la)} 영업이익', f'{usd(a1.get("oi"))} ({chg(a0.get("oi"), a1.get("oi"))})', cls(a0.get('oi'), a1.get('oi'))),
                     row(f'{fy(la)} 순이익', f'{usd(a1.get("ni"))} ({chg(a0.get("ni"), a1.get("ni"))})', cls(a0.get('ni'), a1.get('ni'))),
                     row('영업이익률', f'{pct(opm1, False)} (전년 {pct(opm0, False)})')]
    annual_rows_r = [row('매출총이익률', pct(gpm1, False)), row('연구개발비 비중', pct(rd1, False)),
                     row('희석 EPS', f'${a1["eps"]:.2f} ({chg(a0.get("eps"), a1.get("eps"))})' if a1.get('eps') is not None else '—', cls(a0.get('eps'), a1.get('eps'))),
                     row('5년 매출 연평균 성장률', pct(rev_cagr))]
    eps_cards = []
    for i, e in enumerate(an):
        v = A[e].get('eps')
        prev = A[an[i - 1]].get('eps') if i else None
        n = f'순이익 {usd(A[e].get("ni"))}' if i == 0 else (chg(prev, v) or '—')
        eps_cards.append(f'<div class="dp-eps-card{" now" if i == len(an) - 1 else ""}"><div class="dp-eps-y">{fy(e)}</div>'
                         f'<div class="dp-eps-v">{"$%.2f" % v if v is not None else "—"}</div><div class="dp-eps-n">{n}</div></div>')
    eps_flow = '\n        <div class="dp-arrow">→</div>\n        '.join(eps_cards)
    best = max(an, key=lambda e: A[e].get('oi') or -1e30) if an else None
    annual_ins = '아직 10-K(연간 보고서)를 내지 않았다. 분기 탭에서 10-Q 실적을 볼 수 있다.' if not an else (f'{fy(an[0])}~{fy(la)} 매출 {usd(A[an[0]].get("rev"))}→{usd(a1.get("rev"))}(연평균 {pct(rev_cagr)}), '
                  f'영업이익 {usd(A[an[0]].get("oi"))}→{usd(a1.get("oi"))}, 순이익 {usd(A[an[0]].get("ni"))}→{usd(a1.get("ni"))}. '
                  f'영업이익은 {fy(best)}({usd(A[best].get("oi"))})가 5년 중 최고. '
                  f'최근 회계연도 영업이익률 {pct(opm1, False)}(전년 {pct(opm0, False)}), 매출총이익률 {pct(gpm1, False)}.')

    # 분기 요약
    lq = qs[-1] if qs else None
    yq = next((e for e in qs if abs((dt.date.fromisoformat(lq) - dt.date.fromisoformat(e)).days - 364) < 15), None) if lq else None
    pq = qs[-2] if len(qs) >= 2 else None
    q1, q0, qp = (Q.get(lq, {}), Q.get(yq, {}), Q.get(pq, {}))
    qopm = q1['oi'] / q1['rev'] * 100 if q1.get('oi') is not None and q1.get('rev') else None
    quarter_rows_l = [row(f'{ql(lq)} 분기 매출액', f'{usd(q1.get("rev"))} (전년동기比 {chg(q0.get("rev"), q1.get("rev")) or "—"})', cls(q0.get('rev'), q1.get('rev'))),
                      row(f'{ql(lq)} 분기 영업이익', f'{usd(q1.get("oi"))} (전년동기比 {chg(q0.get("oi"), q1.get("oi")) or "—"})', cls(q0.get('oi'), q1.get('oi'))),
                      row(f'{ql(lq)} 분기 순이익', f'{usd(q1.get("ni"))} (전년동기比 {chg(q0.get("ni"), q1.get("ni")) or "—"})', cls(q0.get('ni'), q1.get('ni'))),
                      row('분기 영업이익률', pct(qopm, False))] if lq else []
    quarter_rows_r = [row('최근 4분기 매출(TTM)', usd(ttm.get('rev'))), row('최근 4분기 순이익(TTM)', usd(ttm.get('ni'))),
                      row('최근 4분기 희석 EPS', f'${ttm["eps"]:.2f}' if ttm.get('eps') is not None else '—'),
                      row(f'{m["bs_end"] and ql(m["bs_end"])} 부채비율', pct(m['debt_ratio'], False))]
    q_ins = ''
    if lq:
        q_ins = (f'최근 분기({ql(lq)} 결산) 매출 {usd(q1.get("rev"))}, 영업이익 {usd(q1.get("oi"))}로 1년 전보다 각각 '
                 f'{chg(q0.get("rev"), q1.get("rev")) or "—"}, {chg(q0.get("oi"), q1.get("oi")) or "—"}, 직전 분기 대비 '
                 f'{chg(qp.get("rev"), q1.get("rev")) or "—"}, {chg(qp.get("oi"), q1.get("oi")) or "—"}. 분기 영업이익률 {pct(qopm, False)}. '
                 f'최근 4분기 합산(TTM) 매출 {usd(ttm.get("rev"))}은 그 전 4분기보다 {pct(m["growth"])}.')

    # 투자지표 + 동종 비교
    P = peers  # [m dict...] 같은 그룹(자사 포함)
    def pr(k):
        return [(p['short'], p.get(k), p['ticker'] == t) for p in P]
    per, pbr, roe, opm, gr, fcfy = m['per'], m['pbr'], m['roe'], m['opm'], m['growth'], m['fcfy']
    oth = lambda k: [p.get(k) for p in P if p['ticker'] != t]
    eps_t = ttm.get('eps')
    eq = m['bs'].get('equity')
    bps = eq / m['shares'] if eq and m['shares'] else None
    dps_ttm = (abs(a1.get('div')) / m['shares']) if a1.get('div') and m['shares'] else None
    gauges = [
        gauge('per', 'PER (최근 4분기 EPS)', f'${px:,.2f} ÷ ${eps_t:.2f}' + (f' · {rel_txt(per, oth("per"))}' if per else '') if eps_t else '적자 또는 EPS 없음',
              f'{per:.1f}x' if per else '—', ('저(10x)', '적정(20x)', '고(35x)'), ((per or 0) - 10) / 25 * 100,
              (f'최근 4분기 이익 기준 {per:.1f}배. ' + rel_txt(per, oth('per')) + ' 고성장 기업은 PER이 높게 형성되므로 이익 성장률(매출성장률 탭)과 함께 본다.') if per else '최근 4분기 순이익이 적자라 PER을 계산할 수 없다.', True),
        gauge('pbr', 'PBR', f'시가총액 {usd(m["mcap"])} ÷ 자기자본 {usd(eq)}', f'{pbr:.2f}x' if pbr else '—', ('저(1x)', '적정(3x)', '고(10x)'),
              ((pbr or 0) - 1) / 9 * 100, f'장부가치 대비 {pbr:.1f}배. ' + rel_txt(pbr, oth('pbr')) + ' 자사주 매입이 많은 미국 기업은 자본이 줄어 PBR이 높게 나오는 경향이 있다.' if pbr else '자본잠식 또는 자료 없음.'),
        gauge('roe', 'ROE (최근 4분기)', f'순이익(TTM) {usd(ttm.get("ni"))} ÷ 평균 자기자본', pct(roe, False), ('저(0%)', '적정(15%)', '고(30%)'),
              (roe or 0) / 40 * 100, (f'자기자본으로 연 {roe:.1f}%를 번다. ' + rel_txt(roe, oth('roe'), unit='%p')) if roe is not None else '계산 불가.'),
        gauge('opm', '영업이익률 (최근 4분기)', f'영업이익 {usd(ttm.get("oi"))} ÷ 매출 {usd(ttm.get("rev"))} · 매출총이익률 {pct(m["gpm"], False)}', pct(opm, False),
              ('저(0%)', '적정(15%)', '고(40%)'), (opm or 0) / 50 * 100, (f'매출 100달러당 영업이익 {opm:.0f}달러. ' + rel_txt(opm, oth('opm'), unit='%p')) if opm is not None else '계산 불가.'),
        gauge('growth', '매출성장률 (최근 4분기, 전년 대비)', f'TTM 매출 {usd(ttm.get("rev"))} vs 직전 4분기 {usd(m["ttm_prev"].get("rev"))} · EPS 성장률 {pct(m["eps_growth"])}', pct(gr),
              ('저(-20%)', '적정(10%)', '고(+50%)'), ((gr or -20) + 20) / 70 * 100, (f'최근 4분기 매출이 1년 전 같은 기간보다 {gr:+.1f}%. ' + rel_txt(gr, oth('growth'), unit='%p')) if gr is not None else '분기 자료 부족.'),
        gauge('fcf', 'FCF 수익률', f'잉여현금흐름(TTM) {usd(m["fcf"])} = 영업현금흐름 {usd(m["ocf"])} − 설비투자 {usd(m["capex"])} · 시가총액 {usd(m["mcap"])}', pct(fcfy, False),
              ('저(0%)', '적정(4%)', '고(8%)'), (fcfy or 0) / 10 * 100,
              (f'시가총액 대비 연 {fcfy:.1f}%의 현금을 남긴다. ' + rel_txt(fcfy, oth('fcfy'), unit='%p') + (' 설비투자가 영업현금흐름보다 커 현금이 빠져나가는 중이다.' if (m['fcf'] or 0) < 0 else '')) if fcfy is not None else '현금흐름 자료 없음.'),
    ]
    xf = lambda v: f'{v:.1f}x'
    pf = lambda v: f'{v:.1f}%'
    peer_html = '\n'.join([
        peer_block('per', f'{plabel} PER 비교', pr('per'), xf), peer_block('pbr', f'{plabel} PBR 비교', pr('pbr'), xf),
        peer_block('roe', f'{plabel} ROE 비교', pr('roe'), pf), peer_block('opm', f'{plabel} 영업이익률 비교', pr('opm'), pf),
        peer_block('growth', f'{plabel} 매출성장률 비교', pr('growth'), pf), peer_block('fcf', f'{plabel} FCF 수익률 비교', pr('fcfy'), pf)])

    # 현금흐름·재무상태
    bs = m['bs']
    cf_rows_l = [row('영업현금흐름(TTM)', usd(m['ocf'])), row('설비투자(TTM)', usd(m['capex'])),
                 row('잉여현금흐름(TTM)', usd(m['fcf']), 'up' if (m['fcf'] or 0) >= 0 else 'dn'),
                 row(f'{fy(la)} 자사주 매입·배당', f'{usd(a1.get("buyback"))} · {usd(a1.get("div"))}')]
    cf_rows_r = [row(f'{ql(m["bs_end"])} 현금+단기투자', usd((bs.get('cash') or 0) + (bs.get('sti') or 0))),
                 row('차입금(장·단기)', usd(bs.get('debt_sum') or 0)),
                 row('순현금', usd(m['net_cash']), 'up' if (m['net_cash'] or 0) >= 0 else 'dn'),
                 row('부채비율(부채÷자본)', pct(m['debt_ratio'], False))] if m['bs_end'] else []
    capex_ratio = (m['capex'] / m['ocf'] * 100) if m['capex'] and m['ocf'] and m['ocf'] > 0 else None
    cf_ins = (f'최근 4분기 영업현금흐름 {usd(m["ocf"])} 중 {pct(capex_ratio, False)}를 설비투자에 썼고 잉여현금흐름은 {usd(m["fcf"])}. '
              f'{ql(m["bs_end"]) if m["bs_end"] else ""} 기준 순현금 {usd(m["net_cash"])}, 부채비율 {pct(m["debt_ratio"], False)}.')

    # 목표주가
    tgt = q['tgt']
    up = (tgt / px - 1) * 100 if tgt else None
    rec = q['rec']
    rec_txt = '—' if rec is None else ('강력 매수' if rec >= 4.5 else '매수' if rec >= 3.5 else '중립' if rec >= 2.5 else '매도')

    title = f'{name}({t}) 주가·재무 분석'
    head2 = head.replace('<meta name="viewport"', f'<title>{esc(title)}</title>\n<meta name="viewport"', 1)
    chg_v = q['chg'] or 0
    body = f'''<div class="dp">

<a class="dp-back" href="index.html">← 미국 시총 Top 100</a>

<header class="dp-head">
<div class="dp-title-row">
  <h1 class="dp-h1">{esc(name)}</h1>
  <span class="dp-ticker">{t}</span>
  <span class="dp-badge">{esc(q['exch'])} · {esc(group)}</span>
</div>
<div class="dp-price-row">
  <div class="dp-price">${px:,.2f}</div>
  <div class="dp-chg" style="color:var(--dp-{'up' if chg_v >= 0 else 'down'});">{'▲' if chg_v >= 0 else '▼'} {chg_v:+.2f}%</div>
  <div class="dp-date">{q['date'].replace('-', '.')} 종가 기준(미 동부)</div>
</div>
</header>

<div class="dp-stats">
  <div class="dp-stat"><div class="dp-stat-l">52주 최고</div><div class="dp-stat-v">${hi52:,.2f}</div></div>
  <div class="dp-stat"><div class="dp-stat-l">52주 최저</div><div class="dp-stat-v">${lo52:,.2f}</div></div>
  <div class="dp-stat"><div class="dp-stat-l">시가총액</div><div class="dp-stat-v">{usd(m['mcap'])}</div></div>
  <div class="dp-stat"><div class="dp-stat-l">고점 대비</div><div class="dp-stat-v" style="color:var(--dp-down);">{pct(from_hi)}</div></div>
</div>

<div class="dp-summary">
  <div class="dp-summary-l">한눈에 보기 (최근 4분기 합산 · SEC 공시 기준)</div>
  <div class="dp-share4" style="margin-top:8px;">
    <div class="dp-share"><div class="dp-share-l">매출(TTM)</div><div class="dp-share-v">{usd(ttm.get('rev'))}</div><div class="dp-share-s">전년 대비 {pct(m['growth'])}</div></div>
    <div class="dp-share"><div class="dp-share-l">영업이익률</div><div class="dp-share-v">{pct(opm, False)}</div><div class="dp-share-s">매출총이익률 {pct(m['gpm'], False)}</div></div>
    <div class="dp-share"><div class="dp-share-l">PER</div><div class="dp-share-v">{f'{per:.1f}배' if per else '—'}</div><div class="dp-share-s">EPS {f'${eps_t:.2f}' if eps_t is not None else '—'}</div></div>
    <div class="dp-share"><div class="dp-share-l">잉여현금흐름</div><div class="dp-share-v">{usd(m['fcf'])}</div><div class="dp-share-s">FCF 수익률 {pct(fcfy, False)}</div></div>
  </div>
  <div class="dp-logic-chart-note" style="margin-top:10px;">재무는 SEC EDGAR XBRL(10-K·10-Q) 원본 수치, 주가·목표가는 네이버증권 해외주식 기준. 최근 분기 결산일 {ql(lq) if lq else '—'}. 투자 권고가 아니다.</div>
</div>

{ivb}

<nav class="dp-sidenav" id="dpSidenav">
  <button type="button" data-id="tech" onclick="dpNavClick(event,'tech')">1. 기술적 분석</button>
  <button type="button" data-id="fund" onclick="dpNavClick(event,'fund')">2. 기본적 분석</button>
  <button type="button" data-id="valuation" onclick="dpNavClick(event,'valuation')">3. 투자지표</button>
  <button type="button" data-id="cash" onclick="dpNavClick(event,'cash')">4. 현금흐름·재무</button>
  <button type="button" data-id="consensus" onclick="dpNavClick(event,'consensus')">5. 목표주가</button>
</nav>

<!-- 1. 기술적 분석 -->
<div class="dp-acc" id="dpAcc-tech">
  <div class="dp-acc-body">
    <div id="usChartControls" class="kc-controls"></div>
    <svg id="usSvg" viewBox="0 0 720 240" width="100%" style="display:block;margin-bottom:16px;background:oklch(0.98 0.004 90);border-radius:10px;padding:4px;"></svg>
    <div class="dp-g2">
      <div>
        <div class="dp-secl">이동평균선 현황 ({c_last['d'][4:6]}/{c_last['d'][6:]} 기준)</div>
        {''.join(row(f'{n}일선 (${v:,.2f})', '가격 상회' if px >= v else '가격 하회', 'up' if px >= v else 'dn') for n, v in ma.items() if v)}
      </div>
      <div>
        <div class="dp-secl">핵심 가격대</div>
        {row('52주 최고', f"${hi52:,.2f}" + (f" ({hi_d['d'][2:4]}/{hi_d['d'][4:6]}/{hi_d['d'][6:]})" if hi_d and abs(hi_d['h'] - hi52) / hi52 < 0.01 else ''))}
        {row('고점 대비', pct(from_hi), 'dn')}
        {row('저점 대비', pct(from_lo), 'up')}
        {row('52주 최저', f"${lo52:,.2f}" + (f" ({lo_d['d'][2:4]}/{lo_d['d'][4:6]}/{lo_d['d'][6:]})" if lo_d and abs(lo_d['l'] - lo52) / lo52 < 0.01 else ''))}
      </div>
    </div>
  </div>
</div>

<!-- 2. 기본적 분석 -->
<div class="dp-acc" id="dpAcc-fund">
  <div class="dp-acc-body">
    <div class="dp-tab-row">
      <button class="dp-tab active" id="dpFundAnnualBtn" onclick="dpSetFundTab('annual')">연간(10-K) · {fy(la)}</button>
      <button class="dp-tab" id="dpFundQuarterBtn" onclick="dpSetFundTab('quarter')">분기(10-Q) · {ql(lq) if lq else '—'}</button>
    </div>
    <div id="dpFundAnnual">
      <div class="dp-secl">매출액 추이 (달러)</div>
      <svg id="fundAnnualChart" viewBox="0 0 680 150" width="100%" style="display:block;margin-bottom:16px;"></svg>
      <div class="dp-secl">영업이익·순이익 추이 (달러)</div>
      <svg id="fundAnnualChart2" viewBox="0 0 680 160" width="100%" style="display:block;margin-bottom:6px;"></svg>
      <div style="font-size:10.5px;color:var(--dp-text4);margin-bottom:16px;">* SEC 10-K 연결 기준 · FY는 회계연도 종료 연도 · 억=1억 달러, 조=1조 달러</div>
      <div class="dp-g2">
        <div>
          {''.join(annual_rows_l)}
        </div>
        <div>
          {''.join(annual_rows_r)}
        </div>
      </div>
      <div class="dp-secl">희석 EPS 5개년 추이 (주식분할 반영)</div>
      <style>@media (max-width:640px){{#dpFundAnnual .dp-eps-flow{{flex-wrap:wrap;}}#dpFundAnnual .dp-eps-card{{flex:1 1 28%;min-width:84px;}}#dpFundAnnual .dp-arrow{{display:none;}}}}</style>
      <div class="dp-eps-flow">
        {eps_flow}
      </div>
      <div class="dp-insight">
        <div class="dp-insight-t">연간 실적 핵심</div>
        <div class="dp-insight-b">{annual_ins}</div>
      </div>
    </div>
    <div id="dpFundQuarter" style="display:none;">
      <div class="dp-secl">분기별 실적 ({len(qs)}개 분기, {ql(qs[0]) if qs else ''}~{ql(lq) if lq else ''} 결산)</div>
      <nav class="dp-sidenav dp-metric-nav" id="dpQtrMetricNav">
        <button type="button" data-qm="rev" class="active" onclick="dpShowQtrMetric('rev',this)">매출액</button>
        <button type="button" data-qm="gp" onclick="dpShowQtrMetric('gp',this)">매출총이익</button>
        <button type="button" data-qm="oi" onclick="dpShowQtrMetric('oi',this)">영업이익</button>
        <button type="button" data-qm="pretax" onclick="dpShowQtrMetric('pretax',this)">세전이익</button>
        <button type="button" data-qm="ni" onclick="dpShowQtrMetric('ni',this)">순이익</button>
      </nav>
      <div id="fundQtrChartTitle" style="font-size:11px;font-weight:700;color:var(--dp-text3);margin-bottom:4px;">매출액 — 분기 추이</div>
      <svg id="fundQtrChart" viewBox="0 0 680 190" width="100%" style="display:block;margin-bottom:6px;"></svg>
      <div style="font-size:10.5px;color:var(--dp-text4);margin-bottom:16px;">* SEC 10-Q 3개월 단독 실적. 회계연도 4분기는 10-K 연간 실적에서 1~3분기를 뺀 값. 분기 이름은 결산 연·월, 아래 ▲▼는 전년 동기 대비.</div>
      <div class="dp-g2">
        <div>
          {''.join(quarter_rows_l)}
        </div>
        <div>
          {''.join(quarter_rows_r)}
        </div>
      </div>
      <div class="dp-insight">
        <div class="dp-insight-t">분기 실적 핵심</div>
        <div class="dp-insight-b">{q_ins}</div>
      </div>
    </div>
  </div>
</div>

<!-- 3. 투자지표 -->
<div class="dp-acc" id="dpAcc-valuation">
  <div class="dp-acc-body">
    <div class="dp-share4">
      <div class="dp-share"><div class="dp-share-l">EPS(TTM)</div><div class="dp-share-v">{f'${eps_t:.2f}' if eps_t is not None else '—'}</div><div class="dp-share-s">전년 대비 {pct(m['eps_growth'])}</div></div>
      <div class="dp-share"><div class="dp-share-l">BPS</div><div class="dp-share-v">{f'${bps:.2f}' if bps else '—'}</div><div class="dp-share-s">{ql(m['bs_end']) if m['bs_end'] else ''} 말</div></div>
      <div class="dp-share"><div class="dp-share-l">주당 배당({fy(la)})</div><div class="dp-share-v">{f'${dps_ttm:.2f}' if dps_ttm else '없음'}</div><div class="dp-share-s">{f'배당수익률 {dps_ttm / px * 100:.2f}%' if dps_ttm else ''}</div></div>
      <div class="dp-share"><div class="dp-share-l">발행주식</div><div class="dp-share-v">{f"{m['shares'] / 1e8:,.1f}억 주" if m['shares'] else '—'}</div><div class="dp-share-s">{f.get('shares_date', '')} 기준</div></div>
    </div>
    <nav class="dp-sidenav dp-metric-nav" id="dpMetricNav">
      <button type="button" data-metric="per" class="active" onclick="dpShowMetricChart('per',this)">PER</button>
      <button type="button" data-metric="pbr" onclick="dpShowMetricChart('pbr',this)">PBR</button>
      <button type="button" data-metric="roe" onclick="dpShowMetricChart('roe',this)">ROE</button>
      <button type="button" data-metric="opm" onclick="dpShowMetricChart('opm',this)">영업이익률</button>
      <button type="button" data-metric="growth" onclick="dpShowMetricChart('growth',this)">매출성장률</button>
      <button type="button" data-metric="fcf" onclick="dpShowMetricChart('fcf',this)">FCF 수익률</button>
    </nav>
    <div class="dp-metrics-detail">
      <div class="dp-metrics-detail-left">
{chr(10).join(gauges)}
      </div>
      <div class="dp-metrics-detail-right" id="dpMetricChartPanel">
        <div class="dp-metrics-right-h" id="dpMetricChartTitle">{esc(plabel)} PER 비교</div>
        <svg id="dpMetricChart" viewBox="0 0 300 240" width="100%" style="display:block;"></svg>
      </div>
    </div>
    <div id="dpPeerDataSource" style="display:none;">
{peer_html}
    </div>
    <div style="font-size:10.5px;color:var(--dp-text4);margin-top:8px;">비교 그룹: {esc(', '.join(p['name'] for p in P))} · 모두 최근 4분기(TTM) SEC 공시 기준 · {upd} 계산</div>
  </div>
</div>

<!-- 4. 현금흐름·재무 -->
<div class="dp-acc" id="dpAcc-cash">
  <div class="dp-acc-body">
    <div class="dp-secl">영업현금흐름·설비투자·잉여현금흐름 (연간, 달러)</div>
    <svg id="cfChart" viewBox="0 0 680 170" width="100%" style="display:block;margin-bottom:6px;"></svg>
    <div style="font-size:10.5px;color:var(--dp-text4);margin-bottom:16px;">* 막대: 영업현금흐름(회색)·설비투자(보라) · 선: 잉여현금흐름(영업현금흐름−설비투자)</div>
    <div class="dp-g2">
      <div>
        {''.join(cf_rows_l)}
      </div>
      <div>
        {''.join(cf_rows_r)}
      </div>
    </div>
    <div class="dp-insight">
      <div class="dp-insight-t">현금흐름·재무 핵심</div>
      <div class="dp-insight-b">{cf_ins}</div>
    </div>
  </div>
</div>

<!-- 5. 목표주가 -->
<div class="dp-acc" id="dpAcc-consensus">
  <div class="dp-acc-body">
    <div class="dp-share4">
      <div class="dp-share"><div class="dp-share-l">평균 목표가</div><div class="dp-share-v">{f'${tgt:,.2f}' if tgt else '—'}</div><div class="dp-share-s">현재가 대비 {pct(up)}</div></div>
      <div class="dp-share"><div class="dp-share-l">최고 목표가</div><div class="dp-share-v">{f"${q['tgt_hi']:,.2f}" if q['tgt_hi'] else '—'}</div><div class="dp-share-s"></div></div>
      <div class="dp-share"><div class="dp-share-l">최저 목표가</div><div class="dp-share-v">{f"${q['tgt_lo']:,.2f}" if q['tgt_lo'] else '—'}</div><div class="dp-share-s"></div></div>
      <div class="dp-share"><div class="dp-share-l">투자의견 평균</div><div class="dp-share-v">{f'{rec:.2f}' if rec else '—'}</div><div class="dp-share-s">{rec_txt} (5점 만점)</div></div>
    </div>
    <div style="font-size:10.5px;color:var(--dp-text4);margin-top:8px;">네이버증권 해외주식 컨센서스({q['tgt_date'] or ''} 기준). 주가가 급변하면 목표가가 늦게 따라와 괴리가 커 보일 수 있다.</div>
  </div>
</div>

</div>
'''
    script = f'''<script>
const SECTION_IDS = ['tech','fund','valuation','cash','consensus'];
let _dpTechDrawn = false, _dpAnnualDrawn = false, _dpQtrDrawn = false, _dpCashDrawn = false; let _dpMetricChartInit = false;
{ivjs}
function dpEnsureLazyDraw(id) {{
  if (id === 'tech' && !_dpTechDrawn) {{
    _dpTechDrawn = true;
    renderCandleChart({{svgId:'usSvg', controlsId:'usChartControls', data: data, fmtValue: v => '$' + v.toLocaleString('en-US', {{minimumFractionDigits:2, maximumFractionDigits:2}}), unit: ''}});
  }}
  if (id === 'fund' && !_dpAnnualDrawn) {{ _dpAnnualDrawn = true; drawAnnualChart(); }}
  if (id === 'cash' && !_dpCashDrawn) {{ _dpCashDrawn = true; drawCfChart(); }}
  if (id === 'valuation' && !_dpMetricChartInit) {{
    _dpMetricChartInit = true;
    dpParsePeerData();
    dpShowMetricChart('per', document.querySelector('#dpMetricNav button'));
  }}
}}
{js_a}
const FUND={json.dumps(fund, ensure_ascii=False)};
{js_b}
function drawCfChart(){{
  const svg=document.getElementById('cfChart'); if(!svg) return; svg.innerHTML='';
  const W=680,H=170,pL=24,pR=24,pT=22,pB=26, cats=FUND.cfCats, n=cats.length;
  const all=[...FUND.ocf,...FUND.capex.map(v=>v==null?null:v),...FUND.fcf].filter(v=>v!=null);
  const u=fundUnit(all), [lo,hi]=fundRange(all,0.2), cH=H-pT-pB, py=v=>pT+cH*(1-(v-lo)/(hi-lo));
  fundAxis(svg,W,pL,pR,py,lo,hi);
  const gw=(W-pL-pR)/n, bw=Math.min(gw*0.22,30), pts=[];
  cats.forEach((c,i)=>{{
    const gx=pL+i*gw+gw/2;
    [[FUND.ocf[i],'#8B93A0',-1],[FUND.capex[i],'#7C5CBF',1]].forEach(([v,col,s])=>{{
      if(v==null) return; const x=gx+s*bw*0.55-bw/2, y0=py(0), y1=py(v);
      svg.appendChild(svgEl('rect',{{x,y:Math.min(y0,y1),width:bw,height:Math.max(1,Math.abs(y1-y0)),fill:col,rx:2}}));
      const t=svgEl('text',{{x:x+bw/2,y:Math.min(y0,y1)-4,'text-anchor':'middle','font-size':8.5,fill:col,'font-weight':700}}); t.textContent=fundFmt(v,u); svg.appendChild(t);
    }});
    if(FUND.fcf[i]!=null) pts.push([gx,py(FUND.fcf[i]),FUND.fcf[i]]);
    const t2=svgEl('text',{{x:gx,y:H-pB+13,'text-anchor':'middle','font-size':10,fill:'oklch(0.5 0.02 260)'}}); t2.textContent=c; svg.appendChild(t2);
  }});
  const col='#1D9E75';
  if(pts.length>1) svg.appendChild(svgEl('polyline',{{points:pts.map(p=>p[0]+','+p[1]).join(' '),fill:'none',stroke:col,'stroke-width':2.5}}));
  pts.forEach(p=>{{ svg.appendChild(svgEl('circle',{{cx:p[0],cy:p[1],r:4,fill:col}})); }});
  [['#8B93A0','영업현금흐름'],['#7C5CBF','설비투자'],[col,'잉여현금흐름']].forEach((l,i)=>{{ const lx=pL+i*100;
    svg.appendChild(svgEl('rect',{{x:lx,y:2,width:9,height:9,fill:l[0],rx:2}}));
    const t=svgEl('text',{{x:lx+12,y:10,'font-size':9,fill:'oklch(0.5 0.02 260)'}}); t.textContent=l[1]; svg.appendChild(t); }});
  addChartExpandButton(svg);
}}
const data=[
{candle_js}
];
window.addEventListener('DOMContentLoaded', () => {{ const h = location.hash.slice(1); dpNavClick(null, SECTION_IDS.includes(h) ? h : 'tech'); if (h === 'quarter') {{ dpNavClick(null, 'fund'); dpSetFundTab('quarter'); }} }});
</script>
'''
    return head2 + body + script


def index_page(all_m, qd=None):
    qs = (qd or {}).get('stocks', {})
    head, _, _ = template_parts()
    head = head.replace('<meta name="viewport"', '<title>미국 AI·데이터센터 종목</title>\n<meta name="viewport"', 1)
    def qcell(t):
        e = qs.get(t)
        if not e:
            return '—'
        if not e.get('published'):
            return '<span style="color:var(--dp-text4);font-size:11.5px;">평가 보류</span>'
        return f'<b>{e["score"]:.1f}</b> <span style="color:var(--dp-text4);font-size:11px;">{e["rank"]}위</span>'
    secs = []
    pub = sorted((x for x in qs.items() if x[1].get('published')), key=lambda x: x[1]['rank'])
    if pub:
        n = (qd or {}).get('normalization', {}).get('universe_count')
        li = ''.join(f'<div class="dp-row2"><span class="l">{e["rank"]}. <a href="{t}.html"><b>{esc(e["name"])}</b></a> '
                     f'<span style="color:var(--dp-text4);font-size:11px;">{t} · {esc(e["group"])}</span></span>'
                     f'<span class="v">{e["score"]:.1f} · {esc(e["grade"])}</span></div>' for t, e in pub[:10])
        secs.append(f'<div class="dp-summary" style="margin-top:14px;"><div class="dp-summary-l">통합 매력도 상위 10 (비교 가능 {n}개 종목)</div>{li}'
                    f'<div class="dp-logic-chart-note" style="margin-top:8px;">{esc((qd or {}).get("help", ""))}</div></div>')
    for g, ts in GROUPS.items():
        rows = []
        for t in ts:
            m = all_m.get(t)
            if not m:
                continue
            c = m['chg'] or 0
            nm = (f'<a href="{t}.html"><b>{esc(m["name"])}</b></a>' if not m.get('excluded') else f'<b>{esc(m["name"])}</b>')
            ex = f'<div style="font-size:10.5px;color:var(--dp-text4);">{esc(m["excluded"])} — 페이지 없음</div>' if m.get('excluded') else ''
            rows.append(f'<tr><td class="dp-cons-td">{nm} <span style="color:var(--dp-text4);font-size:11px;">{t}</span>{ex}</td>'
                        f'<td class="dp-cons-td" style="text-align:right;">${m["px"]:,.2f}</td>'
                        f'<td class="dp-cons-td" style="text-align:right;color:var(--dp-{"up" if c >= 0 else "down"});">{c:+.2f}%</td>'
                        f'<td class="dp-cons-td" style="text-align:right;">{usd(m["mcap"])}</td>'
                        f'<td class="dp-cons-td" style="text-align:right;">{f"{m[chr(112)+chr(101)+chr(114)]:.1f}" if m["per"] else "—"}</td>'
                        f'<td class="dp-cons-td" style="text-align:right;">{pct(m["opm"], False)}</td>'
                        f'<td class="dp-cons-td" style="text-align:right;">{pct(m["growth"])}</td>'
                        f'<td class="dp-cons-td" style="text-align:right;">{qcell(t)}</td></tr>')
        if rows:
            secs.append(f'<div class="dp-secl" style="margin-top:18px;">{esc(g)}</div>\n<div style="overflow-x:auto;"><table style="width:100%;border-collapse:collapse;font-size:13px;table-layout:fixed;min-width:640px;">'
                        '<colgroup><col style="width:28%"><col style="width:11%"><col style="width:9%"><col style="width:14%"><col style="width:7%"><col style="width:10%"><col style="width:10%"><col style="width:11%"></colgroup>'
                        '<thead><tr><th class="dp-cons-td" style="text-align:left;">종목</th><th class="dp-cons-td" style="text-align:right;">주가</th>'
                        '<th class="dp-cons-td" style="text-align:right;">등락</th><th class="dp-cons-td" style="text-align:right;">시가총액</th>'
                        '<th class="dp-cons-td" style="text-align:right;">PER</th><th class="dp-cons-td" style="text-align:right;">영업이익률</th>'
                        '<th class="dp-cons-td" style="text-align:right;">매출성장률</th><th class="dp-cons-td" style="text-align:right;">통합 매력도</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')
    d = max((m['date'] for m in all_m.values()), default='')
    return head + f'''<div class="dp">
<a class="dp-back" href="../index.html">← 홈으로</a>
<header class="dp-head"><div class="dp-title-row"><h1 class="dp-h1">미국 AI·데이터센터 종목</h1></div>
<div class="dp-price-row"><div class="dp-date">{d.replace('-', '.')} 종가 기준 · 재무는 SEC EDGAR 공시(최근 4분기 합산)</div></div></header>
{chr(10).join(secs)}
<div style="font-size:10.5px;color:var(--dp-text4);margin-top:14px;">PER·영업이익률·매출성장률은 최근 4분기(TTM) 기준. 분기 공시가 없는 외국 기업(20-F)은 최근 연간 기준. 투자 권고가 아니다.</div>
</div>
'''


def build_top100():
    """시총 Top 100 중 상세페이지가 없는 미국 기업의 상세 보고서를 만든다(--top100).
    기존 AI·데이터센터 페이지·metrics.json·qri.json은 건드리지 않고, 결과는 data/top100_details.json에 남긴다."""
    import top100
    snap = json.load(open(os.path.join(HERE, 'data', 'top100.json'), encoding='utf-8'))
    top100.validate_snapshot(snap)
    plan = top100_plan(snap['stocks'])
    built, status = {}, {}
    for p in plan:
        t = p['ticker']
        if p['skip']:
            status[t] = {'status': '보류', 'reason': p['skip']}
            continue
        try:
            m, f, q = metrics(p['sec'], p['company_cap'], t, p['group'])
        except Exception as e:  # noqa: BLE001
            status[t] = {'status': '보류', 'reason': f'데이터 수집 실패: {type(e).__name__} {e}'}
            continue
        problem = top100_gate(m, f, p['company_cap'])
        if problem:
            status[t] = {'status': '보류', 'reason': problem}
            continue
        built[t] = (m, f, q)
        m['industry'] = p['industry']
        status[t] = {'status': '기존 페이지' if not p['build_page'] else '대기'}
    for p in plan:
        t = p['ticker']
        if not p['build_page'] or t not in built:
            continue
        group = [built[x['ticker']][0] for x in plan if x['group'] == p['group'] and x['ticker'] in built]
        m, f, q = built[t]
        peers, industry = peer_set(group, t, p['industry'])
        m['peer_label'] = f"{INDUSTRY_KO.get(industry, industry)}" if industry else None
        try:
            out = page(t, m, f, q, peers)
        except Exception as e:  # noqa: BLE001
            status[t] = {'status': '보류', 'reason': f'페이지 생성 실패: {type(e).__name__} {e}'}
            continue
        open(os.path.join(HERE, f'{t}.html'), 'w', encoding='utf-8', newline='\r\n').write(out)
        status[t] = {'status': '생성'}
        print('wrote', t)
    saved = {t: {k: v for k, v in b[0].items() if k not in ('ttm', 'ttm_prev', 'bs')} for t, b in built.items()}
    out = dict(generated_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), as_of_date=snap['as_of_date'],
               status=status, metrics=saved)
    json.dump(out, open(os.path.join(HERE, 'data', 'top100_details.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1, default=str)
    top100.write_index(HERE)
    for t, s in status.items():
        if s['status'] == '보류':
            print(f"보류 {t}: {s['reason']}")


def main():
    if '--top100' in sys.argv[1:]:
        build_top100()
        return
    want = [a.upper() for a in sys.argv[1:] if not a.startswith('-')] or [t for ts in GROUPS.values() for t in ts]
    os.makedirs(os.path.join(HERE, 'data'), exist_ok=True)
    mp = os.path.join(HERE, 'data', 'metrics.json')
    saved = json.load(open(mp, encoding='utf-8')) if os.path.exists(mp) else {}
    built = {}
    need = sorted({p for t in want for p in GROUPS.get(GROUP_OF.get(t, ''), [t])} | set(want))
    for t in need:
        if t in EXCLUDE:
            try:
                q = quote(t)
                saved[t] = dict(ticker=t, group=GROUP_OF.get(t, ''), name=q['name'], px=q['px'], chg=q['chg'], date=q['date'],
                                mcap=mcap_num(q['mcap_naver']), per=None, opm=None, growth=None, excluded=EXCLUDE[t])
            except Exception as e:  # noqa: BLE001
                print(f'SKIP {t}: {e}')
            continue
        try:
            m, f, q = metrics(t)
            built[t] = (m, f, q)
            saved[t] = {k: v for k, v in m.items() if k not in ('ttm', 'ttm_prev', 'bs')}
            saved[t].pop('excluded', None)
            print(f'{t}: PER {m["per"] and round(m["per"], 1)} 영업이익률 {m["opm"] and round(m["opm"], 1)} 성장률 {m["growth"] and round(m["growth"], 1)} FCF수익률 {m["fcfy"] and round(m["fcfy"], 2)}')
        except Exception as e:  # noqa: BLE001
            print(f'SKIP {t}: {type(e).__name__} {e}')
    for t in want:
        if t not in built:
            continue
        m, f, q = built[t]
        peers = [built[p][0] for p in GROUPS.get(GROUP_OF.get(t, ''), [t]) if p in built]
        out = page(t, m, f, q, peers)
        saved[t]['iv'] = m.get('iv')   # 미국 목록(top100.write_index)의 내재가치 열
        open(os.path.join(HERE, f'{t}.html'), 'w', encoding='utf-8', newline='\r\n').write(out)
        print('wrote', t)
    json.dump(saved, open(mp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    qp = os.path.join(HERE, 'data', 'qri.json')
    if not [a for a in sys.argv[1:] if not a.startswith('-')]:  # 전체 실행일 때만 통합 매력도 재계산(모집단 전체 필요)
        import qri
        res = qri.build({t: b[0] for t, b in built.items()}, built)
        json.dump(res, open(qp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        pub = sorted((s for s in res['stocks'].items() if s[1]['published']), key=lambda s: s[1]['rank'])
        print(f"QRI 모집단 {res['normalization']['universe_count']}, 게시 {len(pub)}, 보류 {len(res['stocks']) - len(pub)}: "
              + ', '.join(f"{k} {v['score']}" for k, v in pub))
        for k, v in res['stocks'].items():
            if not v['published']:
                print(f"  보류 {k}: {' / '.join(v['reasons'][:2])}")
    qd = json.load(open(qp, encoding='utf-8')) if os.path.exists(qp) else {}
    if os.path.exists(os.path.join(HERE, 'data', 'top100.json')):
        # 미국 홈은 시총 Top 100 스냅샷(top100.py)으로 렌더링한다. 단일 종목 실행도 목록을 줄이지 않는다.
        import top100
        top100.write_index(HERE)
    else:
        open(os.path.join(HERE, 'index.html'), 'w', encoding='utf-8', newline='\r\n').write(index_page(saved, qd))


if __name__ == '__main__':
    main()
