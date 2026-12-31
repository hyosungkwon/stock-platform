export const FAV_KEY = "stock_platform_favorites_v1";

export const SIM_SETTINGS_KEY = "stock_platform_sim_settings_v1";

export const GH_PAT_KEY = "stock_platform_gh_pat_v1";

export const GEMINI_KEY_STORAGE = "stock_platform_gemini_key_v1";

// ── Phase 11: 방문자 개인화 (모두 이 브라우저 localStorage 에만 저장) ──
export const PERSONAL_WL_KEY = "stock_platform_my_watchlist_v1";

export const MY_SIM_KEY = "stock_platform_my_sim_v1";

export const MY_BOT_KEY = "stock_platform_my_bot_v1";

export const SIM_MODE_KEY = "stock_platform_sim_mode_v1";

export const GEMINI_LIVE_MODEL = "gemini-3.6-flash";

export const GH_REPO = "hyosungkwon/stock-platform";

export const GH_WL_PATH = "watchlist.json";

export const GH_WL_API = `https://api.github.com/repos/${GH_REPO}/contents/${GH_WL_PATH}`;

export const GH_SIM_CFG_PATH = "sim_config.json";

export const GH_SIM_CFG_API = `https://api.github.com/repos/${GH_REPO}/contents/${GH_SIM_CFG_PATH}`;

export const GH_ORDERS_PATH = "sim_orders.json";

export const GH_ORDERS_API = `https://api.github.com/repos/${GH_REPO}/contents/${GH_ORDERS_PATH}`;

export const GH_ORDERS_LOG = "data/sim_orders_log.json";

export const GH_DISPATCH_API = `https://api.github.com/repos/${GH_REPO}/actions/workflows/snapshot.yml/dispatches`;

export const WL_DEFAULT_LIMIT = 6; // P1: 기본 6장 표시(나머지는 펼치기)

export const WL_MAX_CAP = 35;

export const WL_WARN_CAP = 30;

export const DEFAULT_SIM_SETTINGS = {
  initial_capital_krw: 10000000,
  position_weight_pct: 18,
  max_positions: 5,
  max_order_krw: 3000000,
  buy_score: 5,
  take_profit_pct: 15,
  stop_loss_pct: -7,
  trailing_stop_pct: 6,
  min_rr: 1.0,
  max_rsi: 70,
  max_gap_open_pct: 2.0,
  fee_enabled: true,
  universe: "all",
};

export const EXTRA_FILTER_LABELS = {
  KR: "🇰🇷 국내",
  US: "🇺🇸 미국",
  aligned: "🧭 정배열",
  oversold: "💧 과매도",
  breakout: "🚀 신고가",
  vol_surge: "⚡ 거래량급등",
  overbought: "🔥 과매수",
};

// ── 「미래 산업 2035」 테마 필터 (docs/data/future_2035.json · 없으면 칩 숨김) ──
export const FUTURE_2035_FILTER = "future2035";

export const FUTURE_2035_CHIP_LABEL = "🚀 미래 산업 2035";

export const FUTURE_2035_DATA_URL = "data/future_2035.json";

export const REASON_META = {
  ENTRY_SCORE: { label: "종합 점수 편입", cls: "badge-reason-buy" },
  ENTRY_RR: { label: "손익비 통과 편입", cls: "badge-reason-buy" },
  ENTRY_COLDSTART: { label: "최초 시드 편입", cls: "badge-reason-cold" },
  MANUAL_BUY: { label: "수동 매수", cls: "badge-reason-buy" },
  MANUAL_SELL: { label: "수동 매도", cls: "badge-reason-trailing" },
  EXIT_SCORE: { label: "점수 이탈", cls: "badge-reason-score" },
  EXIT_STOP: { label: "손절", cls: "badge-reason-stop" },
  EXIT_TAKE: { label: "익절", cls: "badge-reason-take" },
  EXIT_TRAILING: { label: "트레일링 스톱", cls: "badge-reason-trailing" },
};
