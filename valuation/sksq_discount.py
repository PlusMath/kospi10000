"""SK스퀘어 페이지 'SK하이닉스 지분가치 대비 할인율' 칸을 매일 다시 계산하고 1년 추이 그래프를 그린다.

할인율 = SK스퀘어 시가총액 ÷ (보유 SK하이닉스 주식 수 × SK하이닉스 종가) − 1
- 시세: 네이버 일별 종가(두 종목 모두)
- SK스퀘어 유통주식 수(자사주 제외)·보유 하이닉스 주식 수: DART 캐시(valuation/.cache/shr, inv — 내재가치 일일 배치가 갱신)
  날짜마다 그 날 이전 가장 최근 보고서 기준값을 쓴다(자사주 소각 반영).
- 포트폴리오사 가치·순부채는 넣지 않은 단순 비교.
그래프는 정적 SVG로 페이지 안 <!-- sksq-disc:start/end --> 사이에 넣는다(다시 돌리면 교체).

사용: python valuation/sksq_discount.py [--dry]
"""
import datetime as dt, json, os, re, statistics as st, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
PAGE = 'stocks/003_402340.html'
CACHE = os.path.join('valuation', '.cache')
PERIOD_END = {'11013': '03-31', '11012': '06-30', '11014': '09-30', '11011': '12-31'}
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'


def daily(code, start, end):
    url = (f'https://api.stock.naver.com/chart/domestic/item/{code}/day'
           f'?startDateTime={start:%Y%m%d}0000&endDateTime={end:%Y%m%d}2359')
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=20) as r:
        j = json.loads(r.read().decode('utf-8'))
    return {x['localDate']: float(x['closePrice']) for x in j if x.get('closePrice')}


def num(s):
    try:
        return float(str(s).replace(',', ''))
    except ValueError:
        return None


def series(path, pick):
    """DART 캐시 {YYYY_rc: {list}} → [(기준일 'YYYYMMDD', 값)] 오름차순."""
    d = json.load(open(path, encoding='utf-8'))
    out = []
    for k, v in d.items():
        y, rc = k.split('_')
        val = pick((v or {}).get('list') or [])
        if val:
            out.append((y + PERIOD_END[rc].replace('-', ''), val))
    return sorted(out)


def at(ser, day):
    v = ser[0][1]
    for d, x in ser:
        if d <= day:
            v = x
    return v


def shares_out(rows):
    """보통주 유통주식 수(자사주 제외). 보통주 행이 없을 때만 합계."""
    for want in ('보통', '합계'):
        for x in rows:
            if (x.get('se') or '').strip().startswith(want) and num(x.get('distb_stock_co')):
                return num(x['distb_stock_co'])


def hynix_held(rows):
    for x in rows:
        if '하이닉스' in (x.get('inv_prm') or '') and num(x.get('trmend_blce_qy')):
            return num(x['trmend_blce_qy'])


# ── 지주사 비교: 시총 ÷ 상장 자회사 지분 시가 합계 − 1 ──
# 타법인 출자현황(inv 캐시)의 회사명 → 상장 종목코드. DART 회사명은 '에스케이…㈜' 같은 한글 표기라 바꿔서 맞춘다.
PFX = [('에스케이', 'SK'), ('엘지', 'LG'), ('씨제이', 'CJ'), ('지에스', 'GS'), ('엘에스', 'LS'), ('에이치디', 'HD'),
       ('케이티', 'KT'), ('에이치엘', 'HL'), ('디비', 'DB'), ('케이씨씨', 'KCC'), ('오씨아이', 'OCI')]
PEER_MAX = 6          # 차트에 넣을 비교 지주사 수(시총 큰 순)
PEER_MIN_LISTED = 0.8  # 상장 자회사 지분가치가 시총의 80% 이상인 지주사만(비상장 비중이 크면 이 비교가 맞지 않음)


def norm(s):
    s = re.sub(r'\(주\)|㈜|주식회사|\s|\(.*?\)', '', s or '')
    s = re.sub(r'보통주$', '', s).replace('생명보험', '생명').replace('화재해상보험', '화재').upper()
    for a, b in PFX:
        if s.startswith(a):
            s = b + s[len(a):]
    return s


def last_close(code, day):
    end = dt.datetime.strptime(day, '%Y%m%d').date()
    p = daily(code, end - dt.timedelta(days=10), end)
    return p.get(day)


def holdco_peers(day):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fetch
    cm = fetch.corp_map()['map']
    names = {}
    for code, (_, nm) in cm.items():
        if re.fullmatch(r'\d{5}[0-9A-Z]|\d{4}[0-9A-Z]0', code) and code.endswith('0'):
            names.setdefault(norm(nm), code)
    iscore = json.load(open(os.path.join('data', 'integrated_score.json'), encoding='utf-8-sig'))['stocks']
    out = []
    for h, v in iscore.items():
        if v.get('industry') != '지주·복합기업' or v.get('preferred') or h == '402340':
            continue
        ip, sp = os.path.join(CACHE, 'inv', f'{h}.json'), os.path.join(CACHE, 'shr', f'{h}.json')
        if not (os.path.exists(ip) and os.path.exists(sp)):
            continue
        inv = json.load(open(ip, encoding='utf-8'))
        ks = [k for k, x in inv.items() if x.get('status') == '000']
        if not ks:
            continue
        held = {}
        for x in inv[max(ks)]['list']:
            c = names.get(norm(x.get('inv_prm')))
            q = num(x.get('trmend_blce_qy'))
            if c and q and c != h:
                held[c] = held.get(c, 0) + q
        so = next((s for _, s in reversed(series(sp, shares_out))), None)
        p = last_close(h, day)
        if not held or not so or not p:
            continue
        val = 0
        for c, q in held.items():
            pc = last_close(c, day)
            val += q * (pc or 0)
        mcap = so * p
        if val and val >= mcap * PEER_MIN_LISTED:
            out.append(dict(name=v['name'], mcap=mcap, disc=(mcap / val - 1) * 100))
    return sorted(out, key=lambda x: -x['mcap'])[:PEER_MAX]


def peer_block(self_disc, peers):
    rows = [dict(name='SK스퀘어', val=self_disc, self=True)] + [dict(name=p['name'], val=p['disc'], self=False) for p in peers]
    rows.sort(key=lambda r: -abs(r['val']))
    mx = max(abs(r['val']) for r in rows) or 1
    body = '\n'.join(
        f'      <div class="dp-peercmp-row{" self" if r["self"] else ""}">\n'
        f'        <div class="dp-peercmp-name">{r["name"]}</div>\n'
        f'        <div class="dp-peercmp-track"><div class="dp-peercmp-fill" style="width:{max(4, round(abs(r["val"]) / mx * 100))}%;"></div></div>\n'
        f'        <div class="dp-peercmp-val">{r["val"]:.2f}%</div>\n      </div>' for r in rows)
    return ('<!-- dp-peercmp-m3:start -->\n    <div class="dp-peercmp">\n'
            '      <div class="dp-peercmp-h">지주사 상장 자회사 지분가치 대비 할인율 비교</div>\n'
            f'{body}\n    </div>\n    <!-- dp-peercmp-m3:end -->')


def chart(pts, label='SK하이닉스 지분가치 대비 할인율 1년 추이', avg_txt='1년 평균'):
    """pts: [(date 'YYYYMMDD', 할인율%)] → 반응형 SVG(테마 색 변수 사용)."""
    W, H, pL, pR, pT, pB = 400, 190, 34, 44, 12, 22
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    lo, hi = lo - span * 0.08, hi + span * 0.08
    n = len(pts)
    x = lambda i: pL + (W - pL - pR) * i / (n - 1)
    y = lambda v: pT + (H - pT - pB) * (hi - v) / (hi - lo)
    step = next(s for s in (2, 5, 10, 20, 25, 50) if (hi - lo) / s <= 5)
    g = []
    t = (int(lo // step) + 1) * step
    while t < hi:
        g.append(f'<line x1="{pL}" x2="{W - pR}" y1="{y(t):.1f}" y2="{y(t):.1f}" stroke="var(--dp-border)" stroke-width="1"'
                 f'{" stroke-dasharray=&quot;4 3&quot;" if t == 0 else ""}/>'
                 f'<text x="{pL - 6}" y="{y(t) + 3.5:.1f}" text-anchor="end" font-size="10" fill="var(--dp-text4)">{t:+d}%</text>'.replace('+0%', '0%'))
        t += step
    seen = set()
    for i, (d, _) in enumerate(pts):
        m = d[:6]
        if m not in seen and d[6:] <= '07' and 0 < i < n - 8 and (n < 160 or int(m[4:]) % 2 == 1):
            seen.add(m)
            g.append(f'<text x="{x(i):.1f}" y="{H - 8}" text-anchor="middle" font-size="10" fill="var(--dp-text4)">{d[2:4]}.{d[4:6]}</text>')
    path = ' '.join(f'{"M" if i == 0 else "L"}{x(i):.1f},{y(v):.1f}' for i, (_, v) in enumerate(pts))
    avg = st.mean(vals)
    g.append(f'<line x1="{pL}" x2="{W - pR}" y1="{y(avg):.1f}" y2="{y(avg):.1f}" stroke="var(--dp-text4)" stroke-width="1" stroke-dasharray="2 3"/>'
             f'<text x="{pL + 4}" y="{y(avg) - 4:.1f}" font-size="10" fill="var(--dp-text4)">{avg_txt} {avg:.1f}%</text>')
    g.append(f'<path d="{path}" fill="none" stroke="var(--dp-accent)" stroke-width="2" stroke-linejoin="round"/>')
    lv = pts[-1][1]
    g.append(f'<circle cx="{x(n - 1):.1f}" cy="{y(lv):.1f}" r="3.5" fill="var(--dp-accent)"/>'
             f'<text x="{x(n - 1) + 6:.1f}" y="{y(lv) + 4:.1f}" font-size="11" font-weight="800" fill="var(--dp-accent)">{lv:.1f}%</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="{label}" '
            f'style="display:block;margin-top:6px;">{"".join(g)}</svg>')


def main():
    dry = '--dry' in sys.argv
    end = dt.date.today()
    start = end - dt.timedelta(days=372)
    sq, hx = daily('402340', start, end), daily('000660', start, end)
    shr = series(os.path.join(CACHE, 'shr', '402340.json'), shares_out)
    inv = series(os.path.join(CACHE, 'inv', '402340.json'), hynix_held)
    if not sq or not hx or not shr or not inv:
        print('ERROR 시세 또는 DART 캐시 없음 — 중단')
        sys.exit(1)
    days = sorted(d for d in sq if d in hx)
    last = days[-1]
    days = [d for d in days if d >= f'{dt.datetime.strptime(last, "%Y%m%d").date() - dt.timedelta(days=365):%Y%m%d}']
    pts = [(d, (sq[d] * at(shr, d) / (at(inv, d) * hx[d]) - 1) * 100) for d in days]
    cur = pts[-1][1]
    vals = [v for _, v in pts]
    avg, mn, mx = st.mean(vals), min(pts, key=lambda p: p[1]), max(pts, key=lambda p: p[1])
    held, so = at(inv, last), at(shr, last)
    stake, mcap = held * hx[last] / 1e12, so * sq[last] / 1e12
    fd = lambda d: f'{d[2:4]}/{d[4:6]}/{d[6:]}'

    raw = open(PAGE, 'rb').read().decode('utf-8')
    crlf = '\r\n' in raw
    t = raw.replace('\r\n', '\n')
    m = re.search(r'<div class="dp-gauge dp-metric-detail[^"]*" data-metric="m3">', t)
    if not m:
        print('ERROR m3 칸 없음')
        sys.exit(1)
    a = m.end()
    b = t.index('<div class="dp-insight"', a)
    width = max(2, min(100, round(abs(cur) / 60 * 100)))
    head = (f'\n              <div class="dp-gauge-h"><span>SK하이닉스 지분가치 대비 할인율</span><span>{cur:.1f}%</span></div>\n'
            f'              <div class="dp-gauge-track"><div class="dp-gauge-fill" style="width:{width}%;"></div></div>\n'
            f'              <div class="dp-gauge-note">보유 SK하이닉스 {held / 1e6:,.1f}백만주 × {hx[last]:,.0f}원 = {stake:,.1f}조 대비 '
            f'SK스퀘어 시총 {mcap:,.1f}조({fd(last)} 종가) · 포트폴리오사 가치·순부채는 별도 미반영.</div>\n              ')
    t = t[:a] + head + t[b:]
    # 해석 문장
    rel = '1년 평균보다 할인이 크다' if cur < avg - 1 else ('1년 평균보다 할인이 작다' if cur > avg + 1 else '1년 평균과 비슷하다')
    ins = (f'현재 할인율 {cur:.1f}%로 {rel}(평균 {avg:.1f}%). 1년 중 할인이 가장 컸던 때는 {fd(mn[0])}({mn[1]:.1f}%), '
           f'가장 작았던 때는 {fd(mx[0])}({mx[1]:.1f}%). 할인이 평균보다 크면 하이닉스 대비 SK스퀘어가 상대적으로 싸다는 뜻이지만, 지주사 할인이 줄어든다는 보장은 없다.')
    blk_end = t.index('<div class="dp-gauge dp-metric-detail', a + 10)
    seg = t[a:blk_end]
    seg = re.sub(r'(<div class="dp-insight-b">)[^<]*(</div>)', lambda mm: mm.group(1) + ins + mm.group(2), seg, count=1)
    graph = ('<!-- sksq-disc:start -->\n              <div style="margin-top:14px;">\n'
             '                <div class="dp-metrics-right-h" style="margin-bottom:2px;">지분가치 대비 할인율 1년 추이</div>\n'
             f'                {chart(pts)}\n'
             '                <div style="font-size:10.5px;color:var(--dp-text4);margin-top:4px;">할인율 = SK스퀘어 시가총액(자사주 제외) ÷ 보유 SK하이닉스 주식 가치 − 1 · '
             '두 종목 일별 종가, 주식 수는 DART 정기보고서 기준 · 매일 갱신</div>\n              </div>\n              <!-- sksq-disc:end -->')
    if '<!-- sksq-disc:start -->' in seg:
        seg = re.sub(r'<!-- sksq-disc:start -->.*?<!-- sksq-disc:end -->', lambda _: graph, seg, count=1, flags=re.S)
    else:
        ie = seg.index('<div class="dp-insight"')
        # 해석 박스 끝(</div></div>) 뒤에 넣는다
        close = seg.index('</div>', seg.index('<div class="dp-insight-b">', ie)) + len('</div>')
        close = seg.index('</div>', close) + len('</div>')
        seg = seg[:close] + '\n              ' + graph + seg[close:]
    t = t[:a] + seg + t[blk_end:]
    # 오른쪽 '동종업종 비교' 차트 데이터(다른 지주사의 상장 자회사 지분가치 대비 할인율)
    peers = []
    try:
        peers = holdco_peers(last)
    except Exception as e:  # noqa: BLE001
        print(f'WARNING 지주사 비교 계산 실패: {e}')
    if len(peers) >= 2:
        blk = peer_block(cur, peers)
        if '<!-- dp-peercmp-m3:start -->' in t:
            t = re.sub(r'<!-- dp-peercmp-m3:start -->.*?<!-- dp-peercmp-m3:end -->', lambda _: blk, t, count=1, flags=re.S)
        else:
            i = t.index('<div id="dpPeerDataSource"')
            i = t.index('\n', i) + 1
            t = t[:i] + '      ' + blk + '\n' + t[i:]
    if not dry and t != raw.replace('\r\n', '\n'):
        open(PAGE, 'wb').write((t.replace('\n', '\r\n') if crlf else t).encode('utf-8'))
    print(f'완료: {last} 할인율 {cur:.1f}% (1년 평균 {avg:.1f}%, 최대 할인 {mn[1]:.1f}% {mn[0]}, 최소 {mx[1]:.1f}% {mx[0]}), {len(pts)}일, '
          f'지주사 비교 {", ".join(f"{p[chr(110)+chr(97)+chr(109)+chr(101)]} {p[chr(100)+chr(105)+chr(115)+chr(99)]:.1f}%" for p in peers)}'
          f'{" (dry)" if dry else ""}')


if __name__ == '__main__':
    main()
