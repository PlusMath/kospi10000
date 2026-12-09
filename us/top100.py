"""Validated US-listed company universe, including foreign issuers and ADRs.

Nasdaq supplies the discovery universe. No country filter is applied.
Company share classes are represented once, never summed.
"""
from __future__ import annotations

import math
import re

NASDAQ_URL = 'https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=10000&download=true'
NON_EQUITY = re.compile(r'preferred|preference|warrant|\bright\b|\brights\b|exchange.traded|\bETF\b|\bETN\b|closed.end|\bfund\b|\bnotes?\b|\bdebentures?\b|\bbonds?\b|\bZONES\b', re.I)
CLASS_GROUPS = {'GOOG': 'GOOGL', 'GOOGL': 'GOOGL', 'BRK/A': 'BRK/B', 'BRK/B': 'BRK/B'}


def number(value):
    try:
        result = float(str(value).replace(',', '').replace('$', '').replace('%', '').strip())
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def select_companies(rows):
    groups = {}
    for row in rows:
        ticker = row['symbol'].strip()
        name = row['name'].strip()
        cap = number(row.get('marketCap'))
        if not cap or cap <= 0 or NON_EQUITY.search(name):
            continue
        key = CLASS_GROUPS.get(ticker, ticker)
        item = {'ticker': ticker, 'name': name, 'name_en': name,
                'sector': row.get('sector') or '미분류', 'country': row.get('country') or '',
                'market_cap_usd': cap, 'price_usd': number(row.get('lastsale')),
                'change_pct': number(row.get('pctchange')), 'aliases': [],
                'quote_date': None, 'detail_page': None}
        groups.setdefault(key, []).append(item)
    selected = []
    for key, items in groups.items():
        representative = next((x for x in items if x['ticker'] == key), items[0])
        representative['aliases'] = sorted(x['ticker'] for x in items if x is not representative)
        selected.append(representative)
    return sorted(selected, key=lambda x: (-x['market_cap_usd'], x['ticker']))


def validate_snapshot(payload):
    stocks = payload['stocks']
    if len(stocks) != 100:
        raise ValueError('Expected exactly 100 companies')
    tickers = [x['ticker'] for x in stocks]
    companies = [CLASS_GROUPS.get(t, t) for t in tickers]
    if len(set(companies)) != 100:
        raise ValueError('duplicate company or ticker')
    if not payload.get('as_of_date'):
        raise ValueError('Missing quote date')
    previous = float('inf')
    for rank, stock in enumerate(stocks, 1):
        cap = number(stock.get('market_cap_usd'))
        price = number(stock.get('price_usd'))
        if cap is None or cap <= 0 or price is None or price <= 0:
            raise ValueError(f'Invalid price/cap for {stock["ticker"]}')
        if cap > previous or stock.get('rank') != rank:
            raise ValueError('Invalid ranking order')
        if stock.get('quote_date') != payload['as_of_date']:
            raise ValueError(f'Inconsistent quote date: {stock["ticker"]}')
        page = stock.get('detail_page')
        if page is not None and not re.fullmatch(r'[A-Za-z0-9._-]+\.html', page):
            raise ValueError('Unsafe detail page')
        previous = cap


def yahoo_symbol(ticker):
    return ticker.replace('/', '-')


def new_york_date(timestamp):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(int(timestamp), ZoneInfo('America/New_York')).date().isoformat()


SECTORS_KO = {
    'Technology': '기술', 'Telecommunications': '통신', 'Health Care': '헬스케어', 'Finance': '금융',
    'Real Estate': '부동산', 'Consumer Discretionary': '경기소비재', 'Consumer Staples': '필수소비재',
    'Industrials': '산업재', 'Energy': '에너지', 'Utilities': '유틸리티', 'Basic Materials': '소재',
}
# Yahoo(Morningstar) 업종. Nasdaq 업종은 비자·마스터카드를 경기소비재, 필립모리스를 헬스케어로 두는 등 부정확해 우선 쓴다.
YAHOO_SECTORS_KO = {
    'Technology': '기술', 'Financial Services': '금융', 'Healthcare': '헬스케어',
    'Communication Services': '커뮤니케이션', 'Consumer Cyclical': '경기소비재', 'Consumer Defensive': '필수소비재',
    'Industrials': '산업재', 'Energy': '에너지', 'Basic Materials': '소재', 'Real Estate': '부동산', 'Utilities': '유틸리티',
}


def apply_sectors(snapshot, sectors):
    """Yahoo 업종이 있는 종목은 그 업종으로 바꾸고, 없으면 Nasdaq 업종을 그대로 둔다."""
    for stock in snapshot['stocks']:
        info = sectors.get(stock['ticker']) or {}
        if info.get('sector'):
            stock['sector'] = YAHOO_SECTORS_KO.get(info['sector'], info['sector'])
        if info.get('industry'):
            stock['industry'] = info['industry']
    snapshot['source']['sector'] = 'Yahoo Finance 업종(없으면 Nasdaq 업종)'
    return snapshot


def fetch_yahoo_sectors(tickers):
    import concurrent.futures
    import yfinance as yf

    def one(ticker):
        try:
            info = yf.Ticker(yahoo_symbol(ticker.replace('.', '/'))).get_info()
            return ticker, {'sector': info.get('sector'), 'industry': info.get('industry')}
        except Exception:  # noqa: BLE001 — 실패한 종목은 Nasdaq 업종 유지
            return ticker, {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        return dict(pool.map(one, tickers))


def build_snapshot(nasdaq_rows, yahoo_quotes, generated_at, detail_pages=(), names_ko=None):
    names_ko = names_ko or {}
    nasdaq = {yahoo_symbol(row['symbol'].strip()): row for row in nasdaq_rows}
    rows = []
    for quote in yahoo_quotes:
        source = nasdaq.get(quote.get('symbol'))
        if not source:
            continue
        rows.append({**source, 'marketCap': quote.get('marketCap'),
                     'lastsale': quote.get('regularMarketPrice'),
                     'pctchange': quote.get('regularMarketChangePercent'),
                     '_quote': quote})
    selected = select_companies(rows)[:100]
    dates = set()
    stocks = []
    for rank, item in enumerate(selected, 1):
        quote = next(x['_quote'] for x in rows if x['symbol'] == item['ticker'])
        date = new_york_date(quote['regularMarketTime'])
        dates.add(date)
        ticker = item['ticker'].replace('/', '.')
        page = f'{ticker}.html' if ticker in detail_pages else None
        stocks.append({**item, 'rank': rank, 'ticker': ticker,
                       'aliases': [x.replace('/', '.') for x in item['aliases']],
                       'name': names_ko.get(ticker) or quote.get('displayName') or quote.get('shortName') or item['name'],
                       'name_en': quote.get('longName') or item['name_en'],
                       'sector': SECTORS_KO.get(item['sector'], item['sector']),
                       'quote_date': date, 'detail_page': page})
    snapshot = {
        'schema_version': 1, 'generated_at': generated_at,
        'as_of_date': next(iter(dates)) if len(dates) == 1 else None,
        'source': {'name': 'Yahoo Finance screener + Nasdaq listing filter',
                   'url': 'https://finance.yahoo.com/research-hub/screener/'},
        'selection': {'description': '미국 거래소 상장 보통주·ADR 기준, 해외 기업 포함. 우선주·채권·펀드·ETF 제외, 복수 상장 클래스는 회사당 1개.'},
        'stocks': stocks, 'extras': [],
    }
    validate_snapshot(snapshot)
    return snapshot


def fetch_nasdaq_rows(session=None):
    import requests
    session = session or requests.Session()
    response = session.get(NASDAQ_URL, timeout=30, headers={
        'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json', 'Referer': 'https://www.nasdaq.com/'})
    response.raise_for_status()
    rows = response.json()['data']['rows']
    if len(rows) < 5000:
        raise ValueError(f'Nasdaq universe too small: {len(rows)}')
    return rows


def fetch_yahoo_quotes(size=250):
    import yfinance as yf
    query = yf.EquityQuery('is-in', ['exchange', 'NMS', 'NYQ', 'NGM', 'NCM', 'ASE'])
    quotes = yf.screen(query, size=size, sortField='intradaymarketcap', sortAsc=False).get('quotes', [])
    if len(quotes) < 150:
        raise ValueError(f'Yahoo screener returned too few quotes: {len(quotes)}')
    return quotes


def write_snapshot(path, snapshot):
    import json
    from pathlib import Path
    validate_snapshot(snapshot)
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def fetch_naver_names(tickers):
    import concurrent.futures
    import requests

    def one(ticker):
        base = {'BRK.B': 'BRKb', 'BRK.A': 'BRKa'}.get(ticker) or ticker
        for code in (base + '.O', base, base + '.N', base + '.K'):
            try:
                response = requests.get(f'https://api.stock.naver.com/stock/{code}/basic',
                                        headers={'User-Agent': 'Mozilla/5.0'}, timeout=8)
                data = response.json() if response.ok else {}
                if data.get('symbolCode') == base.replace('.', '') or data.get('stockName'):
                    return ticker, data.get('stockName')
            except (requests.RequestException, ValueError):
                pass
        return ticker, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        return {ticker: name for ticker, name in pool.map(one, tickers) if name}


def legacy_extras(here):
    """Existing AI/data-center coverage, kept as an optional view in the same item schema."""
    import json
    from pathlib import Path
    here = Path(here)
    path = here / 'data' / 'metrics.json'
    metrics = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    items = []
    for ticker, data in metrics.items():
        page = f'{ticker}.html' if (here / f'{ticker}.html').is_file() else None
        cap = number(data.get('mcap'))
        items.append({'ticker': ticker, 'name': data.get('short') or data.get('name') or ticker,
                      'name_en': data.get('name') or ticker, 'sector': data.get('group') or '미분류',
                      'market_cap_usd': cap if cap and cap > 0 else None,
                      'price_usd': number(data.get('px')), 'change_pct': number(data.get('chg')),
                      'quote_date': data.get('date'), 'detail_page': page, 'aliases': [],
                      'intrinsic': intrinsic_summary(data.get('iv'))})
    items.sort(key=lambda x: (x['market_cap_usd'] is None, -(x['market_cap_usd'] or 0), x['ticker']))
    for rank, item in enumerate(items, 1):
        item['rank'] = rank
    return items


def intrinsic_summary(iv):
    """상세페이지 내재가치 박스 결과(build_us.iv_box) → 목록 열용 {status, low, high}. 없으면 None."""
    if not isinstance(iv, dict) or iv.get('status') not in ('ok', 'hold', 'error'):
        return None
    if iv['status'] != 'ok':
        return {'status': iv['status']}
    low, high = number(iv.get('low')), number(iv.get('high'))
    if not low or not high or low <= 0 or high < low:
        return None
    return {'status': 'ok', 'low': low, 'high': high}


def intrinsic_lookup(here):
    """티커 → 내재가치 요약. Top 100 상세(top100_details.json)를 우선, 없으면 기존 AI·데이터센터(metrics.json)."""
    import json
    out = {}
    for name, key in (('metrics.json', None), ('top100_details.json', 'metrics')):
        path = here / 'data' / name
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        for ticker, row in (data.get(key, {}) if key else data).items():
            summary = intrinsic_summary((row or {}).get('iv'))
            if summary:
                out[ticker] = summary
    return out


def write_index(here):
    """Render us/index.html from the validated snapshot; leave the old page untouched on failure."""
    import json
    import sys
    from pathlib import Path
    module_dir = str(Path(__file__).resolve().parent)
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)
    from render_top100 import render
    here = Path(here)
    snapshot = json.loads((here / 'data' / 'top100.json').read_text(encoding='utf-8'))
    validate_snapshot(snapshot)
    ivs = intrinsic_lookup(here)
    for stock in snapshot['stocks']:
        page = f"{stock['ticker']}.html"
        stock['detail_page'] = page if (here / page).is_file() else None
        stock['intrinsic'] = ivs.get(stock['ticker']) if stock['detail_page'] else None
    snapshot['extras'] = legacy_extras(here)
    html = render(snapshot, here)
    target = here / 'index.html'
    temporary = target.with_suffix('.html.tmp')
    temporary.write_text(html, encoding='utf-8', newline='\r\n')
    temporary.replace(target)


def main():
    import json
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    here = Path(__file__).resolve().parent
    if '--sectors' in sys.argv[1:]:  # 시세는 그대로 두고 업종만 다시 받기
        path = here / 'data' / 'top100.json'
        snapshot = json.loads(path.read_text(encoding='utf-8'))
        apply_sectors(snapshot, fetch_yahoo_sectors([s['ticker'] for s in snapshot['stocks']]))
        write_snapshot(path, snapshot)
        write_index(here)
        print(f"updated sectors for {len(snapshot['stocks'])} companies (as of {snapshot['as_of_date']})")
        return
    metrics_path = here / 'data' / 'metrics.json'
    metrics = json.loads(metrics_path.read_text(encoding='utf-8')) if metrics_path.exists() else {}
    names_ko = {ticker: data.get('short') or data.get('name') for ticker, data in metrics.items()}
    pages = {p.stem for p in here.glob('*.html') if p.name != 'index.html'}
    nasdaq_rows, yahoo_quotes = fetch_nasdaq_rows(), fetch_yahoo_quotes()
    generated_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    draft = build_snapshot(nasdaq_rows, yahoo_quotes, generated_at, pages, names_ko)
    names_ko.update(fetch_naver_names([s['ticker'] for s in draft['stocks'] if s['ticker'] not in names_ko]))
    snapshot = build_snapshot(nasdaq_rows, yahoo_quotes, generated_at, pages, names_ko)
    apply_sectors(snapshot, fetch_yahoo_sectors([s['ticker'] for s in snapshot['stocks']]))
    write_snapshot(here / 'data' / 'top100.json', snapshot)
    write_index(here)
    print(f"wrote {len(snapshot['stocks'])} companies as of {snapshot['as_of_date']} and index.html")


if __name__ == '__main__':
    main()
