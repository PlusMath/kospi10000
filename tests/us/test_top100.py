import importlib.util
from pathlib import Path


def module():
    path = Path(__file__).resolve().parents[2] / 'us' / 'top100.py'
    assert path.is_file(), 'US Top100 data pipeline is not implemented'
    spec = importlib.util.spec_from_file_location('top100_under_test', path)
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def row(ticker, name, cap, country='United States'):
    return {'symbol': ticker, 'name': name, 'marketCap': str(cap), 'lastsale': '$100.00',
            'pctchange': '1.00%', 'country': country, 'sector': 'Technology'}


def test_select_companies_includes_foreign_adrs_and_deduplicates_classes():
    m = module()
    rows = [row('GOOG', 'Alphabet Inc. Class C Capital Stock', 999),
            row('GOOGL', 'Alphabet Inc. Class A Common Stock', 1000),
            row('TSM', 'Taiwan Semiconductor Manufacturing Company Ltd.', 900, 'Taiwan'),
            row('BABA', 'Alibaba Group Holding Limited American Depositary Shares', 800, 'China'),
            row('GOOGM', 'Alphabet Inc. Depositary Shares Mandatory Convertible Preferred Stock', 700),
            row('CCZ', 'Comcast Holdings ZONES', 600)]
    selected = m.select_companies(rows)
    assert [r['ticker'] for r in selected] == ['GOOGL', 'TSM', 'BABA']
    assert selected[0]['aliases'] == ['GOOG']


def test_build_snapshot_uses_yahoo_company_caps_and_nasdaq_security_filter():
    m = module()
    nasdaq = [row('KOF', 'Coca-Cola FEMSA ADS', 195_000), row('TSM', 'Taiwan Semiconductor ADS', 10, 'Taiwan'),
              row('TBB', 'AT&T Inc. 5.350% Notes', 999_999)]
    for i in range(99):
        nasdaq.append(row(f'C{i}', f'Company {i} Common Stock', i + 1))
    ts = 1796677201
    yahoo = [{'symbol': 'TSM', 'marketCap': 500_000, 'regularMarketPrice': 300,
              'regularMarketChangePercent': 1.2, 'regularMarketTime': ts, 'longName': 'TSMC'},
             {'symbol': 'KOF', 'marketCap': 24_000, 'regularMarketPrice': 116,
              'regularMarketChangePercent': 0.7, 'regularMarketTime': ts, 'longName': 'KOF'},
             {'symbol': 'TBB', 'marketCap': 1_000_000, 'regularMarketPrice': 25,
              'regularMarketChangePercent': 0, 'regularMarketTime': ts, 'longName': 'AT&T'}]
    yahoo += [{'symbol': f'C{i}', 'marketCap': 100_000 + i, 'regularMarketPrice': 10,
               'regularMarketChangePercent': 0, 'regularMarketTime': ts, 'longName': f'C{i}'} for i in range(99)]
    snapshot = m.build_snapshot(nasdaq, yahoo, generated_at='2026-12-08T10:00:00+00:00')
    assert snapshot['as_of_date'] == '2026-12-07'
    assert snapshot['stocks'][0]['ticker'] == 'TSM'
    assert snapshot['stocks'][0]['market_cap_usd'] == 500_000
    assert 'KOF' not in [s['ticker'] for s in snapshot['stocks']]
    assert 'TBB' not in [s['ticker'] for s in snapshot['stocks']]
    m.validate_snapshot(snapshot)


def test_validate_snapshot_requires_exact_count_unique_companies_and_sorted_cap():
    import pytest
    m = module()
    assert callable(getattr(m, 'validate_snapshot', None)), 'snapshot validation is missing'
    stocks = [{'rank': i + 1, 'ticker': f'S{i}', 'market_cap_usd': 200-i,
               'price_usd': 10, 'change_pct': 0, 'quote_date': '2026-12-07',
               'detail_page': None, 'aliases': []} for i in range(100)]
    payload = {'stocks': stocks, 'as_of_date': '2026-12-07', 'generated_at': '2026-12-08T10:00:00+00:00'}
    m.validate_snapshot(payload)
    with pytest.raises(ValueError, match='100'):
        m.validate_snapshot({**payload, 'stocks': stocks[:-1]})
    with pytest.raises(ValueError, match='duplicate'):
        m.validate_snapshot({**payload, 'stocks': [stocks[0]] * 100})
    with pytest.raises(ValueError, match='order'):
        m.validate_snapshot({**payload, 'stocks': stocks[::-1]})
    with pytest.raises(ValueError, match='date'):
        m.validate_snapshot({**payload, 'stocks': [{**stocks[0], 'quote_date': '2026-12-04'}] + stocks[1:]})


def snapshot_payload():
    return {'schema_version': 1, 'generated_at': '2026-12-08T10:00:00+00:00', 'as_of_date': '2026-12-07',
            'source': {'name': 'test', 'url': 'https://example.com'}, 'selection': {'description': 'test'},
            'stocks': [{'rank': i + 1, 'ticker': f'S{i}', 'name': f'S{i}', 'name_en': f'S{i}', 'sector': '기술',
                        'market_cap_usd': 200 - i, 'price_usd': 10, 'change_pct': 0, 'quote_date': '2026-12-07',
                        'detail_page': None, 'aliases': []} for i in range(100)], 'extras': []}


def test_write_index_renders_snapshot_with_existing_ai_extras(tmp_path):
    import json
    m = module()
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'top100.json').write_text(json.dumps(snapshot_payload()), encoding='utf-8')
    (tmp_path / 'data' / 'metrics.json').write_text(json.dumps({
        'NVDA': {'ticker': 'NVDA', 'group': 'GPU', 'name': 'NVIDIA Corporation', 'short': '엔비디아',
                 'px': 100.0, 'chg': 1.5, 'date': '2026-12-07', 'mcap': 1000.0},
        'SMALL': {'ticker': 'SMALL', 'group': '전력', 'name': 'Small Co', 'px': None, 'chg': None,
                  'date': None, 'mcap': None, 'excluded': '20-F'}}), encoding='utf-8')
    (tmp_path / 'NVDA.html').write_text('detail', encoding='utf-8')
    (tmp_path / 'templates').mkdir()
    (tmp_path / 'templates' / 'index.html').write_text('<script>{{TOP100_DATA}}</script>', encoding='utf-8')
    m.write_index(tmp_path)
    html = (tmp_path / 'index.html').read_text(encoding='utf-8')
    data = json.loads(html.removeprefix('<script>').removesuffix('</script>'))
    assert len(data['stocks']) == 100
    assert [x['ticker'] for x in data['extras']] == ['NVDA', 'SMALL']
    assert data['extras'][0]['detail_page'] == 'NVDA.html'
    assert data['extras'][1]['market_cap_usd'] is None


def test_apply_sectors_prefers_yahoo_sector_and_keeps_fallback(tmp_path):
    m = module()
    payload = snapshot_payload()
    payload['stocks'][0]['sector'] = '경기소비재'
    payload['stocks'][1]['sector'] = '미분류'
    m.apply_sectors(payload, {'S0': {'sector': 'Financial Services', 'industry': 'Credit Services'},
                              'S1': {'sector': None, 'industry': None},
                              'S2': {'sector': 'Brand New Sector', 'industry': 'X'}})
    assert payload['stocks'][0]['sector'] == '금융'
    assert payload['stocks'][0]['industry'] == 'Credit Services'
    assert payload['stocks'][1]['sector'] == '미분류'
    assert 'industry' not in payload['stocks'][1]
    assert payload['stocks'][2]['sector'] == 'Brand New Sector'
    assert 'Yahoo' in payload['source']['sector']
    m.validate_snapshot(payload)


def test_write_index_links_detail_pages_that_exist_now(tmp_path):
    import json
    m = module()
    (tmp_path / 'data').mkdir()
    payload = snapshot_payload()
    payload['stocks'][0]['detail_page'] = 'S0.html'
    (tmp_path / 'data' / 'top100.json').write_text(json.dumps(payload), encoding='utf-8')
    (tmp_path / 'S1.html').write_text('new detail', encoding='utf-8')
    (tmp_path / 'templates').mkdir()
    (tmp_path / 'templates' / 'index.html').write_text('<script>{{TOP100_DATA}}</script>', encoding='utf-8')
    m.write_index(tmp_path)
    html = (tmp_path / 'index.html').read_text(encoding='utf-8')
    data = json.loads(html.removeprefix('<script>').removesuffix('</script>'))
    assert data['stocks'][0]['detail_page'] is None
    assert data['stocks'][1]['detail_page'] == 'S1.html'


def test_write_index_refuses_invalid_snapshot_without_overwriting(tmp_path):
    import json
    import pytest
    m = module()
    (tmp_path / 'data').mkdir()
    bad = snapshot_payload()
    bad['stocks'] = bad['stocks'][:99]
    (tmp_path / 'data' / 'top100.json').write_text(json.dumps(bad), encoding='utf-8')
    (tmp_path / 'index.html').write_text('previous', encoding='utf-8')
    with pytest.raises(ValueError):
        m.write_index(tmp_path)
    assert (tmp_path / 'index.html').read_text(encoding='utf-8') == 'previous'
