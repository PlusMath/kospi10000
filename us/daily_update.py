"""미국 시총 Top 100 일일 갱신과 두 PC 더블체크.

두 PC가 같은 스크립트를 예약 실행한다(원래 PC 07:00, 다른 PC 07:10 KST).
- 먼저 실행한 PC: 시세·업종·상세 보고서를 새로 만들고 테스트·게시 검사를 통과하면 main에 push(운영 반영).
- 나중에 실행한 PC: 같은 기준일 결과를 독립적으로 다시 만들어 게시본과 비교만 하고 push하지 않는다.
  먼저 실행한 PC가 실패했으면 나중 PC가 대신 게시한다.
작업은 사용자의 작업 폴더를 건드리지 않도록 %LOCALAPPDATA%/kospi10000/auto 전용 worktree에서 한다.
결과는 %LOCALAPPDATA%/kospi10000/logs 와 NAS(\\\\JHSS\\public\\hermes\\kospi10000-daily, 연결될 때)에 남긴다.

실행: .venv/Scripts/python.exe us/daily_update.py
"""
import datetime as dt
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

MIN_BUILT = 50          # 새로 만든 상세 보고서가 이보다 적으면 수집 장애로 보고 게시하지 않는다
CAP_TOL = 0.005         # 두 PC 시가총액 차이 허용(0.5%)
PER_TOL = 0.01          # 두 PC PER 차이 허용(1%)


def _rel(a, b):
    return abs(a - b) / max(abs(a), abs(b), 1e-12)


def compare_runs(mine, theirs, mine_details, theirs_details):
    """이 PC 결과(mine)와 게시본(theirs)의 차이를 사람이 읽을 문장 목록으로 돌려준다. 같으면 []."""
    if mine.get('as_of_date') != theirs.get('as_of_date'):
        return [f"기준일 다름: 이 PC {mine.get('as_of_date')} / 게시본 {theirs.get('as_of_date')}"]
    issues = []
    a = [s['ticker'] for s in mine['stocks']]
    b = [s['ticker'] for s in theirs['stocks']]
    if a != b:
        only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
        moved = [t for t in a if t in b and a.index(t) != b.index(t)]
        cap = {s['ticker']: s['market_cap_usd'] for s in mine['stocks']}
        # 시총이 0.5% 안쪽으로 붙은 종목끼리 자리만 바뀐 경우는 갱신 시점 차이(참고)로 본다
        tie = not only_a and not only_b and all(
            any(u != t and _rel(cap[t], cap[u]) <= CAP_TOL for u in moved) for t in moved)
        head = '참고: 시총 근소차 종목 순위 바뀜' if tie else '순위 다름'
        issues.append(f"{head}: 이 PC에만 {only_a}, 게시본에만 {only_b}, 순위 바뀐 종목 {len(moved)}곳 {moved[:10]}")
    theirs_by = {s['ticker']: s for s in theirs['stocks']}
    for s in mine['stocks']:
        o = theirs_by.get(s['ticker'])
        if not o:
            continue
        if _rel(s['market_cap_usd'], o['market_cap_usd']) > CAP_TOL:
            issues.append(f"{s['ticker']} 시가총액 다름: 이 PC {s['market_cap_usd']:,.0f} / 게시본 {o['market_cap_usd']:,.0f}")
        if s.get('sector') != o.get('sector'):
            issues.append(f"{s['ticker']} 업종 다름: 이 PC {s.get('sector')} / 게시본 {o.get('sector')}")
    ms, ts = mine_details.get('status', {}), theirs_details.get('status', {})
    for t in sorted(set(ms) | set(ts)):
        x, y = (ms.get(t) or {}).get('status'), (ts.get(t) or {}).get('status')
        if x != y:
            issues.append(f"{t} 상세 상태 다름: 이 PC {x} / 게시본 {y}")
    mm, tm = mine_details.get('metrics', {}), theirs_details.get('metrics', {})
    for t in sorted(set(mm) & set(tm)):
        x, y = mm[t].get('per'), tm[t].get('per')
        if (x is None) != (y is None) or (x is not None and _rel(x, y) > PER_TOL):
            fx = f'{x:.1f}' if x is not None else '없음'
            fy = f'{y:.1f}' if y is not None else '없음'
            issues.append(f"{t} PER 다름: 이 PC {fx} / 게시본 {fy}")
    return issues


def blocking(issues):
    """'참고:'로 시작하는 항목을 뺀 실제 불일치."""
    return [i for i in issues if not i.startswith('참고')]


def publish_problems(snapshot, details, now=None):
    """게시하면 안 되는 이유 목록. 비어 있으면 게시해도 된다."""
    from zoneinfo import ZoneInfo
    problems = []
    as_of = snapshot.get('as_of_date')
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(ZoneInfo('America/New_York'))
    if as_of == now.date().isoformat() and (now.hour, now.minute) < (16, 30):
        problems.append(f'미국 장중 시세(뉴욕 {now:%H:%M}) — 종가 확정 전이라 게시하지 않음')
    built = [t for t, s in details.get('status', {}).items() if s.get('status') == '생성']
    if len(built) < MIN_BUILT:
        problems.append(f'새로 만든 상세 보고서 {len(built)}곳 — 최소 {MIN_BUILT}곳 미만이라 수집 장애로 판단')
    off = [t for t, m in details.get('metrics', {}).items() if m.get('date') != as_of]
    if off:
        problems.append(f'상세 보고서 시세 날짜가 기준일 {as_of}와 다른 종목: {off[:10]}')
    return problems


# ── 실행부 ──
REPO = Path(__file__).resolve().parents[1]
BASE = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'kospi10000'
AUTO = BASE / 'auto'
LOGS = BASE / 'logs'
SHARED = Path(r'\\JHSS\public\hermes\kospi10000-daily')
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'GIT_TERMINAL_PROMPT': '0'}
TESTS = ['tests/integrated_score', 'technical_score/tests', 'tests/us']
log_lines = []


def find_git(argv, which=None):
    """작업 스케줄러는 사용자 셸과 PATH가 달라 git을 못 찾을 수 있다. --git 경로를 우선 쓴다."""
    import shutil
    if '--git' in argv:
        return argv[argv.index('--git') + 1]
    return (which or shutil.which)('git') or 'git'


GIT = find_git(sys.argv)
ENV['PATH'] = os.path.dirname(GIT) + os.pathsep + ENV.get('PATH', '') if os.path.dirname(GIT) else ENV.get('PATH', '')


def log(msg):
    line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    log_lines.append(line)


def run(cmd, cwd=AUTO, check=True, timeout=3600):
    r = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, encoding='utf-8', errors='replace',
                       timeout=timeout)
    tail = (r.stdout + r.stderr).strip().splitlines()[-15:]
    log(f"$ {' '.join(map(str, cmd))} -> {r.returncode}" + ('\n    ' + '\n    '.join(tail) if tail else ''))
    if check and r.returncode:
        raise RuntimeError(f"실패: {' '.join(map(str, cmd))}")
    return r


def git(*args, check=True):
    return run([GIT, *args], check=check, timeout=600)


def published(path):
    r = git('show', f'HEAD:{path}', check=False)
    return json.loads(r.stdout) if r.returncode == 0 else {}


def local(path):
    p = AUTO / path
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}


def prepare_worktree():
    BASE.mkdir(parents=True, exist_ok=True)
    run([GIT, 'fetch', '-q', 'origin'], cwd=REPO, timeout=600)
    if not (AUTO / '.git').exists():
        run([GIT, 'worktree', 'prune'], cwd=REPO)
        run([GIT, 'worktree', 'add', '--detach', str(AUTO), 'origin/main'], cwd=REPO)
    git('fetch', '-q', 'origin')
    git('reset', '-q', '--hard', 'origin/main')   # 자동화 전용 worktree만 초기화한다(원격 기록은 그대로)
    git('clean', '-q', '-fd')


def build():
    py = sys.executable
    run([py, 'us/top100.py'])
    run([py, 'us/build_us.py'])           # 기존 AI·데이터센터 페이지와 QRI
    run([py, 'us/build_us.py', '--top100'])
    tests = run([py, '-m', 'pytest', *TESTS, '--import-mode=importlib', '-q'], check=False)
    return tests.returncode == 0


def push(as_of):
    git('add', '-A', 'us')
    if git('diff', '--cached', '--quiet', check=False).returncode == 0:
        return 'no-change'
    git('commit', '-q', '-m', f'미국 시총 Top 100 일일 갱신 ({as_of}, {socket.gethostname()})')
    if git('push', 'origin', 'HEAD:main', check=False).returncode == 0:
        return 'pushed'
    # 다른 PC나 한국 주식 갱신이 먼저 push함
    git('fetch', '-q', 'origin')
    if json.loads(git('show', 'origin/main:us/data/top100.json').stdout).get('as_of_date') == as_of:
        return 'other-published'
    if git('merge', '--no-edit', 'origin/main', check=False).returncode:
        git('merge', '--abort', check=False)
        return 'conflict'
    return 'pushed' if git('push', 'origin', 'HEAD:main', check=False).returncode == 0 else 'push-failed'


def write_report(report):
    LOGS.mkdir(parents=True, exist_ok=True)
    name = f"{dt.date.today().isoformat()}_{socket.gethostname()}"
    text = json.dumps(report, ensure_ascii=False, indent=1)
    (LOGS / f'{name}.json').write_text(text, encoding='utf-8')
    (LOGS / f'{name}.log').write_text('\n'.join(log_lines), encoding='utf-8')
    try:
        SHARED.mkdir(exist_ok=True)
        (SHARED / f'{name}.json').write_text(text, encoding='utf-8')
    except OSError as e:
        log(f'NAS 기록 실패(로컬에만 저장): {e}')


def main():
    dry = '--dry-run' in sys.argv[1:]   # 게시 경로까지 검사하되 push하지 않음(시험용)
    report: dict = {'host': socket.gethostname(), 'started': dt.datetime.now().isoformat(timespec='seconds')}
    try:
        prepare_worktree()
        theirs, theirs_d = published('us/data/top100.json'), published('us/data/top100_details.json')
        report['published_as_of'] = theirs.get('as_of_date')
        tests_ok = build()
        mine, mine_d = local('us/data/top100.json'), local('us/data/top100_details.json')
        as_of = mine.get('as_of_date')
        report.update(as_of=as_of, tests_ok=tests_ok,
                      built=sum(1 for s in mine_d.get('status', {}).values() if s.get('status') == '생성'))
        if as_of == theirs.get('as_of_date') and not dry:
            report['mode'] = 'verify'
            report['issues'] = compare_runs(mine, theirs, mine_d, theirs_d)
        else:
            problems = publish_problems(mine, mine_d) + ([] if tests_ok else ['테스트 실패'])
            report['problems'] = problems
            if problems:
                report['mode'] = 'blocked'
            elif dry:
                git('add', '-A', 'us')
                report['mode'] = 'dry-run'
                report['would_commit'] = git('diff', '--cached', '--stat').stdout.strip().splitlines()[-1:]
            else:
                report['mode'] = push(as_of)
                if report['mode'] == 'other-published':   # 거의 동시에 다른 PC가 게시 → 비교로 전환
                    git('reset', '-q', '--hard', 'origin/main')
                    report['issues'] = compare_runs(mine, local('us/data/top100.json'),
                                                    mine_d, local('us/data/top100_details.json'))
                    report['mode'] = 'verify'
    except Exception as e:  # noqa: BLE001
        report['mode'] = 'error'
        report['error'] = f'{type(e).__name__}: {e}'
    report['finished'] = dt.datetime.now().isoformat(timespec='seconds')
    log(f"결과: {report.get('mode')} 기준일 {report.get('as_of')} 문제 {report.get('problems') or report.get('issues') or report.get('error') or '없음'}")
    write_report(report)
    ok = report['mode'] in ('pushed', 'no-change', 'dry-run') or (report['mode'] == 'verify' and not blocking(report.get('issues', [])))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
