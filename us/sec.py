"""SEC EDGAR XBRL(companyfacts)에서 미국 상장사 재무제표를 받아 연간·분기 표로 정리한다.

- 캐시: us/.cache/sec/{TICKER}.json (companyfacts 원본), us/.cache/sec/tickers.json
- SEC 규정상 User-Agent에 연락처를 넣는다. 초당 10회 제한 → 요청 사이 0.15초 대기.
- 손익: 3개월 단독 분기는 그대로, 4분기는 연간 − (1~3분기 합). 현금흐름은 누계(YTD)만 공시되므로 연간·TTM만 계산.
- 20-F 제출 외국 기업(IFRS)은 ifrs-full 태그의 연간 값만 쓴다.
"""
import datetime as dt, json, os, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, '.cache', 'sec')
UA = 'kospi10000-us-report fbf78900@gmail.com'
MAX_AGE_H = 20  # 캐시 유효 시간

# 항목별 후보 태그(앞쪽 우선). 회사마다 쓰는 태그가 달라 기간별로 처음 나오는 값을 쓴다.
TAGS = {
    'rev': ['Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'RevenueFromContractWithCustomerIncludingAssessedTax',
            'SalesRevenueNet', 'SalesRevenueGoodsNet', 'Revenue', 'RevenueFromContractsWithCustomers',
            'RevenuesNetOfInterestExpense'],   # 마지막: 은행·증권(이자비용 차감 순영업수익)
    'gp': ['GrossProfit'],
    'oi': ['OperatingIncomeLoss', 'ProfitLossFromOperatingActivities'],
    'pretax': ['IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
               'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments',
               'IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic', 'ProfitLossBeforeTax'],
    'ni': ['NetIncomeLoss', 'NetIncomeLossAvailableToCommonStockholdersBasic', 'ProfitLossAttributableToOwnersOfParent', 'ProfitLoss'],
    'eps': ['EarningsPerShareDiluted', 'EarningsPerShareBasicAndDiluted', 'DilutedEarningsLossPerShare', 'EarningsPerShareBasic'],
    'rd': ['ResearchAndDevelopmentExpense', 'ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost'],
    'ocf': ['NetCashProvidedByUsedInOperatingActivities', 'CashFlowsFromUsedInOperatingActivities'],
    'capex': ['PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets',
              'PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities'],
    'buyback': ['PaymentsForRepurchaseOfCommonStock'],
    'div': ['PaymentsOfDividends', 'PaymentsOfDividendsCommonStock', 'DividendsPaidClassifiedAsFinancingActivities'],
    # 시점 값(재무상태표)
    'assets': ['Assets'],
    'liab': ['Liabilities'],
    'equity': ['StockholdersEquity', 'EquityAttributableToOwnersOfParent',
               'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest'],
    'cash': ['CashAndCashEquivalentsAtCarryingValue', 'CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents',
             'CashAndCashEquivalents'],
    'sti': ['ShortTermInvestments', 'MarketableSecuritiesCurrent', 'AvailableForSaleSecuritiesDebtSecuritiesCurrent',
            'AvailableForSaleSecuritiesDebtSecurities', 'ShortTermInvestmentsAndMarketableSecurities'],
    'debt_total': ['LongTermDebt', 'DebtLongtermAndShorttermCombinedAmount'],   # 유동분 포함 총액
    'debt': ['LongTermDebtNoncurrent', 'LongTermDebtAndCapitalLeaseObligations', 'NoncurrentPortionOfNoncurrentBorrowings'],
    'debt_cur': ['LongTermDebtCurrent', 'DebtCurrent', 'CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings'],
}
FLOW = ['rev', 'gp', 'oi', 'pretax', 'ni', 'eps', 'rd']   # 분기 단독값 계산 대상
CF = ['ocf', 'capex', 'buyback', 'div']                   # 누계(YTD)만 있는 항목
STOCK = ['assets', 'liab', 'equity', 'cash', 'sti', 'debt_total', 'debt', 'debt_cur']


def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Encoding': 'identity'})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    time.sleep(0.15)
    return json.loads(data.decode('utf-8'))


def _fresh(p):
    return os.path.exists(p) and time.time() - os.path.getmtime(p) < MAX_AGE_H * 3600


def cik_map():
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, 'tickers.json')
    if not _fresh(p):
        j = _get('https://www.sec.gov/files/company_tickers.json')
        json.dump({v['ticker']: v['cik_str'] for v in j.values()}, open(p, 'w'))
    return json.load(open(p))


def facts(ticker, refresh=False):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f'{ticker}.json')
    if refresh or not _fresh(p):
        cik = cik_map().get(ticker)
        if not cik:
            raise KeyError(f'SEC에 {ticker} 없음')
        j = _get(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json')
        json.dump(j, open(p, 'w'))
    return json.load(open(p))


def _d(s):
    return dt.date.fromisoformat(s)


def _entries(fx, tags):
    """후보 태그들에서 (start, end) → 값. 같은 기간은 가장 늦게 제출된 값(정정 반영), 태그는 앞쪽 우선."""
    out = {}
    for tx in ('us-gaap', 'ifrs-full'):
        for pr, tag in enumerate(tags):
            node = fx.get('facts', {}).get(tx, {}).get(tag)
            if not node:
                continue
            for unit, rows in node['units'].items():
                if not (unit.startswith('USD') or unit == 'pure'):
                    continue
                for r in rows:
                    if r.get('form', '').split('/')[0] not in ('10-K', '10-Q', '20-F', '40-F', '6-K', '10-KT'):
                        continue
                    key = (r.get('start'), r['end'])
                    cur = out.get(key)
                    rank = (-pr, r.get('filed', ''))
                    if cur is None or rank > cur[1]:
                        out[key] = (r['val'], rank)
    return {k: v[0] for k, v in out.items()}


def build(ticker, refresh=False):
    fx = facts(ticker, refresh)
    res = {'ticker': ticker, 'name': fx.get('entityName'), 'annual': {}, 'quarter': {}, 'bs': {}, 'ytd': {}}
    fy_ends = set()
    durs = {}  # 손익 항목의 모든 기간 값(누계 차감으로 빠진 분기를 채우는 데 사용)
    for k in FLOW + CF:
        e = _entries(fx, TAGS[k])
        for (s, en), v in e.items():
            if not s:
                continue
            days = (_d(en) - _d(s)).days
            if 350 <= days <= 380:
                res['annual'].setdefault(en, {})[k] = v
                fy_ends.add(en)
            elif 80 <= days <= 100 and k in FLOW:
                res['quarter'].setdefault(en, {})[k] = v
            if k in FLOW and k != 'eps' and 80 <= days <= 300:
                durs.setdefault(k, {})[(s, en)] = v
            if k in CF and 80 <= days <= 380:
                res['ytd'].setdefault(k, {})[(s, en)] = v
    _split_adjust(res)
    # 빠진 분기 = 누계 차이(6개월−3개월, 9개월−6개월). 예: 상장 직후라 1분기 10-Q가 없는 회사
    for k, d in durs.items():
        for (s, en), v in d.items():
            n = (_d(en) - _d(s)).days
            if n < 150:
                continue
            for (s2, en2), v2 in d.items():
                n2 = (_d(en2) - _d(s2)).days
                if s2 == s and 60 < n - n2 < 110 and en2 < en:          # 같은 시작 누계 → 뒤쪽 분기
                    res['quarter'].setdefault(en, {}).setdefault(k, v - v2)
                if en2 == en and 80 <= n2 <= 100:                         # 누계 − 마지막 분기 → 앞쪽 누계
                    prev_end = (_d(s2) - dt.timedelta(days=1)).isoformat()
                    if 60 < (_d(prev_end) - _d(s)).days < 110:
                        res['quarter'].setdefault(prev_end, {}).setdefault(k, v - v2)
    # 4분기 = 연간 − 같은 회계연도 안의 1~3분기(단독). EPS는 주식 수가 달라 근사값.
    for en in sorted(fy_ends):
        a = res['annual'][en]
        qs = sorted(q for q in res['quarter'] if _d(en) - dt.timedelta(days=330) < _d(q) < _d(en) - dt.timedelta(days=30))
        if len(qs) == 3:
            cur = res['quarter'].setdefault(en, {})
            for k in FLOW:
                if k in a and k not in cur and all(k in res['quarter'][q] for q in qs):
                    cur[k] = a[k] - sum(res['quarter'][q][k] for q in qs)
    for k in STOCK:
        for (s, en), v in _entries(fx, TAGS[k]).items():
            if s is None:
                res['bs'].setdefault(en, {})[k] = v
    for en, r in res['bs'].items():
        r['debt_sum'] = r['debt_total'] if 'debt_total' in r else r.get('debt', 0) + r.get('debt_cur', 0)
    # 주식 수: dei 표지(종류주식이 여러 개면 같은 날짜 값 합계) → 없으면 최근 분기 희석 가중평균
    sh = fx.get('facts', {}).get('dei', {}).get('EntityCommonStockSharesOutstanding', {}).get('units', {}).get('shares', [])
    if sh:
        last_end = max(r['end'] for r in sh)
        byfile = {}
        for r in sh:
            if r['end'] == last_end:
                byfile.setdefault(r.get('accn'), []).append(r['val'])
        res['shares'] = sum(max(byfile.values(), key=len))
        res['shares_date'] = last_end
    else:
        w = fx.get('facts', {}).get('us-gaap', {}).get('WeightedAverageNumberOfDilutedSharesOutstanding', {}).get('units', {}).get('shares', [])
        w = [r for r in w if r.get('start') and 80 <= (_d(r['end']) - _d(r['start'])).days <= 100]
        if w:
            last = max(w, key=lambda r: (r['end'], r.get('filed', '')))
            res['shares'], res['shares_date'] = last['val'], last['end']
    res['ytd'] = {k: {f'{s}|{e}': v for (s, e), v in d.items()} for k, d in res['ytd'].items()}
    return res


SPLITS = (2, 3, 4, 5, 6, 8, 10, 15, 20, 25, 30, 40, 50, 100, 200)


def _split_adjust(res):
    """옛 공시의 EPS는 이후 주식분할이 반영되지 않았다. 순이익÷EPS(암묵 주식 수)를 가장 최근 기간 값과 비교해 분할 배수로 나눈다."""
    imp = {}
    for part in ('annual', 'quarter'):
        for en, r in res[part].items():
            if r.get('eps') and r.get('ni') and r['ni'] > 0 and abs(r['eps']) > 1e-9:
                imp[(part, en)] = r['ni'] / r['eps']
    if not imp:
        return
    ref = imp[max(imp, key=lambda k: k[1])]
    for (part, en), sh in imp.items():
        f = ref / sh
        for cand in SPLITS:
            if abs(f / cand - 1) < 0.12:
                res[part][en]['eps'] /= cand
                break


def apply_split(res, k):
    """최근 공시 뒤에 주식분할(k배)이 있었을 때: 주식 수 ×k, EPS ÷k."""
    res['shares'] *= k
    for part in ('annual', 'quarter'):
        for r in res[part].values():
            if r.get('eps') is not None:
                r['eps'] /= k


def ttm_cf(res, k):
    """현금흐름 TTM = 최근 연간 + (최근 누계 − 1년 전 같은 기간 누계)."""
    y = {tuple(x.split('|')): v for x, v in res['ytd'].get(k, {}).items()}
    if not y:
        return None, None
    last_end = max(e for _, e in y)
    cur = [(s, e) for s, e in y if e == last_end]
    s, e = max(cur, key=lambda p: (_d(p[1]) - _d(p[0])).days)
    days = (_d(e) - _d(s)).days
    if days >= 350:
        return y[(s, e)], e
    fy = [(a, b) for a, b in y if 350 <= (_d(b) - _d(a)).days <= 380 and _d(b) < _d(e)]
    if not fy:
        return None, None
    fa, fb = max(fy, key=lambda p: p[1])
    prev = [(a, b) for a, b in y if abs((_d(b) - (_d(e) - dt.timedelta(days=365))).days) <= 10 and abs((_d(b) - _d(a)).days - days) <= 10]
    if not prev:
        return None, None
    return y[(fa, fb)] + y[(s, e)] - y[prev[0]], e


if __name__ == '__main__':
    import sys
    r = build(sys.argv[1] if len(sys.argv) > 1 else 'NVDA')
    print(r['name'], r.get('shares'), r.get('shares_date'))
    for en in sorted(r['annual'])[-6:]:
        print('A', en, {k: (round(v / 1e9, 2) if abs(v) > 1e3 else v) for k, v in r['annual'][en].items()})
    for en in sorted(r['quarter'])[-9:]:
        print('Q', en, {k: (round(v / 1e9, 2) if abs(v) > 1e3 else v) for k, v in r['quarter'][en].items()})
    for en in sorted(r['bs'])[-3:]:
        print('B', en, {k: round(v / 1e9, 2) for k, v in r['bs'][en].items()})
    print('TTM ocf', ttm_cf(r, 'ocf'), 'capex', ttm_cf(r, 'capex'))
