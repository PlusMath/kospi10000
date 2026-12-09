"""미국 AI·데이터센터 종목 통합 매력도(QRI) — KOSPI 통합 매력도(integrated_score/)와 같은 틀.

같은 점: 최종 가중 Q 기업체력 45 / R 상대가치 15 / I 내재가치 40, 축 내부 가중(ROE 15·성장 15·안전성 10 / PER 25·PBR 20·배당 15),
항목 점수 함수(scoring.score_roe·score_growth·score_multiple·score_intrinsic), 축 커버리지 75% 규칙, 평균 동순위 백분위 정규화,
등급 구간, 내재가치 유형 분류(engine.classify)와 DCF·RIM 산식(engine.dcf·engine.rim).

미국판에서 바꾼 점(자료 사정):
- 업종 중앙값 대신 미국 AI·데이터센터 종목 전체 중앙값(그룹당 2~6개라 표본 5개 기준을 못 채움)
- EPS 성장률: 컨센서스 대신 실적 — 최근 4분기 EPS ÷ 직전 4분기 EPS(SEC 10-Q 합산)
- Forward PER 대신 최근 4분기 PER
- 내재가치: 요구수익률 10%(한국 12%), 정상화 PER 연도별 상한 40배(한국 30배), 배당성향에 자사주 매입 포함
- 정규화 최소 모집단 20개(한국 30개 — 이 종목군은 35개뿐)
"""
import datetime as dt, functools, json, math, os, statistics as st, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'valuation'))
from integrated_score import config as C  # noqa: E402
from integrated_score import scoring as S  # noqa: E402
import engine as E  # noqa: E402

R_US = 0.10
PER_CAP_US = 40.0
RIM_ROE_MAX = 1.0   # ROE 상단이 100%를 넘으면 RIM 제외
UNIVERSE_MIN_US = 20
MIN_PEERS = 5
HELP = ('통합 매력도는 기업체력 45%, 상대가치 15%, 내재가치 40%를 반영한 상대 비교 점수입니다(KOSPI 종목과 같은 틀). '
        '비교 대상은 이 목록의 미국 AI·데이터센터 종목끼리이며, KOSPI 점수와 섞어 비교할 수 없습니다. '
        '성장률은 컨센서스가 아닌 최근 4분기 실적, PER은 최근 4분기 기준입니다. 기술적 분석은 포함하지 않습니다. '
        '점수는 상승 확률이나 절대 저평가를 뜻하지 않습니다.')


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20) as r:
        return json.loads(r.read().decode('utf-8'))


@functools.lru_cache(maxsize=None)
def monthly(rc):
    try:
        j = _get(f'https://api.stock.naver.com/chart/foreign/item/{rc}/month?startDateTime=201001010000&endDateTime={dt.date.today():%Y%m%d}2359')
    except Exception:  # noqa: BLE001
        return {}
    return {x['localDate'][:6]: float(x['closePrice']) for x in j if x.get('closePrice')}


def item(key, weight, status, score=None, value=None, reason=None, label=None):
    d = S._item(key, weight, status, score, value, reason)
    if label:
        d['label'] = label
    return d


def pct_rank(v, vals, lower_better=False):
    """전체 중 백분위(0~1, 평균 동순위)."""
    n = len(vals)
    if n < 2:
        return None
    less = sum(1 for x in vals if (x > v if lower_better else x < v))
    eq = sum(1 for x in vals if x == v)
    return (less + (eq - 1) / 2) / (n - 1)


# ── 내재가치 ──
def intrinsic(m, f, q, mon):
    """SEC 연간 실적으로 engine과 같은 방식의 가치 범위(주당 달러). 반환 dict 또는 {'error'/'hold'}."""
    A = f['annual']
    shares = m.get('shares')
    if not shares or not m.get('px'):
        return {'error': '주식 수·주가 없음'}
    ys = [e for e in sorted(A) if A[e].get('ni') is not None][-10:]
    rows = {}
    for e in ys:
        a = A[e]
        eq = f['bs'].get(e, {}).get('equity')
        rows[int(e[:4])] = dict(nip=a['ni'], ni=a['ni'], eq=eq, rev=a.get('rev'), oi=a.get('oi'), ocf=a.get('ocf'),
                                capex=a.get('capex') or 0, div=abs(a.get('div') or 0), bb=abs(a.get('buyback') or 0),
                                eps=a.get('eps'), end=e)
    yk = [y for y in sorted(rows) if rows[y]['eq']]
    if len(yk) < 3:
        return {'error': f'연간 재무 {len(yk)}년(최소 3년)'}
    rows = {y: rows[y] for y in yk}
    typ, why = E.classify(m['ticker'], rows)
    w = dict(E.WEIGHTS.get(typ, {}))
    base = dict(model_type=typ, model_reason=why, required_return=R_US, financial_period=rows[yk[-1]]['end'],
                calc_date=dt.date.today().isoformat())
    if typ == '고성장·적자':
        return dict(base, hold=True)
    roe = E.roe_series(rows, yk)
    if not roe:
        return dict(base, error='ROE 계산 불가')
    roe_avg, roe_rec3 = st.mean(roe), st.mean(roe[-3:])
    pays = [(rows[y]['div'] + rows[y]['bb']) / rows[y]['nip'] for y in yk if rows[y]['nip'] > 0]
    payout = max(0.0, min(0.9, st.mean(pays))) if pays else 0.0
    bs = m['bs']
    eq_now = bs.get('equity')
    if not eq_now or eq_now <= 0:
        return dict(base, error='자기자본 0 이하')
    bps = eq_now / shares
    nc_ps = max(0.0, (m.get('net_cash') or 0) / shares)
    ttm = m['ttm']
    ttm_ni = ttm.get('ni')
    meth = {}
    if 'DCF' in w:
        if typ == '경기민감':
            oe = [rows[y]['ocf'] - rows[y]['capex'] for y in yk if rows[y]['ocf'] is not None]
            ni_avg = st.mean([rows[y]['nip'] for y in yk])
            if oe and st.mean(oe) > 0 and 0.5 * ni_avg <= st.mean(oe) <= 2 * ni_avg:
                lo_oe = st.mean(oe)
                hi_oe = max(lo_oe, m['fcf'] or lo_oe, ttm_ni or lo_oe)
                meth['DCF'] = (E.dcf(lo_oe, 0.03, r=R_US) / shares + nc_ps, E.dcf(hi_oe, 0.03, r=R_US) / shares + nc_ps,
                               f'주주이익(영업현금흐름−설비투자) {len(oe)}년 평균 ~ 최근 4분기, 성장률 3%')
            elif ni_avg > 0:
                hi = max(ni_avg, ttm_ni or ni_avg)
                meth['DCF'] = (E.dcf(ni_avg, 0.03, r=R_US) / shares + nc_ps, E.dcf(hi, 0.03, r=R_US) / shares + nc_ps,
                               '주주이익=순이익 평균 ~ 최근 4분기, 성장률 3%')
        else:
            ni3 = st.mean([rows[y]['nip'] for y in yk[-3:]])
            if ni3 > 0:
                g = max(0.0, min(0.06, roe_avg * (1 - payout)))
                meth['DCF'] = (E.dcf(ni3, 0.0, r=R_US) / shares + nc_ps, E.dcf(ni3, g, r=R_US) / shares + nc_ps,
                               f'주주이익=최근 3년 평균 순이익, 성장률 0~{g * 100:.1f}%')
    ttm_roe = ttm_ni / eq_now if ttm_ni is not None else None
    if typ == '경기민감':
        r_lo, r_hi = roe_avg, max(roe_avg, E.pctl(roe, 0.75), ttm_roe or -1)
    else:
        r_lo, r_hi = min(roe_avg, roe_rec3), max(roe_avg, roe_rec3, E.pctl(roe, 0.75))
    skip = {}
    if 'RIM' in w and r_hi > RIM_ROE_MAX:
        # 자사주 매입 누적으로 자본이 아주 작아진 회사(홈디포 ROE 2,600% 등)는 RIM이 수백 배로 폭주 → 제외
        skip['RIM'] = f'ROE {r_lo * 100:,.0f}~{r_hi * 100:,.0f}% — 자사주 매입 누적으로 자본이 작아 장부가치 기반 평가가 맞지 않음'
    elif 'RIM' in w and bps > 0:
        meth['RIM'] = (max(0, E.rim(bps, r_lo, payout, r=R_US)), max(0, E.rim(bps, r_hi, payout, r=R_US)),
                       f'BPS ${bps:,.2f}, ROE {r_lo * 100:.1f}~{r_hi * 100:.1f}%')
    if '정상화 PER' in w and mon:
        pers, pws = [], []
        wy = dict(zip(yk, E.eps_weights(yk)))
        for y in yk:
            e = rows[y]['end']
            p = mon.get(e[:4] + e[5:7])
            eps = rows[y]['eps']
            if p and eps and eps > 0:
                pers.append(min(PER_CAP_US, p / eps))
                pws.append(wy[y])
        pts = [(y, rows[y]['eps']) for y in yk if rows[y]['eps'] is not None]
        if ttm.get('eps') is not None and pts:
            pts.append((pts[-1][0] + 0.75, ttm['eps']))
        if len(pers) >= 3 and pts:
            ws = [0.5 ** ((pts[-1][0] - t) / E.EPS_WEIGHT) for t, _ in pts]
            eps_n = sum(a * b for a, (_, b) in zip(ws, pts)) / sum(ws)
            if eps_n > 0:
                pl, ph = E.wpctl(pers, pws, 0.25), E.wpctl(pers, pws, 0.75)
                meth['정상화 PER'] = (eps_n * pl, eps_n * ph, f'가중평균 EPS ${eps_n:.2f} × 과거 PER {pl:.1f}~{ph:.1f}배')
    keys = [k for k in w if k in meth]
    tot_w = sum(w.values())
    cov = sum(w[k] for k in keys) / tot_w if tot_w else 0
    if not keys:
        return dict(base, error='계산된 평가방법 없음', method_coverage=0)
    tw = sum(w[k] for k in keys)
    lo = sum(meth[k][0] * w[k] for k in keys) / tw
    hi = sum(meth[k][1] * w[k] for k in keys) / tw
    mids = [(meth[k][0] + meth[k][1]) / 2 for k in keys]
    spread = max(mids) / min(mids) if min(mids) > 0 else 99
    return dict(base, low=lo, high=hi, spread=spread, method_coverage=cov, methods=keys, skipped_methods=skip,
                missing_methods=[k for k in w if k not in meth], method_weights={k: w[k] for k in keys},
                method_detail=[{'name': k, 'low': meth[k][0], 'high': meth[k][1], 'note': meth[k][2]} for k in keys])


def i_axis(iv, price):
    out = {'raw': None, 'published': False, 'reasons': [], 'warnings': []}
    for k in ('model_type', 'required_return', 'financial_period', 'calc_date', 'method_coverage', 'methods',
              'missing_methods', 'method_weights', 'spread', 'method_detail'):
        if k in iv:
            out[k] = iv[k]
    if iv.get('hold'):
        out['reasons'].append(('I_HOLD', f"내재가치 평가 보류({iv.get('model_reason', '')} — 적자·고성장 단계)"))
        return out
    if 'error' in iv:
        out['reasons'].append(('I_ERROR', f"내재가치 평가 불가: {iv['error']}"))
        return out
    lo, hi = iv['low'], iv['high']
    if not S.finite_pos(lo, hi) or lo > hi:
        out['reasons'].append(('I_BAD_RANGE', '내재가치 상하단이 유효하지 않음'))
        return out
    if iv['method_coverage'] < C.IV_MIN_METHOD_COVERAGE:
        out['reasons'].append(('I_LOW_METHOD_COVERAGE', f"평가방법 커버리지 {round(iv['method_coverage'] * 100)}% (최소 70%)"))
        return out
    if len(iv['methods']) < 2:
        out['reasons'].append(('I_SINGLE_BY_MISSING', '복수 평가방법 모델인데 성공한 방법이 1개'))
        return out
    out.update(S.score_intrinsic(price, lo, hi), low=lo, high=hi, price=price, published=True)
    w = out['warnings']
    if iv.get('missing_methods'):
        w.append('일부 평가방법 누락(' + ', '.join(iv['missing_methods']) + ')')
    if iv['spread'] > C.IV_SPREAD_WARN:
        w.append('평가방법 간 차이 큼')
    if out['price_to_value'] > 1:
        w.append('내재가치 중간값보다 비쌈')
    if out['margin_of_safety_low'] < 0:
        w.append('하단 안전마진 음수')
    return out


# ── Q·R 항목 ──
def build(all_m, built):
    """all_m: {ticker: metrics dict(build_us.metrics의 m)}, built: {ticker: (m, f, q)}."""
    tick = sorted(all_m)
    val = lambda k: [all_m[t][k] for t in tick if isinstance(all_m[t].get(k), (int, float)) and math.isfinite(all_m[t][k])]
    roe_v = [all_m[t]['roe'] for t in tick if all_m[t].get('roe') is not None and (all_m[t]['bs'].get('equity') or 0) > 0]
    per_v = [v for v in val('per') if v > 0]
    pbr_v = [v for v in val('pbr') if v > 0]
    debt_v = [v for v in val('debt_ratio') if v >= 0]
    dy = {}
    for t in tick:
        m = all_m[t]
        a = m.get('last_div')
        if m.get('mcap') and a is not None:
            dy[t] = a / m['mcap'] * 100
    dy_v = list(dy.values())
    med = lambda v: st.median(v) if len(v) >= MIN_PEERS else None
    roe_med, per_med, pbr_med = med(roe_v), med(per_v), med(pbr_v)
    W, RW = C.Q_WEIGHTS, C.R_WEIGHTS
    res = {}
    for t in tick:
        m = all_m[t]
        eq = m['bs'].get('equity')
        # Q
        qi = []
        if eq is not None and eq <= 0:
            qi.append(item('roe', W['roe'], 'invalid', reason='자본잠식(자기자본 0 이하 — 자사주 매입 누적 등)'))
        elif m.get('roe') is None:
            qi.append(item('roe', W['roe'], 'missing', reason='최근 4분기 순이익 또는 자본 없음'))
        else:
            qi.append(item('roe', W['roe'], 'valid', S.score_roe(m['roe'], roe_med), m['roe'],
                           f"ROE(최근 4분기) {m['roe']:.1f}% · 미국 종목군 중앙값 {roe_med:.1f}% 대비 {m['roe'] - roe_med:+.1f}%p"))
        cur, prev = m['ttm'].get('eps'), m['ttm_prev'].get('eps')
        if cur is None or prev is None:
            qi.append(item('growth', W['growth'], 'missing', reason='최근 8개 분기 EPS 부족', label='EPS 성장률(실적)'))
        elif cur <= 0:
            qi.append(item('growth', W['growth'], 'loss', 0.0, None, f'최근 4분기 EPS ${cur:.2f} 적자(0점 관측)', label='EPS 성장률(실적)'))
        elif prev <= 0:
            qi.append(item('growth', W['growth'], 'turnaround', 50.0, None, f'흑자전환 (직전 4분기 EPS ${prev:.2f} → 최근 ${cur:.2f})', label='EPS 성장률(실적)'))
        else:
            gp = (cur / prev - 1) * 100
            qi.append(item('growth', W['growth'], 'valid', S.score_growth(cur, prev), gp,
                           f'최근 4분기 EPS ${cur:.2f} vs 직전 4분기 ${prev:.2f} ({gp:+.0f}%)', label='EPS 성장률(실적)'))
        d = m.get('debt_ratio')
        if d is None:
            qi.append(item('safety', W['safety'], 'missing' if eq and eq > 0 else 'invalid'))
        else:
            p = pct_rank(d, debt_v, lower_better=True)
            qi.append(item('safety', W['safety'], 'valid', p * 100, d, f'부채비율 {d:.0f}% · 미국 종목군 {len(debt_v)}개 중 낮을수록 좋은 백분위'))
        # R
        ri = []
        if m['ttm'].get('eps') is not None and m['ttm']['eps'] <= 0:
            ri.append(item('fpe', RW['fpe'], 'loss', 0.0, None, '최근 4분기 적자 — PER 성립 안 함(0점 관측)', label='PER(최근 4분기)'))
        elif m.get('per'):
            rel = m['per'] / per_med
            ri.append(item('fpe', RW['fpe'], 'valid', S.score_multiple(rel), m['per'],
                           f"PER {m['per']:.1f}배 · 미국 종목군 중앙값 {per_med:.1f}배 대비 {rel:.2f}배", label='PER(최근 4분기)'))
        else:
            ri.append(item('fpe', RW['fpe'], 'missing', label='PER(최근 4분기)'))
        if m.get('pbr'):
            rel = m['pbr'] / pbr_med
            ri.append(item('pbr', RW['pbr'], 'valid', S.score_multiple(rel), m['pbr'], f"PBR {m['pbr']:.2f}배 · 중앙값 {pbr_med:.2f}배 대비 {rel:.2f}배"))
        else:
            ri.append(item('pbr', RW['pbr'], 'invalid' if eq is not None and eq <= 0 else 'missing'))
        if t not in dy:
            ri.append(item('div', RW['div'], 'missing', reason='배당 데이터 없음'))
        elif dy[t] <= 0:
            ri.append(item('div', RW['div'], 'zero_dividend', 0.0, 0.0, '무배당(0점 관측)'))
        else:
            ri.append(item('div', RW['div'], 'valid', pct_rank(dy[t], dy_v) * 100, dy[t], f'배당수익률 {dy[t]:.2f}% · 미국 종목군(무배당 포함) 백분위'))
        q_ax, r_ax = S.q_axis(qi, False), S.r_axis(ri)
        mm, f, qq = built[t]
        iv = intrinsic(m, f, qq, monthly(qq['rc']))
        i_ax = i_axis(iv, m['px'])
        reasons = [(c, s.replace('Forward PER', 'PER(최근 4분기)').replace('EPS 성장률', 'EPS 성장률(실적)'))
                   for c, s in q_ax['reasons'] + r_ax['reasons'] + i_ax['reasons']]
        res[t] = dict(m=m, q=q_ax, r=r_ax, i=i_ax, reasons=reasons, warnings=list(i_ax.get('warnings', [])),
                      eligible=q_ax['raw'] is not None and r_ax['raw'] is not None and i_ax['raw'] is not None)
    U = sorted(t for t, x in res.items() if x['eligible'])
    small = len(U) < UNIVERSE_MIN_US
    WT = C.WEIGHTS
    pct = {a: S.midrank_percentiles({t: res[t][a]['raw'] for t in U}) for a in 'qri'}
    for t, x in res.items():
        ok = x['eligible'] and not small
        for a in 'qri':
            x[a]['normalized'] = pct[a][t] if ok else None
            x[a]['contribution'] = WT[a] * pct[a][t] if ok else None
        x['score_unrounded'] = sum(x[a]['contribution'] for a in 'qri') if ok else None
        if x['eligible'] and small:
            x['reasons'].append(('UNIVERSE_TOO_SMALL', f'비교 표본 부족({len(U)}개 < {UNIVERSE_MIN_US})'))
    ranked = sorted((t for t in res if res[t]['score_unrounded'] is not None), key=lambda t: (-res[t]['score_unrounded'], t))
    for k, t in enumerate(ranked, 1):
        res[t]['rank'] = k
    stocks = {}
    for t, x in res.items():
        sc = S.round1(x['score_unrounded']) if x['score_unrounded'] is not None else None
        ax = lambda a: {'raw': a['raw'], 'normalized': a['normalized'], 'contribution': a['contribution'],
                        'coverage': a.get('coverage'), 'observed_count': a.get('observed_count'), 'metrics': a.get('items', [])}
        iv = x['i']
        stocks[t] = {
            'name': x['m']['name'], 'group': x['m']['group'], 'published': sc is not None,
            'status': 'published' if sc is not None else 'hold', 'score': sc, 'score_unrounded': x['score_unrounded'],
            'grade': S.grade(sc), 'rank': x.get('rank'),
            'reason_codes': [c for c, _ in x['reasons']], 'reasons': [s for _, s in x['reasons']],
            'q': ax(x['q']), 'r': ax(x['r']),
            'i': dict({'raw': iv['raw'], 'normalized': iv['normalized'], 'contribution': iv['contribution']},
                      **{k: iv.get(k) for k in ('low', 'high', 'midpoint', 'price', 'price_to_value', 'margin_of_safety_mid',
                                                'margin_of_safety_low', 'upside_to_mid', 'range_ratio', 'method_coverage', 'methods',
                                                'missing_methods', 'spread', 'model_type', 'required_return', 'financial_period',
                                                'calc_date', 'method_detail')}),
            'source_dates': {'price': x['m']['date'], 'financial': x['m'].get('ttm', {}).get('end'), 'intrinsic_period': iv.get('financial_period')},
            'warnings': x['warnings'],
        }
    as_of = max((x['m']['date'] for x in res.values()), default='')
    return S_clean({'model_version': 'qri-us-1.0', 'generated_at': dt.datetime.now().isoformat(timespec='seconds'),
                    'as_of_date': as_of, 'weights': WT,
                    'normalization': {'method': 'midrank_percentile', 'universe_count': len(U), 'universe_codes': U,
                                      'universe_min': UNIVERSE_MIN_US, 'universe_too_small': small},
                    'medians': {'roe': roe_med, 'per': per_med, 'pbr': pbr_med},
                    'help': HELP, 'stocks': stocks})


def S_clean(x):
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: S_clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [S_clean(v) for v in x]
    return x
