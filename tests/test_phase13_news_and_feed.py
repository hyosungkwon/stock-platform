"""tests/test_phase13_news_and_feed.py — Phase 13-4 종목별 뉴스 RSS 파싱·캐시 폴백 테스트."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.news import enrich_details_with_news, parse_rss_items

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>삼성전자 HBM4 양산 본격화 - 한국경제</title>
    <link>https://news.example.com/1</link>
    <pubDate>Tue, 08 Dec 2026 02:30:00 GMT</pubDate>
    <source>한국경제</source>
  </item>
  <item>
    <title>삼성전자 HBM4 양산 본격화 - 한국경제</title>
    <link>https://news.example.com/dup</link>
    <pubDate>Tue, 08 Dec 2026 02:30:00 GMT</pubDate>
    <source>한국경제</source>
  </item>
  <item>
    <title>반도체 업황 반등 기대감 - 매일경제</title>
    <link>https://news.example.com/2</link>
    <pubDate>Mon, 07 Dec 2026 23:00:00 GMT</pubDate>
    <source>매일경제</source>
  </item>
  <item>
    <title>외국인 수급 순매수 전환</title>
    <link>https://news.example.com/3</link>
    <pubDate>Sun, 06 Dec 2026 05:00:00 GMT</pubDate>
    <source>연합뉴스</source>
  </item>
  <item>
    <title>4번째 기사는 잘려야 함</title>
    <link>https://news.example.com/4</link>
    <pubDate>Sat, 05 Dec 2026 05:00:00 GMT</pubDate>
  </item>
</channel></rss>
"""


def test_parse_rss_items_dedups_strips_source_and_limits_to_3():
    items = parse_rss_items(SAMPLE_RSS, limit=3)
    assert len(items) == 3
    assert items[0]["title"] == "삼성전자 HBM4 양산 본격화"
    assert items[0]["source"] == "한국경제"
    assert items[0]["published"] == "2026-12-08"
    assert items[1]["title"] == "반도체 업황 반등 기대감"
    assert items[2]["source"] == "연합뉴스"


def test_parse_rss_items_handles_malformed_xml():
    assert parse_rss_items("<not-valid-xml") == []
    assert parse_rss_items("") == []


def test_enrich_details_reuses_fresh_cache_without_network(tmp_path: Path, monkeypatch):
    kst = timezone(timedelta(hours=9))
    fresh_ts = datetime.now(kst).isoformat(timespec="seconds")
    prev_dir = tmp_path / "detail"
    prev_dir.mkdir()
    (prev_dir / "005930.json").write_text(
        json.dumps({
            "news": [{"title": "캐시 기사", "url": "https://example.com", "source": "테스트", "published": "2026-12-08"}],
            "news_updated_at": fresh_ts,
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    called = []
    monkeypatch.setattr("core.news.fetch_stock_news", lambda *a, **kw: called.append(a) or [])
    detail_files = {"detail/005930.json": {"ticker": "005930.KS"}}
    sig_by_code = {"005930": {"code": "005930", "name": "삼성전자", "market": "KR"}}

    fetched = enrich_details_with_news(
        detail_files=detail_files,
        priority_codes=["005930"],
        sig_by_code=sig_by_code,
        prev_details_dir=prev_dir,
        generated_at=fresh_ts,
    )
    assert fetched == 0
    assert called == []
    assert detail_files["detail/005930.json"]["news"][0]["title"] == "캐시 기사"
