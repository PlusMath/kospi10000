import importlib.util
from pathlib import Path

US = Path(__file__).resolve().parents[2] / 'us'


def module():
    spec = importlib.util.spec_from_file_location('daily_update_under_test', US / 'daily_update.py')
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def snap(as_of='2026-12-08', caps=(300.0, 200.0, 100.0), tickers=('A', 'B', 'C'), sectors=None):
    sectors = sectors or ['기술'] * len(tickers)
    return {'as_of_date': as_of, 'stocks': [
        {'rank': i + 1, 'ticker': t, 'market_cap_usd': c, 'sector': s}
        for i, (t, c, s) in enumerate(zip(tickers, caps, sectors))]}


def details(as_of='2026-12-08', status=None, per=None):
    status = status or {'A': '생성', 'B': '생성', 'C': '보류'}
    per = per or {'A': 20.0, 'B': None}
    return {'as_of_date': as_of, 'status': {t: {'status': s} for t, s in status.items()},
            'metrics': {t: {'per': p, 'date': as_of} for t, p in per.items()}}


def test_find_git_prefers_explicit_path_then_path_lookup():
    m = module()
    assert m.find_git(['x.py', '--git', r'C:\tools\git.exe']) == r'C:\tools\git.exe'
    assert m.find_git(['x.py'], which=lambda _: r'C:\Git\cmd\git.exe') == r'C:\Git\cmd\git.exe'
    assert m.find_git(['x.py'], which=lambda _: None) == 'git'


def test_compare_runs_matches_identical_results():
    m = module()
    assert m.compare_runs(snap(), snap(), details(), details()) == []


def test_compare_runs_reports_every_kind_of_difference():
    m = module()
    issues = m.compare_runs(
        snap(caps=(300.0, 200.0, 100.0)),
        snap(caps=(300.0, 210.0, 100.2), sectors=['기술', '금융', '기술']),
        details(status={'A': '생성', 'B': '보류', 'C': '보류'}, per={'A': 20.0, 'B': None}),
        details(per={'A': 21.0, 'B': None}))
    text = '\n'.join(issues)
    assert 'B' in text and '시가총액' in text
    assert 'C' not in [i.split()[0] for i in issues if '시가총액' in i]   # 0.2% 차이는 허용
    assert '업종' in text
    assert '상세' in text and '보류' in text
    assert 'PER' in text and '20.0' in text and '21.0' in text


def test_compare_runs_treats_near_tie_swap_as_note():
    m = module()
    # 실제 사례: BHP·TTE 시총 차이 0.04%라 갱신 시점에 따라 71·72위가 바뀜
    mine = snap(tickers=('A', 'B', 'C'), caps=(300.0, 193.13, 193.04))
    theirs = snap(tickers=('A', 'C', 'B'), caps=(300.0, 193.25, 193.13))
    issues = m.compare_runs(mine, theirs, details(), details())
    assert issues and all(i.startswith('참고') for i in issues)
    assert m.blocking(issues) == []
    assert m.blocking(['참고: x', 'B PER 다름']) == ['B PER 다름']


def test_compare_runs_reports_rank_and_date_mismatch():
    m = module()
    assert any('순위' in i for i in m.compare_runs(snap(tickers=('A', 'C', 'B')), snap(), details(), details()))
    issues = m.compare_runs(snap(as_of='2026-12-09'), snap(), details(), details())
    assert len(issues) == 1 and '기준일' in issues[0]


def test_publish_problems_blocks_small_or_mixed_date_builds():
    import datetime as dt
    m = module()
    after = dt.datetime(2026, 12, 9, 7, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    good = details(status={f'T{i}': '생성' for i in range(60)}, per={f'T{i}': 10.0 for i in range(60)})
    assert m.publish_problems(snap(), good, now=after) == []
    few = details(status={f'T{i}': '생성' for i in range(10)}, per={})
    assert any('50' in p for p in m.publish_problems(snap(), few, now=after))
    mixed = details(status={f'T{i}': '생성' for i in range(60)}, per={f'T{i}': 10.0 for i in range(60)})
    mixed['metrics']['T3']['date'] = '2026-12-05'
    assert any('T3' in p for p in m.publish_problems(snap(), mixed, now=after))


def test_publish_problems_blocks_intraday_snapshot():
    import datetime as dt
    from zoneinfo import ZoneInfo
    m = module()
    status = {f'T{i}': '생성' for i in range(60)}
    per = {f'T{i}': 10.0 for i in range(60)}
    good = details(status=status, per=per)
    ny = ZoneInfo('America/New_York')
    during = dt.datetime(2026, 12, 8, 11, 0, tzinfo=ny)
    after = dt.datetime(2026, 12, 8, 17, 0, tzinfo=ny)
    assert any('장중' in p for p in m.publish_problems(snap(), good, now=during))
    assert m.publish_problems(snap(), good, now=after) == []
    # 전날 종가 스냅샷은 다음 날 장중에도 게시할 수 있다
    assert m.publish_problems(snap(as_of='2026-12-07'), details(as_of='2026-12-07', status=status, per=per),
                              now=during) == []
