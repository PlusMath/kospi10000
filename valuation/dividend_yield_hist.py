"""종목 페이지 '최근 N개년 배당금' 표에 연도별 시가배당률 칸을 넣는다.

- 값: DART 사업보고서 '배당에 관한 사항'(alotMatter)의 현금배당수익률(%) — 회사가 공시한 그 해 시가배당률.
  한 보고서에 당기·전기·전전기 3개년이 있어 2025·2022 사업보고서 두 번으로 2020~2025를 채운다.
- 표 머리글 보통주/우선주에 맞춰 stock_knd를 고른다.
- 다시 돌려도 같은 결과(이미 넣은 칸 class="dp-dy"는 지우고 다시 넣음).
- 연 1회(사업보고서)만 바뀌므로 매일 돌릴 필요는 없다. 캐시: valuation/.cache/alot_yield/<code>.json

사용: python valuation/dividend_yield_hist.py [--dry] [--codes 005930,000660] [--refresh]
"""
import glob, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
CACHE = os.path.join('valuation', '.cache', 'alot_yield')
YEARS = (2025, 2022)
NOTE = ('시가배당률: DART 사업보고서 &#39;배당에 관한 사항&#39;의 현금배당수익률(회사 공시, 배당기준일 무렵 주가 기준). '
        '현재가 기준 배당수익률과는 다르다')


def num(s):
    s = (s or '').replace(',', '').strip()
    try:
        return float(s)
    except ValueError:
        return None


def load_alot(code, corp, refresh=False):
    path = os.path.join(CACHE, f'{code}.json')
    if not refresh and os.path.exists(path):
        return json.load(open(path, encoding='utf-8'))
    out = {}
    for y in YEARS:
        j = fetch.dart('alotMatter', corp_code=corp, bsns_year=y, reprt_code='11011')
        if j.get('status') != '000' and y == YEARS[0]:
            j = fetch.dart('alotMatter', corp_code=corp, bsns_year=y - 1, reprt_code='11011')
            y -= 1
        out[str(y)] = j
        time.sleep(0.15)
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(path, 'w', encoding='utf-8'), ensure_ascii=False)
    return out


def yearly(alot, kind):
    """{연도: (시가배당률%, DPS)} — 최신 보고서 값이 우선."""
    res = {}
    for y in sorted(alot, reverse=True):
        rows = (alot[y] or {}).get('list') or []

        def pick(se):
            c = [r for r in rows if r.get('se') == se]
            k = [r for r in c if (r.get('stock_knd') or '').strip() == kind]
            return (k or [r for r in c if (r.get('stock_knd') or '').strip() in ('', '-')] or (c if kind == '보통주' else []) or [None])[0]
        yr, dps = pick('현금배당수익률(%)'), pick('주당 현금배당금(원)')
        if not yr:
            continue
        for off, f in ((0, 'thstrm'), (1, 'frmtrm'), (2, 'lwfr')):
            yy = int(y) - off
            if yy in res:
                continue
            res[yy] = (num(yr.get(f)), num(dps.get(f)) if dps else None)
    return res


TBL_RE = re.compile(r'(최근 \d개년 배당금 \(([^)]*)\)</div>\s*)(<table.*?</table>)(\s*<div[^>]*>)?', re.S)


def patch(html, data, kind):
    m = TBL_RE.search(html)
    if not m:
        return html, 0, []
    tbl = m.group(3)
    tbl = re.sub(r'<t[hd] class="dp-cons-t[hd] dp-dy"[^>]*>.*?</t[hd]>', '', tbl)
    tbl = re.sub(r'(<thead>.*?)(</tr>)', r'\1<th class="dp-cons-th dp-dy" style="text-align:right;">시가배당률</th>\2', tbl, count=1, flags=re.S)
    n, mism = 0, []
    # 1차: 연도별 값과 표/DART 배당금 비율
    cells = {}
    body = re.search(r'<tbody>.*?</tbody>', tbl, re.S)
    for tr in re.findall(r'<tr>.*?</tr>', body.group(0) if body else '', re.S):
        ym = re.search(r'<td[^>]*>\s*(?:<[^>]+>)*\s*((?:19|20)\d\d)', tr)
        if not ym:
            continue
        y = int(ym.group(1))
        v = data.get(y)
        dm = re.findall(r'([\d,]+)원', tr)
        pd = num(dm[-1]) if dm else None
        ratio = (pd / v[1]) if (v and v[1] and pd) else None
        cells[y] = (v, ratio, pd)
    bad = {y: r for y, (v, r, _) in cells.items() if r is not None and abs(r - 1) > 0.05}
    # 액면분할·무상증자 등으로 과거 배당금을 일정 비율로 수정한 표면 비율이 모두 같다 → 시가배당률은 그대로 유효
    adjusted = len(bad) >= 2 and max(bad.values()) / min(bad.values()) < 1.02

    def row(rm):
        nonlocal n
        tr = rm.group(0)
        ym = re.search(r'<td[^>]*>\s*(?:<[^>]+>)*\s*((?:19|20)\d\d)', tr)
        y = int(ym.group(1)) if ym else None
        v, ratio, pd = cells.get(y, (None, None, None))
        txt = '-'
        if v and v[0] is not None:
            txt = f'{v[0]:.2f}%'
            n += 1
            if y in bad and not adjusted:
                mism.append(f'{y}: 표 {pd:,.0f} / DART {v[1]:,.0f}')
                txt += f'<sup title="DART 공시 주당배당금 {v[1]:,.0f}원 기준">*</sup>'
        return tr[:-5] + f'<td class="dp-cons-td dp-dy" style="text-align:right;">{txt}</td></tr>'
    if body:
        nb = re.sub(r'<tr>.*?</tr>', row, body.group(0), flags=re.S)
        tbl = tbl[:body.start()] + nb + tbl[body.end():]
    out = html[:m.start(3)] + tbl + html[m.end(3):]
    # 각주
    star = ('. * 표의 배당금과 DART 공시 주당배당금이 다른 연도(지급 시점·집계 기준 차이)로, 시가배당률은 DART 공시 배당금 기준'
            if mism else '')
    note_html = f'<span class="dp-dy-note"> · {NOTE}{star}</span>'
    out = re.sub(r'<span class="dp-dy-note">.*?</span>', '', out, flags=re.S)
    tail = out[m.start(3) + len(tbl):]
    nm = re.match(r'(\s*<div style="font-size:10.5px[^>]*>)(.*?)(</div>)', tail, re.S)
    if nm:
        tail = tail[:nm.end(2)] + note_html + tail[nm.end(2):]
    else:
        tail = f'\n            <div style="font-size:10.5px;color:var(--dp-text4);margin-top:6px;">{NOTE}</div>' + tail
    return out[:m.start(3) + len(tbl)] + tail, n, mism


def main():
    dry = '--dry' in sys.argv
    refresh = '--refresh' in sys.argv
    codes = None
    if '--codes' in sys.argv:
        codes = set(sys.argv[sys.argv.index('--codes') + 1].split(','))
    cmap = fetch.corp_map()['map']
    done, skipped, notable = 0, [], []
    for p in sorted(glob.glob('stocks/[0-9]*_*.html')):
        code = os.path.basename(p).split('_', 1)[1][:-5]
        if codes and code not in codes:
            continue
        raw = open(p, 'rb').read()
        crlf = b'\r\n' in raw
        html = raw.decode('utf-8').replace('\r\n', '\n')
        m = TBL_RE.search(html)
        if not m:
            skipped.append(code)
            continue
        kind = '우선주' if '우선주' in m.group(2) else '보통주'
        base = code[:-1] + '0' if kind == '우선주' else code
        corp = (cmap.get(code) or cmap.get(base) or [None])[0]
        if not corp:
            skipped.append(code + '(corp 없음)')
            continue
        data = yearly(load_alot(base if kind == '우선주' else code, corp, refresh), kind)
        new, n, mism = patch(html, data, kind)
        if mism:
            notable.append(f'{code} DPS 불일치 {mism}')
        if n == 0:
            notable.append(f'{code} 시가배당률 0건')
        if new != html and not dry:
            out = new.replace('\n', '\r\n') if crlf else new
            open(p, 'wb').write(out.encode('utf-8'))
        done += 1
    for x in notable:
        print('NOTE', x)
    print(f'완료: 표 {done}개 처리, 표 없음 {len(skipped)}개{" (dry)" if dry else ""}')


if __name__ == '__main__':
    main()
