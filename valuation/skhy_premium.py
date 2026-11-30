"""SK하이닉스 페이지에 미국 ADR(SKHY, 나스닥) 프리미엄 추이 그래프를 매일 갱신해 넣는다.

프리미엄 = SKHY 종가(달러) ÷ 이론가 − 1
이론가 = SK하이닉스 KRX 종가 ÷ 원/달러 환율 × 0.1   (ADR 1주 = 보통주 0.1주)
- 시세: 네이버 일별 종가(SK하이닉스 000660, SKHY.O), 환율: 네이버 원/달러 매매기준율
- 같은 날짜끼리 비교한다. 한국 장 마감(15:30 KST) 뒤 미국 장이 열리므로 약 16시간 시차가 있다.
그래프는 페이지 투자지표 섹션의 <!-- skhy-adr:start/end --> 사이에 넣는다(다시 돌리면 교체).

사용: python valuation/skhy_premium.py [--dry]
"""
import datetime as dt, json, os, re, statistics as st, sys, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sksq_discount import UA, chart, daily  # noqa: E402  (ROOT로 chdir 포함)

PAGE = 'stocks/002_000660.html'
RATIO = 0.1
LISTED = '20260713'  # SKHY 정식 거래 시작일


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=20) as r:
        return json.loads(r.read().decode('utf-8'))


def adr_daily(start, end):
    j = get(f'https://api.stock.naver.com/chart/foreign/item/SKHY.O/day'
            f'?startDateTime={start:%Y%m%d}0000&endDateTime={end:%Y%m%d}2359')
    return {x['localDate']: float(x['closePrice']) for x in j if x.get('closePrice')}


def usdkrw(start):
    out, page = {}, 1
    while page <= 20:
        j = get(f'https://api.stock.naver.com/marketindex/exchange/FX_USDKRW/prices?page={page}&pageSize=60')
        if not j:
            break
        for x in j:
            out[x['localTradedAt'].replace('-', '')] = float(x['closePrice'].replace(',', ''))
        if min(out) <= f'{start:%Y%m%d}':
            break
        page += 1
    return out


def main():
    dry = '--dry' in sys.argv
    end = dt.date.today()
    start = max(dt.datetime.strptime(LISTED, '%Y%m%d').date(), end - dt.timedelta(days=372))
    hx, adr, fx = daily('000660', start, end), adr_daily(start, end), usdkrw(start)
    if not hx or not adr or not fx:
        print('ERROR 시세 또는 환율 없음 — 중단')
        sys.exit(1)
    days = sorted(d for d in adr if d in hx and d in fx and d >= LISTED)
    days = [d for d in days if d >= f'{dt.datetime.strptime(days[-1], "%Y%m%d").date() - dt.timedelta(days=365):%Y%m%d}']
    if len(days) < 10:
        print('ERROR 비교 가능한 날짜 부족')
        sys.exit(1)
    fair = {d: hx[d] / fx[d] * RATIO for d in days}
    pts = [(d, (adr[d] / fair[d] - 1) * 100) for d in days]
    last, cur = pts[-1]
    vals = [v for _, v in pts]
    avg, mn, mx = st.mean(vals), min(pts, key=lambda p: p[1]), max(pts, key=lambda p: p[1])
    fd = lambda d: f'{d[2:4]}/{d[4:6]}/{d[6:]}'
    period = '상장 후' if days[0] <= f'{dt.datetime.strptime(LISTED, "%Y%m%d").date() + dt.timedelta(days=7):%Y%m%d}' else '1년'
    rel = '평균보다 높다' if cur > avg + 2 else ('평균보다 낮다' if cur < avg - 2 else '평균과 비슷하다')
    f0 = days[0]

    blk = ('<!-- skhy-adr:start -->\n'
           '    <div class="dp-gauge" style="margin-top:18px;">\n'
           f'      <div class="dp-gauge-h"><span>미국 ADR(SKHY) 프리미엄</span><span>{cur:+.1f}%</span></div>\n'
           f'      <div class="dp-gauge-note">SKHY {adr[last]:,.2f}달러 vs 이론가 {fair[last]:,.2f}달러 '
           f'(SK하이닉스 {hx[last]:,.0f}원 ÷ 환율 {fx[last]:,.1f}원 × 0.1주) · {fd(last)} 종가</div>\n'
           f'      {chart(pts, "SKHY ADR 프리미엄 추이", period + " 평균")}\n'
           '      <div class="dp-insight" style="margin-top:10px;">\n'
           '        <div class="dp-insight-t">해석</div>\n'
           f'        <div class="dp-insight-b">현재 프리미엄 {cur:+.1f}%로 {period} {rel}(평균 {avg:+.1f}%). '
           f'가장 높았던 때는 {fd(mx[0])}({mx[1]:+.1f}%), 가장 낮았던 때는 {fd(mn[0])}({mn[1]:+.1f}%). '
           f'{fd(f0)} 이후 수익률은 SKHY {adr[last] / adr[f0] - 1:+.1%}, SK하이닉스 원화 {hx[last] / hx[f0] - 1:+.1%}'
           f'(달러 환산 {fair[last] / fair[f0] - 1:+.1%}). 같은 지분을 미국에서 사면 이 프리미엄만큼 비싸게 사는 셈이고, '
           '프리미엄이 줄면 하이닉스 주가가 그대로여도 SKHY는 떨어진다.</div>\n'
           '      </div>\n'
           '      <div style="font-size:10.5px;color:var(--dp-text4);margin-top:6px;">프리미엄 = SKHY 종가 ÷ (SK하이닉스 종가 ÷ 원/달러 × 0.1) − 1 · '
           'ADR 1주 = 보통주 0.1주 · 같은 날짜 종가 비교(한국 장 마감 후 미국 장이 열려 약 16시간 시차) · 네이버 시세·매매기준율 · 매일 갱신</div>\n'
           '    </div>\n'
           '    <!-- skhy-adr:end -->')

    raw = open(PAGE, 'rb').read().decode('utf-8')
    crlf = '\r\n' in raw
    t = raw.replace('\r\n', '\n')
    if '<!-- skhy-adr:start -->' in t:
        t = re.sub(r'<!-- skhy-adr:start -->.*?<!-- skhy-adr:end -->', lambda _: blk, t, count=1, flags=re.S)
    else:
        # 투자지표 섹션 끝: dpPeerDataSource 블록이 닫힌 바로 뒤
        a = t.index('id="dpAcc-valuation"')
        s = t.index('<div id="dpPeerDataSource"', a)
        e = t.index('<!-- 4. ', s)
        seg = t[s:e]
        k = seg.rstrip().rfind('</div>\n</div>')  # 섹션 body·acc 닫힘
        assert k > 0, '투자지표 섹션 끝을 찾지 못함'
        t = t[:s] + seg[:k] + '    ' + blk + '\n' + seg[k:] + t[e:]
    if not dry and t != raw.replace('\r\n', '\n'):
        open(PAGE, 'wb').write((t.replace('\n', '\r\n') if crlf else t).encode('utf-8'))
    print(f'완료: {last} SKHY 프리미엄 {cur:+.1f}% ({period} 평균 {avg:+.1f}%, 최고 {mx[1]:+.1f}% {mx[0]}, '
          f'최저 {mn[1]:+.1f}% {mn[0]}), {len(pts)}일{" (dry)" if dry else ""}')


if __name__ == '__main__':
    main()
