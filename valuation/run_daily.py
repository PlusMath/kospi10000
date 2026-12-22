"""내재가치 평가 일일 배치: 데이터 증분 수집 → 분기별 내재가치 계산 → stocks/*.html 박스·그래프 갱신.

update_daily_charts.ps1이 매일 호출한다. 새 분기·반기·사업보고서가 공시되면 자동으로 다음 밴드가 추가되고,
월간 주가는 매일 갱신된다.

사용: python valuation/run_daily.py [--code 005930 ...] [--skip-fetch]
"""
import os, sys, re, glob, json, time, argparse, logging

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
sys.path.insert(0, ROOT)

import fetch  # noqa: E402

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('valuation')


def stock_pages():
    out = []
    for f in sorted(glob.glob(os.path.join(REPO, 'stocks', '[0-9][0-9][0-9]_*.html'))):
        no, code = os.path.basename(f)[:-5].split('_', 1)
        out.append({'no': no, 'code': code, 'file': f})
    return out


def iv_detail(r, today):
    """엔진 결과 → QRI(integrated_score/) 입력용 구조화 정보. 페이지 박스와 같은 마지막 분기 기준.
    method_coverage는 엔진이 누락 방식을 빼고 100으로 재환산한 methods[].w가 아니라, 유형별 원래 가중치(WEIGHTS)로 계산."""
    import engine
    if not r or 'error' in r:
        return {'error': (r or {}).get('error', '데이터 없음'), 'excluded': bool((r or {}).get('excluded')), 'calc_date': today}
    lt = r['quarters'][-1]
    w = engine.WEIGHTS[r['type']]
    ok = [m['name'] for m in lt['methods']]
    d = {
        'model_type': r['type'], 'required_return': engine.R, 'financial_period': lt['q'], 'fy': lt.get('fy'),
        'low_raw': lt['low'], 'high_raw': lt['high'], 'spread': lt['spread'],
        'method_weights': w, 'methods_ok': ok, 'missing_methods': list(lt.get('missing') or []),
        'method_coverage': sum(w[k] for k in ok if k in w) / sum(w.values()),
        'single_method_design': len(w) == 1, 'calc_date': today,
    }
    if lt.get('pref_factor'):
        d['pref_factor'] = lt['pref_factor']
    return d


def export_iv(detail=None):
    """메인 페이지 '내재가치 매력순'용: 종목 페이지 박스(#dpBuffettBox)의 최신 분기 내재가치 하단·상단을
    data/intrinsic_value.json으로 모은다. 점수(주가÷내재가치)는 메인 페이지가 실시간 가격으로 계산.
    detail(엔진 결과 요약, 2026-11-17 QRI용)이 주어지면 종목별로 덧붙이고, 이번 실행에 없는 종목(--code 부분 실행,
    일시 오류로 기존 박스 유지 등)은 직전 파일의 detail을 그대로 유지(detail_carried=True)."""
    path = os.path.join(REPO, 'data', 'intrinsic_value.json')
    prev = {}
    try:
        prev = json.load(open(path, encoding='utf-8')).get('stocks', {})
    except (OSError, ValueError):
        pass
    detail = detail or {}
    out = {}
    for s in stock_pages():
        t = open(s['file'], encoding='utf-8').read()
        m = re.search(r'id="dpBuffettBox"([^>]*)>', t)
        if not m or 'data-iv-low' not in m.group(1):
            continue
        a = m.group(1)
        g = lambda k: re.search(k + r'="([^"]*)"', a).group(1)
        bands = re.search(r"data-bands='([^']*)'", a)
        q = json.loads(bands.group(1))[-1][0] if bands else None
        out[s['code']] = {'low': int(float(g('data-iv-low'))), 'high': int(float(g('data-iv-high'))),
                          'hold': 'data-hold=' in a, 'q': q}
        d = detail.get(s['code'])
        if d is None or 'error' in d:
            # 이번 실행에서 평가 못 했지만 페이지는 기존 박스를 유지한 경우 → 직전 detail 유지(박스와 같은 분기일 때만)
            pd = (prev.get(s['code']) or {}).get('detail')
            if pd and pd.get('financial_period') == q:
                d = dict(pd, detail_carried=True)
        if d and 'error' not in d:
            if d.get('financial_period') != q:
                d = dict(d, period_mismatch=True)   # 박스 분기와 엔진 분기가 다르면 QRI가 평가 보류
            out[s['code']]['detail'] = d
    # 박스가 없는 종목(평가 제외·오류)의 사유 — QRI '평가 보류' 사유 표시용. stocks와 분리(기존 소비처는 stocks만 읽음)
    errors = {code: d for code, d in detail.items() if code not in out and d and 'error' in d}
    tmp = path + '.tmp'
    json.dump({'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'stocks': out, 'errors': errors},
              open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)
    return len(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--code', nargs='*', help='이 종목만 처리')
    ap.add_argument('--skip-fetch', action='store_true', help='캐시만으로 계산·반영')
    ap.add_argument('--export-only', action='store_true', help='data/intrinsic_value.json만 다시 만듦')
    a = ap.parse_args()
    if a.export_only:
        log.info('intrinsic_value.json %d종목', export_iv())
        return
    t0 = time.time()
    stocks = stock_pages()
    if a.code:
        stocks = [s for s in stocks if s['code'] in a.code]
    types = json.load(open(os.path.join(ROOT, 'types.json'), encoding='utf-8'))
    pref, hold = types['우선주'], set(types['지주·투자'])
    codes = sorted({pref.get(s['code'], s['code']) for s in stocks})

    if not a.skip_fetch:
        cm = fetch.corp_map()['map']
        new_reports = 0
        for i, c in enumerate(codes, 1):
            corp = (cm.get(c) or [None])[0]
            if not corp:
                log.warning('DART 고유번호 없음: %s', c)
                continue
            new_reports += fetch.refresh_fs(c, corp, log=log.warning)
            fetch.refresh_alot(c, corp)
            fetch.refresh_shr(c, corp)
            if c in hold:
                fetch.refresh_fs(c, corp, fs_div_dir='ofs', fs_div='OFS', log=log.warning)
                fetch.refresh_inv(c, corp)
            if i % 20 == 0:
                log.info('DART 수집 %d/%d', i, len(codes))
        # 지주사 보유 상장사(NAV용) 종목코드
        import engine as _e
        investees = set()
        for c in codes:
            if c in hold:
                for d in (fetch._load(os.path.join(fetch.CACHE, 'inv', f'{c}.json'), {}) or {}).values():
                    for x in d.get('list') or []:
                        lc = _e.listed_code(x.get('inv_prm', ''))
                        if lc:
                            investees.add(lc)
        investees -= set(types.get('상장폐지', {}))   # 시세가 없어 매일 실패하던 회사 — NAV에서는 장부가로 계산됨
        px_codes = sorted(set(s['code'] for s in stocks) | set(codes) | investees | {'USDKRW'})
        miss = [c for c in px_codes if not fetch.refresh_px(c)]
        if miss:
            log.warning('월간 주가 수집 실패: %s', ' '.join(miss))
        fetch.refresh_naver(sorted(set(codes) | investees))
        log.info('수집 완료: 새 공시 %d건, 주가 %d종목', new_reports, len(px_codes))

    import importlib, engine, render
    importlib.reload(engine)   # 갱신된 naver.json 반영
    importlib.reload(render)
    res = engine.run_all(stocks)
    counts = {}
    for s in stocks:
        st = render.apply(s['file'], s['code'], res.get(s['code']))
        counts[st] = counts.get(st, 0) + 1
        r = res.get(s['code']) or {}
        if 'error' in r:
            log.warning('%s %s 평가 불가: %s', s['no'], s['code'], r['error'])
    summary = {s['code']: ({'type': r['type'], 'q': r['quarters'][-1]['q'],
                            'low': round(r['quarters'][-1]['low']), 'high': round(r['quarters'][-1]['high'])}
                           if 'quarters' in (r := res.get(s['code']) or {}) else {'error': r.get('error')})
               for s in stocks}
    json.dump(summary, open(os.path.join(fetch.CACHE, 'last_result.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    today = time.strftime('%Y-%m-%d')
    log.info('intrinsic_value.json %d종목', export_iv({s['code']: iv_detail(res.get(s['code']), today) for s in stocks}))
    log.info('완료: %d종목 %s, %.0f초 소요', len(stocks), ' '.join(f'{k}={v}' for k, v in sorted(counts.items())), time.time() - t0)


if __name__ == '__main__':
    main()
