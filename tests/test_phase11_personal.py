"""Phase 11 단위 테스트 — 다중 사용자 개인화(내 관심종목 · 내 모의투자 · 봇 · n8n JSON · 백업).

`docs/js/personal_core.js` 는 DOM 이 없는 순수 로직 모듈이라 node 로 그대로 실행해 검증한다.
(브라우저 번들러가 없는 저장소라 ES 모듈은 `.mjs` 로 복사해야 node 가 import 할 수 있다.)
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "docs" / "js" / "personal_core.js"
INDEX = ROOT / "docs" / "index.html"
SAMPLE_WF = ROOT / "docs" / "n8n" / "n8n-personal-buyline-sample.json"


def node_bin() -> str | None:
    found = shutil.which("node")
    if found:
        return found
    for cand in (Path("/usr/local/bin/node"), Path("/usr/bin/node")):
        if cand.exists():
            return str(cand)
    for cand in sorted(Path.home().glob(".nodeenv/src/node-*/bin/node")):
        if cand.exists():
            return str(cand)
    return None


HARNESS = r"""
import * as core from './personal_core.mjs';

const results = {};
const check = (name, cond) => { results[name] = !!cond; };
const sig = (code, name, price, currency = 'KRW', market = 'KR', ticker = `${code}.KS`) => ({
  code, name, price, currency, market, ticker, final_score: 1, rsi: 50,
  daily: { snapshot: { bb_lower: price * 0.9 } },
});

// ① 관심종목 정규화
const items = core.normalizePersonalItems([
  { code: '005930', name: '삼성전자', buy1: 180000, buy2: 175000 },
  { code: '005930', name: '삼성전자 중복', buy1: 1000 },
  { code: 'bad code!', name: 'x', buy1: 10 },
  { code: 'NVDA', name: 'NVIDIA', buy1: 130, buy2: 140 },
  { code: '000660', name: 'SK하이닉스', buy1: 100000 },
]);
check('dedupe_and_drop', items.length === 3);
check('buy2_clamped_below_buy1', items.find((i) => i.code === 'NVDA').buy2 === 130);
check('buy2_auto_filled', items.find((i) => i.code === '000660').buy2 < 100000);
check('defaults_tp_sl', items[0].tp_pct === 2.5 && items[0].sl_pct === -2);

// ② watchlist 보강(현재가·점수·통화)
const enriched = core.enrichWatchlist(items, [
  sig('005930', '삼성전자', 185500),
  sig('NVDA', 'NVIDIA', 138.81, 'USD', 'US', 'NVDA'),
]);
check('enrich_price', enriched[0].price === 185500);
check('enrich_currency', enriched[1].currency === 'USD');
check('enrich_bb', Math.abs(enriched[0].bb_lower - 185500 * 0.9) < 1e-6);
check('enrich_unknown_keeps_item', core.enrichWatchlist([{ code: '999999', name: '미상', buy1: 1 }], []).length === 1);

// ③ 상한 50
const many = Array.from({ length: 80 }, (_, i) => ({ code: String(100000 + i), name: 'T' + i, buy1: 1000 }));
check('cap_50', core.normalizePersonalItems(many).length === core.PERSONAL_WATCH_CAP);

// ④ 검색·해석(200종목)
const sigs = [
  sig('005930', '삼성전자', 185500),
  sig('000660', 'SK하이닉스', 1234000),
  { code: 'NVDA', name: 'NVIDIA', ticker: 'NVDA', price: 138.81, currency: 'USD', market: 'US' },
];
check('search_name', core.searchSignals(sigs, '삼성').length === 1);
check('search_code', core.searchSignals(sigs, '005930')[0].code === '005930');
check('resolve_exact', core.resolveSignal(sigs, 'NVDA').code === 'NVDA');
check('resolve_partial', core.resolveSignal(sigs, '하이닉스').code === '000660');
check('resolve_none', core.resolveSignal(sigs, '없는종목') === null);

// ⑤ 내 모의투자 — 매수·평단·평가·매도·비용
let acc = core.createMySim(10000000);
const buy = core.executeMyTrade(acc, { action: 'BUY', code: '005930', name: '삼성전자', price: 180000, shares: 10 }, '2026-12-08T09:00:00+09:00');
check('buy_ok', buy.ok && buy.account.positions.length === 1);
check('buy_fee_1_5bp', buy.trade.fee_krw === 270);
check('buy_cash', buy.account.cash_krw === 10000000 - 1800000 - 270);
const buy2 = core.executeMyTrade(buy.account, { action: 'BUY', code: '005930', name: '삼성전자', price: 175000, shares: 10 }, '2026-12-08T09:10:00+09:00');
check('avg_price_weighted', Math.abs(buy2.account.positions[0].avg_price - 177500) < 0.01);
const val = core.valueMySim(buy2.account, { '005930.KS': 190000 }, 1300);
check('valuation_stock', val.stock_krw === 3800000);
check('valuation_total', val.total_krw === buy2.account.cash_krw + 3800000);
check('valuation_pnl', val.pnl_krw === val.total_krw - 10000000);
check('valuation_return_pct', Math.abs(val.return_pct - (val.pnl_krw / 10000000) * 100) < 1e-9);
const sell = core.executeMyTrade(buy2.account, { action: 'SELL', code: '005930', price: 190000, shares: 20 }, '2026-12-08T10:00:00+09:00');
check('sell_ok', sell.ok && sell.account.positions.length === 0);
check('sell_fee', sell.trade.fee_krw === 570);
check('sell_tax_kr_20bp', sell.trade.tax_krw === 7600);
check('sell_realized', sell.trade.realized_krw === (3800000 - 570 - 7600) - 3550000);
check('sell_cash', sell.account.cash_krw === buy2.account.cash_krw + 3800000 - 570 - 7600);

// ⑥ 거절 사유
check('reject_insufficient_cash', !core.executeMyTrade(acc, { action: 'BUY', code: '005930', price: 180000, shares: 100 }).ok);
check('reject_no_position', !core.executeMyTrade(acc, { action: 'SELL', code: '005930', price: 180000, shares: 1 }).ok);
check('reject_bad_qty', !core.executeMyTrade(acc, { action: 'BUY', code: '005930', price: 180000, shares: 0.5 }).ok);
check('reject_bad_price', !core.executeMyTrade(acc, { action: 'BUY', code: '005930', price: 0, shares: 1 }).ok);
const overSell = core.executeMyTrade(buy2.account, { action: 'SELL', code: '005930', price: 180000, shares: 30 });
check('reject_over_position', !overSell.ok);

// ⑦ 미국 주식 환율 반영
const usBuy = core.executeMyTrade(acc, { action: 'BUY', code: 'NVDA', name: 'NVIDIA', currency: 'USD', market: 'US', price: 100, shares: 10, usdkrw: 1300 });
check('usd_buy_cash', usBuy.account.cash_krw === 10000000 - 1300000 - 195);
check('usd_eval', core.valueMySim(usBuy.account, { NVDA: 110 }, 1300).stock_krw === 1430000);
check('seed_reset', core.createMySim(5).initial_capital_krw === core.MY_SIM_DEFAULT_SEED);
check('normalize_broken_account', core.normalizeMySim({ cash_krw: 'x', positions: [{ share: 1 }] }).cash_krw === core.MY_SIM_DEFAULT_SEED);

// ⑧ 기본 시드(watchlist.json 16종목) → 개인 목록
const seed = core.seedPersonalItems([{ code: '005930', name: '삼성전자', buy1: 180000, buy2: 175000, tp_pct: 2.5, sl_pct: -2, holding: true }]);
check('seed_from_watchlist', seed.length === 1 && seed[0].holding === true);
check('seed_keeps_levels', seed[0].buy1 === 180000 && seed[0].buy2 === 175000);

// ⑨ 텔레그램 설정 검증
const goodToken = '123456789:AAHabcdefghijklmnopqrstuvwxyz012345';
check('bot_ok', core.validateBotConfig(goodToken, '123456789').ok === true);
check('bot_bad_token', core.validateBotConfig('abc', '123').ok === false);
check('bot_bad_chat', core.validateBotConfig(goodToken, 'abc').ok === false);
check('bot_empty_ok', core.validateBotConfig('', '').ok === true);
check('bot_mask', core.maskBotToken(goodToken).includes('••••'));
check('bot_url', core.telegramSendUrl(goodToken) === `https://api.telegram.org/bot${goodToken}/sendMessage`);
check('bot_error_401', core.explainTelegramError(401, 'Unauthorized').includes('토큰'));
check('bot_error_chat', core.explainTelegramError(400, 'Bad Request: chat not found').includes('Chat ID'));

// ⑩ n8n 워크플로 JSON
const wf = core.buildPersonalN8nWorkflow({ items, token: goodToken, chatId: '987654321', generatedAt: '2026-12-08T01:00:00+09:00' });
const tg = wf.nodes.find((n) => n.id === 'node-telegram-send');
check('wf_node_count', wf.nodes.length === 8);
check('wf_connections', Object.keys(wf.connections).length === 7);
check('wf_token_injected', tg.parameters.url.includes(`/bot${goodToken}/sendMessage`));
check('wf_chat_injected', tg.parameters.jsonBody.includes('987654321'));
check('wf_items_embedded', wf.nodes.find((n) => n.id === 'node-personal-watchlist').parameters.jsCode.includes('005930'));
check('wf_naver_url', wf.nodes.find((n) => n.id === 'node-naver-realtime').parameters.url.includes('polling.finance.naver.com'));
check('wf_kr_us_split', wf.meta.krCount === 2 && wf.meta.usCount === 1);
check('wf_active_false', wf.active === false && wf.settings.executionOrder === 'v1');
const wfNoToken = core.buildPersonalN8nWorkflow({ items });
check('wf_placeholder_token', wfNoToken.nodes.find((n) => n.id === 'node-telegram-send').parameters.url.includes('YOUR_TELEGRAM_BOT_TOKEN'));
check('wf_placeholder_chat', wfNoToken.nodes.find((n) => n.id === 'node-telegram-send').parameters.jsonBody.includes('YOUR_CHAT_ID'));
check('wf_json_serializable', JSON.stringify(wf).length > 2000);

// ⑪ 백업/복원
const bk = core.buildPersonalBackup({ watchItems: items, mySim: sell.account, bot: { token: goodToken, chatId: '987654321' }, exportedAt: '2026-12-08T01:00:00+09:00' });
const parsed = core.parsePersonalBackup(JSON.stringify(bk));
check('backup_roundtrip', parsed.ok && parsed.data.watchlist.length === 3);
check('backup_bot', parsed.data.bot && parsed.data.bot.chatId === '987654321');
check('backup_sim', parsed.data.my_sim && parsed.data.my_sim.initial_capital_krw === 10000000);
check('backup_reject_foreign', !core.parsePersonalBackup('{"app":"x"}').ok);
check('backup_reject_text', !core.parsePersonalBackup('not json').ok);
check('backup_no_bot_without_token', core.buildPersonalBackup({ watchItems: items }).bot === null);

console.log(JSON.stringify({ results, failures: Object.keys(results).filter((k) => !results[k]) }));
"""


@pytest.fixture(scope="module")
def core_results(tmp_path_factory) -> dict:
    node = node_bin()
    if not node:
        pytest.skip("node 바이너리가 없어 personal_core 실행 검증을 건너뜁니다.")
    tmp = tmp_path_factory.mktemp("phase11")
    shutil.copyfile(CORE, tmp / "personal_core.mjs")
    (tmp / "harness.mjs").write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run(
        [node, str(tmp / "harness.mjs")],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(tmp),
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    line = [ln for ln in (proc.stdout or "").splitlines() if ln.startswith("{")]
    assert line, proc.stdout
    return json.loads(line[-1])


def test_personal_core_all_checks_pass(core_results: dict):
    failures = core_results["failures"]
    assert not failures, f"실패한 검사: {failures}"
    assert len(core_results["results"]) >= 45


def test_personal_core_is_pure_logic_module():
    """순수 로직 계층이 DOM·스토리지에 의존하지 않아야 node 테스트가 성립한다."""
    src = CORE.read_text(encoding="utf-8")
    for token in ("document.", "localStorage.", "window.", "fetch("):
        assert token not in src, f"personal_core.js 에 브라우저 의존({token})이 있습니다"
    assert "export function" in src


def test_index_html_has_phase11_hooks():
    html = INDEX.read_text(encoding="utf-8")
    for elem_id in (
        "my-settings-btn",
        "my-watch-btn",
        "my-watch-modal",
        "my-watch-search",
        "my-watch-items",
        "my-settings-modal",
        "my-bot-token",
        "my-bot-chat",
        "my-bot-test",
        "my-n8n-download",
        "my-n8n-copy",
        "my-backup-export",
        "my-backup-import-btn",
        "my-backup-reset",
        "sim-mode-switch",
        "sim-official-wrap",
        "sim-mine-wrap",
        "my-sim-kpis",
        "my-sim-stock-input",
        "my-sim-buy-btn",
        "my-sim-sell-btn",
        "my-sim-positions",
        "my-sim-trades",
        "wl-personal-badge",
        "wl-personal-reset",
    ):
        assert f'id="{elem_id}"' in html, f"index.html 에 #{elem_id} 가 없습니다"


def test_all_static_element_ids_exist():
    """app.js·personal.js 가 getElementById/byId 로 찾는 정적 id 가 index.html 에 실제로 있어야 한다."""
    html = INDEX.read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', html))
    src = (ROOT / "docs" / "app.js").read_text(encoding="utf-8") + (ROOT / "docs" / "js" / "personal.js").read_text(
        encoding="utf-8"
    )
    refs = set(re.findall(r'(?:getElementById|byId)\("([^"]+)"\)', src))
    missing = sorted(r for r in refs if r not in ids)
    assert not missing, f"index.html 에 없는 id 참조: {missing}"


def test_personal_module_wired_in_app():
    app = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
    assert "applyPersonalWatchlist" in app
    assert "renderMySimTab" in app
    assert "openMySettingsModal" in app
    assert "bindMyWatchModalEvents" in app


def test_sample_n8n_workflow_committed_is_importable():
    doc = json.loads(SAMPLE_WF.read_text(encoding="utf-8"))
    assert doc["active"] is False
    names = [n["name"] for n in doc["nodes"]]
    assert "Code: 내 관심종목" in names
    assert "HTTP: 텔레그램 전송" in names
    for node in doc["nodes"]:
        assert {"id", "name", "type", "typeVersion", "position"} <= set(node.keys())
        assert node["type"].startswith("n8n-nodes-base.")
    for src, conn in doc["connections"].items():
        assert src in names, f"연결 시작 노드 {src} 가 nodes 에 없습니다"
        for branch in conn["main"]:
            for link in branch:
                assert link["node"] in names, f"연결 대상 {link['node']} 가 nodes 에 없습니다"


def test_watchlist_source_untouched_by_personalization():
    """개인화는 클라이언트 localStorage 만 쓴다 — 저장소 watchlist.json 은 그대로."""
    wl = json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))
    assert isinstance(wl.get("watchlist"), list)
    assert len(wl["watchlist"]) >= 10
