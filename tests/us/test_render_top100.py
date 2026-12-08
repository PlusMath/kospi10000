"""US listing tests. All payloads here are synthetic test fixtures, not market data."""
import importlib.util
import json
from pathlib import Path
import re
import pytest


@pytest.fixture(scope="module")
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch(channel="msedge", headless=True)
        except sync.Error as exc:
            pytest.skip(f"Microsoft Edge browser unavailable: {exc}")
        yield instance
        instance.close()


@pytest.fixture
def open_listing(browser):
    contexts = []

    def open_page(data, storage=None, blocked_storage=False, viewport=None):
        context = browser.new_context(viewport=viewport or {"width": 1280, "height": 900})
        contexts.append(context)
        if storage is not None:
            context.add_init_script("localStorage.setItem('kospi10000.us.top100.favorites.v1', " + json.dumps(storage) + ");")
        if blocked_storage:
            context.add_init_script("Object.defineProperty(window, 'localStorage', {get() {throw new Error('blocked');}});")
        html = renderer().render(data)
        assets = {"index.html": (html, "text/html"),
                  "top100.css": ((ROOT / "us" / "top100.css").read_text(encoding="utf-8"), "text/css")}
        js_path = ROOT / "us" / "top100-ui.js"
        assets["top100-ui.js"] = (js_path.read_text(encoding="utf-8") if js_path.exists() else "", "text/javascript")
        requests = []

        def route_request(route):
            requests.append(route.request.url)
            name = route.request.url.rsplit("/", 1)[-1]
            if name in assets:
                body, content_type = assets[name]
                route.fulfill(body=body, content_type=content_type)
            else:
                route.abort()
        context.route("**/*", route_request)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto("http://top100.test/us/index.html")
        page.requests_seen = requests
        page.errors_seen = errors
        return page

    yield open_page
    for context in contexts:
        context.close()


def full_payload():
    data = payload()
    data["stocks"] = [
        {"rank": i, "ticker": f"TEST{i:03}", "name": f"테스트 기업 {i}",
         "name_en": f"Fixture Company {i}", "sector": "Technology" if i % 2 else "Finance",
         "market_cap_usd": (101 - i) * 1_000_000_000, "price_usd": 10.5 if i != 1 else None,
         "change_pct": [1.25, -2.5, 0, None][(i - 1) % 4],
         "quote_date": "2026-01-02" if i != 1 else None, "detail_page": None,
         "aliases": [f"ALIAS{i:03}"], "country": "Test country"}
        for i in range(1, 101)
    ]
    return data

ROOT = Path(__file__).resolve().parents[2]


def renderer():
    path = ROOT / "us" / "render_top100.py"
    assert path.exists(), "US Top100 renderer must exist"
    spec = importlib.util.spec_from_file_location("render_top100", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload():
    return {"schema_version": 1, "generated_at": "2026-01-02T21:00:00Z",
            "as_of_date": None, "source": {"name": "Test source", "url": "https://example.test"},
            "selection": {"description": "Test fixture only"}, "stocks": [], "extras": []}


def test_render_embeds_roundtrippable_json_without_script_breakout():
    data = payload()
    data["selection"]["description"] = '</script><img src=x onerror=alert(1)> & \u2028'
    html = renderer().render(data, root=ROOT / "us")
    embedded = re.search(r'<script id="top100-data" type="application/json">(.*?)</script>', html, re.S)
    assert embedded
    assert json.loads(embedded.group(1)) == data
    assert "<img src=x" not in html
    assert "\\u003c/script" in html
    assert '<html lang="ko">' in html


def test_shell_has_accessible_listing_controls_and_local_assets():
    html = renderer().render(payload())
    for fragment in ('class="mast"', 'class="cov-layout"', 'class="side-cards"',
                     'id="stockSearchInput"', 'id="sectorFilter"', 'id="changeOrder"',
                     'id="favOnlyCheckbox"', 'id="pagination"', 'id="statGrid"',
                     'aria-live="polite"', 'top100.css', 'top100-ui.js', '<noscript>'):
        assert fragment in html
    assert "해외 기업·ADR 포함" in html
    assert "USD" in html
    assert "평가 보류" in html
    assert "fetch(" not in html
    css = (ROOT / "us" / "top100.css").read_text(encoding="utf-8")
    assert "@media" in css and "minmax(0, 1fr)" in css


def test_browser_rank_pagination_and_whole_universe_statistics(open_listing):
    page = open_listing(full_payload())
    assert page.locator('.rank-row').count() == 10
    assert page.locator('.rr-rank').first.inner_text() == "1"
    assert page.locator('#statGrid .stat-value').all_inner_texts() == ["100", "25", "25", "25"]
    assert "보합 25" in page.locator('#resultCount').inner_text()
    assert "기준일 미확인" in page.locator('#snapshotInfo').inner_text()
    assert "Test source" in page.locator('#snapshotInfo').inner_text()
    assert "—" in page.locator('.rr-price').first.inner_text()
    assert "기준일 미확인" in page.locator('.rr-date').first.inner_text()
    page.get_by_role('button', name='10 페이지', exact=True).click()
    assert page.locator('.rr-rank').first.inner_text() == "91"
    assert page.locator('.rank-row').count() == 10
    assert page.locator('#statGrid .stat-value').all_inner_texts() == ["100", "25", "25", "25"]
    assert not page.errors_seen
    assert len([u for u in page.requests_seen if u.startswith("http://top100.test/")]) == 3


def test_render_keeps_site_adsense_script_from_previous_us_page():
    html = renderer().render(payload())
    assert ('<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
            '?client=ca-pub-4973537494905596"') in html


def test_browser_search_matches_korean_english_ticker_and_aliases(open_listing):
    page = open_listing(full_payload())
    search = page.locator('#stockSearchInput')
    for query in ("테스트 기업 42", "fixture company 42", "test042", "alias042"):
        search.fill(query)
        assert page.locator('.rank-row').count() == 1
        assert page.locator('.rank-row').get_attribute('data-ticker') == "TEST042"
    assert page.get_by_role('button', name='2 페이지', exact=True).count() == 0
    search.fill("no-such-company")
    assert "검색 결과가 없습니다" in page.locator('#stockArea').inner_text()
    assert page.locator('#statGrid .stat-value').first.inner_text() == "100"


def test_browser_sector_and_change_views_sort_and_filter(open_listing):
    page = open_listing(full_payload())
    page.get_by_role('button', name='업종별 보기').click()
    assert page.get_by_role('button', name='업종별 보기').get_attribute('aria-pressed') == "true"
    assert page.locator('#sectorControl').is_visible()
    assert page.locator('.sector-heading').first.inner_text().startswith("Finance")
    page.locator('#sectorFilter').select_option("Technology")
    assert set(page.locator('.rr-meta').all_inner_texts()) == {f"TEST{i:03} · Technology · Test country" for i in range(1, 20, 2)}
    assert "50개 기업" in page.locator('#resultCount').inner_text()
    page.get_by_role('button', name='등락률별 보기').click()
    assert page.locator('#changeControl').is_visible()
    assert not page.locator('#sectorControl').is_visible()
    assert page.locator('.rr-change').first.inner_text() == "+1.25%"
    page.locator('#changeOrder').select_option("asc")
    assert page.locator('.rr-change').first.inner_text() == "-2.50%"
    page.get_by_role('button', name='10 페이지', exact=True).click()
    assert page.locator('.rr-change').all_inner_texts() == ["—"] * 10


def test_browser_favorites_are_keyboard_accessible_and_us_only(open_listing):
    page = open_listing(full_payload(), storage='["TEST002", 7, "UNKNOWN", "TEST002"]')
    assert page.locator('#favCount').inner_text() == "1"
    page.locator('#favOnlyCheckbox').check()
    assert page.locator('.rank-row').get_attribute('data-ticker') == "TEST002"
    page.locator('#favOnlyCheckbox').uncheck()
    star = page.get_by_role('button', name='TEST003 즐겨찾기 추가')
    star.focus()
    page.keyboard.press('Enter')
    assert page.get_by_role('button', name='TEST003 즐겨찾기 해제').get_attribute('aria-pressed') == "true"
    assert page.evaluate("JSON.parse(localStorage.getItem('kospi10000.us.top100.favorites.v1'))") == ["TEST002", "TEST003"]
    assert page.evaluate("localStorage.getItem('favorites')") is None
    page.locator('#favOnlyCheckbox').check()
    assert page.locator('.rank-row').count() == 2
    assert page.locator('#statGrid .stat-value').first.inner_text() == "100"


def test_browser_bad_or_blocked_favorite_storage_does_not_break_listing(open_listing):
    malformed = open_listing(full_payload(), storage='{bad json')
    assert malformed.locator('.rank-row').count() == 10
    assert malformed.locator('#favCount').inner_text() == "0"
    blocked = open_listing(full_payload(), blocked_storage=True)
    assert blocked.locator('.rank-row').count() == 10
    blocked.get_by_role('button', name='TEST001 즐겨찾기 추가').click()
    assert blocked.locator('#favCount').inner_text() == "1"
    assert "저장할 수 없습니다" in blocked.locator('#storageStatus').inner_text()
    assert not blocked.errors_seen


def test_browser_preserves_safe_detail_links_and_optional_extras(open_listing):
    data = full_payload()
    data["stocks"][0].update(detail_page="NVDA.html", name='<img src=x onerror="window.pwned=1">')
    data["stocks"][1]["detail_page"] = "javascript:alert(1)"
    data["extras"] = [{**data["stocks"][2], "rank": None, "ticker": "EXTRA1", "name": "기존 테마 종목",
                       "detail_page": "EXTRA1.html", "aliases": ["THEME1"]}]
    page = open_listing(data)
    assert page.get_by_role('link', name=data["stocks"][0]["name"]).get_attribute('href') == "NVDA.html"
    assert page.evaluate("window.pwned") is None
    assert page.locator('.rank-row').nth(1).locator('a').count() == 0
    assert "상세 준비 중" in page.locator('.rank-row').nth(1).inner_text()
    assert page.locator('#universeControl').is_visible()
    page.locator('#universeFilter').select_option("extras")
    assert page.locator('.rank-row').count() == 1
    assert page.get_by_role('link', name='기존 테마 종목').get_attribute('href') == "EXTRA1.html"
    assert page.locator('.rr-rank').inner_text() == "—"
    assert page.locator('#statGrid .stat-value').first.inner_text() == "100"
    assert "TEST001" in page.locator('#marketMovers').inner_text() or "TEST005" in page.locator('#marketMovers').inner_text()
    assert "Technology" in page.locator('#sectorSummary').inner_text()


def test_browser_malformed_payload_shows_error_without_script_error(open_listing):
    page = open_listing({"schema_version": 99, "stocks": "not-a-list"})
    assert "데이터를 읽을 수 없습니다" in page.locator('#stockArea').inner_text()
    assert not page.errors_seen


def test_browser_mobile_has_no_horizontal_overflow_with_long_text(open_listing):
    data = full_payload()
    data["stocks"][0].update(name="매우긴회사이름" * 12, name_en="VeryLongInternationalCompanyName" * 4,
                             sector="Communication Services and Interactive Media" * 2, country="Republic of Test")
    data["extras"] = [{**data["stocks"][1], "ticker": "EXTRA1"}]
    page = open_listing(data, viewport={"width": 320, "height": 760})
    for view in ("순위별 보기", "업종별 보기", "등락률별 보기"):
        page.get_by_role('button', name=view).click()
        assert page.evaluate("document.documentElement.scrollWidth") <= 320
    assert page.locator('.rank-row').first.bounding_box()["width"] <= 320


def test_browser_favorites_empty_state_is_specific(open_listing):
    page = open_listing(full_payload())
    page.locator('#favOnlyCheckbox').check()
    assert "즐겨찾기한 종목이 없습니다" in page.locator('#stockArea').inner_text()


def test_browser_extras_sector_headings_count_extras_only(open_listing):
    data = full_payload()
    data["extras"] = [{**data["stocks"][0], "ticker": "EXTRA1", "sector": "AI Infrastructure"}]
    page = open_listing(data)
    page.locator('#universeFilter').select_option("extras")
    page.get_by_role('button', name='업종별 보기').click()
    assert page.locator('.sector-heading').all_inner_texts() == ["AI Infrastructure · 1개"]
