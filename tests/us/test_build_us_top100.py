import importlib.util
import sys
from pathlib import Path

US = Path(__file__).resolve().parents[2] / 'us'


def build_us():
    sys.path.insert(0, str(US))
    spec = importlib.util.spec_from_file_location('build_us_under_test', US / 'build_us.py')
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def stock(ticker, sector='기술', country='United States', page=None, industry=None):
    s = {'ticker': ticker, 'sector': sector, 'country': country, 'detail_page': page,
         'market_cap_usd': 1000.0, 'price_usd': 10.0}
    if industry:
        s['industry'] = industry
    return s


def test_top100_plan_targets_us_companies_without_pages_and_defers_foreign_adrs():
    b = build_us()
    plan = b.top100_plan([stock('NVDA', page='NVDA.html'), stock('JPM', '금융', industry='Banks - Diversified'),
                          stock('BRK.B', '미분류'), stock('TSM', country='Taiwan'),
                          stock('WMT', '필수소비재', page='WMT.html')])
    by = {p['ticker']: p for p in plan}
    assert by['NVDA']['build_page'] is False
    assert by['JPM'] == {'ticker': 'JPM', 'sec': 'JPM', 'group': '금융', 'industry': 'Banks - Diversified',
                         'build_page': True, 'skip': None, 'company_cap': 1000.0}
    assert by['BRK.B']['sec'] == 'BRK-B'
    assert by['BRK.B']['group'] == '금융'
    assert by['TSM']['build_page'] is False
    assert 'ADR' in by['TSM']['skip']
    # 이전 실행에서 만든 Top 100 페이지는 다음 갱신 때 다시 만든다(기존 AI 테마 페이지만 보존)
    assert by['WMT']['build_page'] is True


def test_peer_set_prefers_same_industry_when_three_or_more():
    b = build_us()
    ms = [{'ticker': t, 'mcap': c, 'industry': i} for t, c, i in [
        ('JPM', 900.0, 'Banks'), ('V', 800.0, 'Credit'), ('MA', 600.0, 'Credit'), ('BAC', 500.0, 'Banks'),
        ('AXP', 300.0, 'Credit'), ('WFC', 250.0, 'Banks'), ('BLK', 200.0, 'Asset')]]
    peers, label = b.peer_set(ms, 'V', 'Credit')
    assert [p['ticker'] for p in peers] == ['V', 'MA', 'AXP']
    assert label == 'Credit'
    peers, label = b.peer_set(ms, 'BLK', 'Asset')
    assert len(peers) == 7 and label is None
    peers, label = b.peer_set(ms, 'BLK', None)
    assert label is None


def test_reconcile_shares_uses_company_cap_when_sec_share_count_disagrees():
    b = build_us()
    f = {'shares': 100.0, 'annual': {'2025-12-31': {'eps': 3000.0}}, 'quarter': {'2025-09-30': {'eps': 750.0}}}
    note = b.reconcile_shares(f, px=10.0, company_cap=10_000.0, ticker='BRK.B')
    assert f['shares'] == 1000.0
    assert f['annual']['2025-12-31']['eps'] == 2.0
    assert f['quarter']['2025-09-30']['eps'] == 0.5
    assert 'Class B' in note
    g = {'shares': 1000.0, 'annual': {}, 'quarter': {}}
    assert b.reconcile_shares(g, px=10.0, company_cap=10_200.0, ticker='AAPL') is None
    assert g['shares'] == 1000.0


def test_fill_missing_eps_when_latest_quarters_lack_eps():
    b = build_us()
    f = {'shares': 10.0, 'annual': {'2025': {'ni': 50.0, 'eps': None}, '2024': {'ni': 40.0, 'eps': 3.9}},
         'quarter': {'q1': {'ni': 5.0}, 'q2': {'ni': None}}}
    assert b.fill_missing_eps(f) is True
    assert f['annual']['2025']['eps'] == 5.0
    assert f['annual']['2024']['eps'] == 3.9
    assert f['quarter']['q1']['eps'] == 0.5
    assert f['quarter']['q2'].get('eps') is None
    g = {'shares': 10.0, 'annual': {'2025': {'ni': 50.0, 'eps': None}},
         'quarter': {q: {'ni': 5.0, 'eps': 0.4} for q in ('q1', 'q2', 'q3', 'q4')}}
    assert b.fill_missing_eps(g) is False
    assert g['annual']['2025']['eps'] is None


def test_top100_gate_rejects_cap_mismatch_and_missing_earnings():
    b = build_us()
    good = {'mcap': 1000.0, 'ttm': {'rev': 5.0, 'ni': 1.0, 'eps': 0.1}}
    assert b.top100_gate(good, {'annual': {'a': 1, 'b': 2, 'c': 3}}, 1050.0) is None
    assert '시가총액' in b.top100_gate(dict(good, mcap=500.0), {'annual': {'a': 1}}, 1000.0)
    assert '매출' in b.top100_gate(dict(good, ttm={'ni': 1.0}), {'annual': {'a': 1}}, 1000.0)
    assert '연간' in b.top100_gate(good, {'annual': {}}, 1000.0)


def test_peer_window_keeps_nearest_market_caps_and_self():
    b = build_us()
    group = [{'ticker': f'T{i}', 'mcap': float(100 - i)} for i in range(30)]
    peers = b.peer_window(group, 'T15', size=9)
    assert [p['ticker'] for p in peers] == [f'T{i}' for i in range(11, 20)]
    assert [p['ticker'] for p in b.peer_window(group, 'T0', size=9)] == [f'T{i}' for i in range(9)]
