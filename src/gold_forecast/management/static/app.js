// Goldbot management dashboard (vanilla JS). Every value is rendered with textContent:
// no HTML is ever built from API data. Mutations send X-Goldbot-Request + expected_revision.
"use strict";

const state = {
  revision: null, timer: null, refreshMs: 5000, editing: null, busy: false,
  send: {}, logOpen: {}, registered: new Set(), catalog: null,
};

const $ = (id) => document.getElementById(id);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key === "dataLabel") node.dataset.label = value;
    else if (key === "onclick") node.addEventListener("click", value);
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function toast(message, isError = false) {
  const box = $("toast");
  box.textContent = message;
  box.className = isError ? "toast err" : "toast";
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => box.classList.add("hidden"), isError ? 9000 : 4000);
}

async function api(method, path, body) {
  const options = { method, headers: { Accept: "application/json" } };
  if (method !== "GET") {
    options.headers["X-Goldbot-Request"] = "1";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body || {});
  }
  const response = await fetch(path, options);
  let data = {};
  try { data = await response.json(); } catch (_) { data = { error: "invalid server answer" }; }
  if (!response.ok) {
    const error = new Error(data.error || `HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return data;
}

// -- formatting -------------------------------------------------------------------------------

function age(iso) {
  if (!iso) return null;
  const seconds = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000));
  if (seconds < 90) return `${seconds} giây trước`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} phút trước`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} giờ trước`;
  return `${Math.round(seconds / 86400)} ngày trước`;
}

function duration(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d ? `${d}n ${h}g ${m}p` : h ? `${h}g ${m}p` : `${m}p ${seconds % 60}s`;
}

// Display only: every time is shown in Vietnam time (Asia/Ho_Chi_Minh). The API, logs, files
// and anchors stay in UTC.
const VN_TIME = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Ho_Chi_Minh", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
});

function vnTime(value) {
  if (!value) return "–";
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : VN_TIME.format(date);
}

// Leading UTC timestamp of a log line ("2026-12-05T08:30:20Z | ...") shown in Vietnam time.
function vnLogLine(line) {
  return line.replace(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ/, (ts) => vnTime(ts));
}

function when(iso) {
  return iso ? `${vnTime(iso)} (${age(iso)})` : "–";
}

const BADGE = {
  RUNNING: "ok", STOPPED: "", ERROR: "err", PAUSED: "warn", NEEDS_PROVISIONING: "warn",
  PENDING: "warn", NOT_LOADED: "", STARTING: "warn", OK: "ok", DATA_UNAVAILABLE: "warn",
  STORE_ERROR: "err", ANALYSIS_BLOCKED: "warn", STALE: "warn",
};

function badge(text, extra = "") {
  return el("span", { class: `badge ${BADGE[text] ?? ""} ${extra}`.trim() }, text);
}

// -- rendering --------------------------------------------------------------------------------

const STATE_LABEL = { RUNNING: "Đang chạy", STOPPED: "Đã dừng", ERROR: "Lỗi" };
const BOT_DESC = {
  SWEEP_V1: "Sweep_Liquidity_v1: H4 · Quét thanh khoản 60 nến · Cluster 3 nến · SELL < EMA200 · TP cố định 4.0R (DEC-STRAT-009)",
  H1: "Khung H1, lọc xu hướng H4",
  M15: "Khung M15 độc lập (DEC-M15-001)",
  M30: "Trendline V1: M30, lọc Dow H1 (DEC-STRAT-008)",
};

function stat(label, value) {
  return el("div", {}, el("dt", {}, label), el("dd", {}, value ?? "–"));
}

function botCard(bot) {
  const name = bot.bot;
  const isSweep = name === "SWEEP_V1";
  const displayName = bot.display_name || `Bot ${name}`;
  const ctl = bot.control || {};
  const rt = Object.values(bot.symbols || {})[0] || {};
  const alive = bot.process_alive;
  const stopping = Boolean(ctl.stop_requested_at) && alive;
  let label = STATE_LABEL[bot.state] || bot.state;
  if (stopping) label = "Đang dừng…";
  if (bot.heartbeat_elsewhere) label = "Chạy ở nơi khác";
  const symEntries = Object.entries(bot.symbols || {});
  const activeSymEntries = symEntries.filter(([, info]) => (info.status || "OK") !== "PAUSED");
  const wsMarket = (bot.ws_stats && bot.ws_stats.market) || null;
  const feedLabel = bot.feed_mode === "websocket"
    ? (wsMarket && wsMarket.live
      ? `WebSocket kline_4h (Live · ${wsMarket.streams} stream)`
      : `WebSocket kline_4h (${wsMarket ? `đang kết nối · ${wsMarket.streams} stream` : "khởi động"})`)
    : "REST polling";
  const head = el("div", { class: "card-head" },
    el("div", { class: "bot-title" }, el("h3", {}, displayName),
      bot.version ? el("span", { class: "badge ver-badge" }, bot.version) : null,
      el("span", { class: `badge big ${stopping ? "warn" : BADGE[bot.state] ?? ""}` }, label)),
    el("span", { class: "muted" }, isSweep
      ? `${bot.timeframe || "H4"} · ${activeSymEntries.length} mã đang chạy`
      : Object.keys(bot.symbols || {}).join(", ")));
  const telegram = bot.sending_enabled === null || bot.sending_enabled === undefined ? "–"
    : bot.sending_enabled ? "BẬT (gửi tín hiệu)" : "TẮT (chỉ ghi lại)";
  const reasons = (rt.last_cycle_reasons || []).join(", ");
  const stats = isSweep
    ? el("dl", { class: "stats" },
      stat("Phiên bản", bot.version || "Sweep_Liquidity_v1 (SLV1-1.0)"),
      stat("Nguồn dữ liệu", feedLabel),
      stat("Uptime", alive ? duration(bot.uptime_seconds) : "–"),
      stat("Heartbeat gần nhất", when(bot.last_heartbeat)),
      stat("Chu kỳ / Tín hiệu", bot.cycle !== null && bot.cycle !== undefined
        ? `${bot.cycle} / ${bot.active_signals ?? 0} mở · ${bot.decided_signals ?? 0} tổng` : "–"),
      stat("Nến H4 đóng gần nhất", vnTime(bot.last_h4_close)),
      stat("Dữ liệu thị trường OK", when(bot.last_market_data_at)),
      stat("Telegram", telegram),
      stat("PID", bot.pid),
    )
    : el("dl", { class: "stats" },
      stat("Phiên bản", bot.version || name),
      stat("Uptime", alive ? duration(bot.uptime_seconds) : "–"),
      stat("Heartbeat gần nhất", when(bot.last_heartbeat)),
      stat("Chu kỳ gần nhất", rt.last_cycle_status
        ? `${rt.last_cycle_status}${reasons ? ` (${reasons})` : ""}` : "–"),
      stat("Số chu kỳ / tín hiệu mới", rt.cycles !== undefined ? `${rt.cycles} / ${rt.new_decisions ?? 0}` : "–"),
      stat("Nến đóng gần nhất", vnTime(rt.last_h1_close)),
      stat("Dữ liệu thị trường OK", when(bot.last_market_data_at)),
      stat("Telegram", telegram),
      stat("PID", bot.pid),
    );
  const chipLimit = 24;
  const visibleChips = activeSymEntries.slice(0, chipLimit).map(([sym, info]) => {
    const st = info.status || "OK";
    const cls = st === "ERROR" ? "err" : (st === "OK" || st === "SIGNAL_SENT") ? "ok" : "warn";
    return el("span", { class: `badge small ${cls}`, title: info.detail || st }, `${sym}: ${st}`);
  });
  if (activeSymEntries.length > chipLimit) {
    visibleChips.push(el("span", { class: "badge small" }, `+${activeSymEntries.length - chipLimit} mã khác`));
  }
  const chips = isSweep && visibleChips.length
    ? el("div", { class: "sym-chips" }, ...visibleChips)
    : null;
  const messages = el("ul", { class: "messages" }, ...(bot.messages || []).map((m) => el("li", {}, m)));
  if (!alive && bot.stop_reason) messages.prepend(el("li", {}, `Lần chạy trước kết thúc: ${bot.stop_reason}`));

  const controls = el("div", { class: "controls" });
  if (!bot.control) {
    controls.append(el("span", { class: "note" }, "Dashboard này không có quyền bật / tắt bot."));
  } else if (alive || ctl.started_here) {
    controls.append(el("button", {
      class: "btn btn-stop", type: "button", onclick: () => stopBot(name, false),
      ...(ctl.stop_supported && !stopping ? {} : { disabled: "" }),
    }, stopping ? "Đang dừng…" : "Tắt bot"));
    const waited = stopping ? (Date.now() - Date.parse(ctl.stop_requested_at)) / 1000 : 0;
    if (!ctl.stop_supported || waited > (ctl.stop_timeout_seconds || 60)) {
      controls.append(el("button", { class: "btn btn-danger", type: "button", onclick: () => stopBot(name, true) },
        "Buộc dừng"));
    }
    controls.append(el("span", { class: "note" }, ctl.stop_supported
      ? "Tắt: bot chạy xong chu kỳ hiện tại rồi dừng sạch (tối đa vài giây)."
      : "Bot này khởi động bằng phiên bản cũ nên không đọc lệnh tắt mềm: chỉ có thể buộc dừng (dừng ngay tiến trình)."));
  } else {
    const checked = state.send[name] ?? true;
    state.send[name] = checked;
    const box = el("input", { type: "checkbox", id: `send-${name}` });
    box.checked = checked;
    box.addEventListener("change", () => { state.send[name] = box.checked; });
    controls.append(
      el("button", {
        class: "btn btn-start", type: "button", onclick: () => startBot(name),
        ...(ctl.can_start ? {} : { disabled: "" }),
      }, "Bật bot"),
      el("label", { class: "check", for: `send-${name}` }, box, "Gửi tín hiệu Telegram"),
    );
    const notes = [];
    if (ctl.start_blocker) notes.push(`Không bật được: ${ctl.start_blocker}.`);
    if (ctl.telegram_enabled === false) notes.push("telegram.enabled = false trong configs/notify.yaml: muốn gửi Telegram phải bật nó trước.");
    if (notes.length) controls.append(el("span", { class: "note" }, notes.join(" ")));
  }

  const log = el("details", { class: "log" });
  if (state.logOpen[name]) log.open = true;
  log.addEventListener("toggle", () => { state.logOpen[name] = log.open; });
  log.append(el("summary", {}, `Log${ctl.log_file ? ` (${ctl.log_file})` : ""}`),
    el("pre", {}, (ctl.log_tail || []).map(vnLogLine).join("\n") || "Chưa có log."));

  const cls = bot.state === "RUNNING" ? "running" : bot.state === "ERROR" ? "error" : "";
  return el("article", { class: `card bot-card ${cls}` }, head,
    el("p", { class: "bot-sub" }, BOT_DESC[name] || ""), stats, chips, messages, controls,
    bot.control ? log : null);
}

function renderVersionPill(data) {
  const pill = $("running-version");
  if (!pill) return;
  const rv = data.running_version || {};
  const active = rv.active || [];
  if (active.length) {
    pill.textContent = `Phiên bản đang chạy: ${rv.label}`;
    pill.className = "badge version-pill ok";
  } else {
    pill.textContent = "Phiên bản đang chạy: Chưa có bot nào chạy";
    pill.className = "badge version-pill";
  }
}

function renderBots(data) {
  $("bots").replaceChildren(...data.bots.map(botCard));
  const running = data.bots.filter((b) => b.process_alive).map((b) => b.version || b.bot);
  $("bots-info").textContent = `${running.length ? `Đang chạy: ${running.join(" · ")}` : "Không có bot nào chạy"}`
    + ` · tối đa ${data.config.max_running_bots ?? 1} bot cùng lúc (một IP Binance)`;
}

function renderBanner(data) {
  const banner = $("banner");
  const bot = data.bot || {};
  let text = "";
  if (bot.hot_reload_active) {
    if (bot.registry_error) {
      text = `Bot không đọc được danh sách mã: ${bot.registry_error}`;
    }
  } else {
    const unloaded = data.symbols.filter((s) => s.effective_state === "NOT_LOADED").map((s) => s.symbol);
    if (unloaded.length) {
      text = `Bot hiện chỉ phân tích mã đã cấu hình (${data.config.primary_symbol}). Các mã khác (${unloaded.join(", ")}) `
        + "đã được lưu trong danh sách nhưng chưa được nạp vào bot hiện tại.";
    }
  }
  banner.textContent = text;
  banner.classList.toggle("hidden", !text);
}

function manifestCell(manifests) {
  const m = (manifests || {}).M15 || {};
  let text = "chưa có";
  let cls = "warn";
  if (m.exists && m.error) { text = "lỗi"; cls = "err"; }
  else if (m.exists) {
    text = m.live_alerts_allowed ? "ATR đạt" : `ATR ${m.atr_status || "?"}`;
    cls = m.live_alerts_allowed ? "ok" : "warn";
  }
  return badge(text, "small " + cls);
}

function symbolRow(sym, isSweep) {
  const rt = sym.runtime || {};
  const actions = el("div", { class: "actions" },
    el("button", { class: "btn small", type: "button", onclick: () => togglePause(sym) },
      sym.paused ? "Tiếp tục" : "Tạm dừng"),
    el("button", { class: "btn small", type: "button", onclick: () => openEdit(sym) }, "Ghi chú"),
    el("button", { class: "btn small", type: "button", onclick: () => revalidate(sym) }, "Kiểm tra lại"),
    el("button", { class: "btn small btn-danger", type: "button", onclick: () => removeSymbol(sym) }, "Xóa"),
  );
  const v = sym.validation || {};
  const validation = v.error ? `exchangeInfo: ${v.error}`
    : v.tick_size ? `tick ${v.tick_size} · step ${v.step_size} · ${v.contract_type || ""}` : "chưa kiểm tra";
  const infoCell = isSweep
    ? (rt.last_bar_close ? vnTime(rt.last_bar_close) : (sym.paused ? "tạm dừng" : "đang tải…"))
    : manifestCell(sym.manifests);
  return el("tr", {},
    el("td", { dataLabel: "Mã" },
      el("span", { class: "sym" }, sym.symbol),
      sym.primary ? el("span", { class: "sub" }, "mã chính (config)") : null,
      el("span", { class: "sub" }, validation)),
    el("td", { dataLabel: "Trạng thái" },
      badge(sym.effective_state),
      sym.paused ? el("span", { class: "sub" }, "đã tạm dừng trong registry") : null,
      sym.hint ? el("span", { class: "sub" }, sym.hint) : null),
    el("td", { dataLabel: isSweep ? "Nến H4 đóng" : "Manifest" }, infoCell),
    el("td", { dataLabel: "Chu kỳ" },
      rt.last_cycle_status ? badge(rt.last_cycle_status, "small") : "–",
      rt.last_cycle_at ? el("span", { class: "sub" }, age(rt.last_cycle_at)) : null,
      rt.last_cycle_reasons && rt.last_cycle_reasons.length
        ? el("span", { class: "sub" }, rt.last_cycle_reasons.join(", ")) : null),
    el("td", { dataLabel: "Dữ liệu TT" }, rt.last_market_data_at ? age(rt.last_market_data_at) : "–"),
    el("td", { dataLabel: "Ghi chú" }, sym.note || "–"),
    el("td", { dataLabel: "Thao tác" }, actions),
  );
}

function render(data) {
  state.revision = data.registry.revision;
  state.registered = new Set(data.symbols.map((s) => s.symbol));
  state.refreshMs = Math.max(1000, (data.config.refresh_seconds || 5) * 1000);
  renderVersionPill(data);
  renderBots(data);
  renderBanner(data);
  const isSweep = (data.bot && data.bot.bot === "SWEEP_V1")
    || (data.bots && data.bots.length === 1 && data.bots[0].bot === "SWEEP_V1");
  const col3 = $("sym-col-3");
  if (col3) col3.textContent = isSweep ? "Nến H4 đóng" : "Manifest M15";
  const body = $("symbols-body");
  const rows = data.symbols.map((s) => symbolRow(s, isSweep));
  if (!rows.length) rows.push(el("tr", {}, el("td", { class: "empty", colspan: "7" }, "Chưa có mã nào.")));
  body.replaceChildren(...rows);
  $("registry-info").textContent =
    `${data.symbols.length} / ${data.config.max_symbols} mã · revision ${data.registry.revision}`
    + `${data.registry.stored ? "" : " (mặc định từ config)"}`;
  const extra = $("extra-running");
  extra.textContent = data.running_not_registered.length
    ? `Bot đang chạy mã không có trong danh sách: ${data.running_not_registered.join(", ")}` : "";
  extra.classList.toggle("hidden", !data.running_not_registered.length);
  $("refreshed").textContent = `Cập nhật ${vnTime(new Date()).slice(11)}`;
}

async function refresh() {
  try {
    render(await api("GET", "/api/overview"));
  } catch (error) {
    $("refreshed").textContent = `Lỗi tải: ${error.message}`;
  } finally {
    clearTimeout(state.timer);
    state.timer = setTimeout(refresh, state.refreshMs);
  }
}

// -- actions ----------------------------------------------------------------------------------

async function run(action, okMessage) {
  if (state.busy) return null;
  state.busy = true;
  document.body.classList.add("busy");
  try {
    const result = await action();
    if (okMessage) toast(typeof okMessage === "function" ? okMessage(result) : okMessage);
    return result;
  } catch (error) {
    toast(error.status === 409 ? `${error.message}` : `Lỗi: ${error.message}`, true);
    return null;
  } finally {
    state.busy = false;
    document.body.classList.remove("busy");
    refresh();
  }
}

function startBot(name) {
  const send = Boolean(state.send[name]);
  const feedDesc = name === "SWEEP_V1"
    ? "Bot đọc dữ liệu công khai Binance qua WebSocket H4 (không đặt lệnh)."
    : "Bot đọc dữ liệu công khai Binance mỗi 30 giây, không đặt lệnh.";
  const msg = `Bật bot ${name}${send ? " và GỬI tín hiệu Telegram" : " (chỉ ghi lại, không gửi Telegram)"}?\n${feedDesc}`;
  if (!window.confirm(msg)) return null;
  return run(() => api("POST", `/api/bots/${name}/start`, { send }),
    (r) => `Bot ${name} đã bật (PID ${r.pid}), log: ${r.log_file}`);
}

function stopBot(name, force) {
  const msg = force
    ? `BUỘC DỪNG bot ${name}? Tiến trình bị dừng ngay, không chờ hết chu kỳ.`
    : `Tắt bot ${name}? Bot dừng sau khi xong chu kỳ hiện tại.`;
  if (!window.confirm(msg)) return null;
  return run(() => api("POST", `/api/bots/${name}/stop`, { force }),
    force ? `Bot ${name}: đã buộc dừng` : `Bot ${name}: đã gửi lệnh tắt`);
}

function togglePause(sym) {
  return run(() => api("PATCH", `/api/symbols/${encodeURIComponent(sym.symbol)}`,
    { paused: !sym.paused, expected_revision: state.revision }),
  `${sym.symbol}: ${sym.paused ? "tiếp tục" : "tạm dừng"}`);
}

function revalidate(sym) {
  return run(() => api("POST", `/api/symbols/${encodeURIComponent(sym.symbol)}/revalidate`,
    { expected_revision: state.revision }),
  (r) => `${sym.symbol}: ${r.check.ok ? "hợp lệ trên Binance" : r.check.reason}`);
}

function removeSymbol(sym) {
  const warn = sym.primary ? "\nĐây là mã chính trong config." : "";
  if (!window.confirm(`Xóa ${sym.symbol} khỏi danh sách?${warn}\nManifest và sổ tín hiệu vẫn được giữ trên đĩa.`)) return null;
  return run(() => api("DELETE", `/api/symbols/${encodeURIComponent(sym.symbol)}`,
    { expected_revision: state.revision }), `${sym.symbol}: đã xóa khỏi danh sách`);
}

function openEdit(sym) {
  state.editing = sym;
  $("edit-title").textContent = `Ghi chú ${sym.symbol}`;
  $("edit-note").value = sym.note || "";
  $("edit-dialog").showModal();
}

async function saveEdit() {
  const sym = state.editing;
  const note = $("edit-note").value.trim();
  $("edit-dialog").close();
  if (note === (sym.note || "")) { toast("Không có thay đổi"); return; }
  await run(() => api("PATCH", `/api/symbols/${encodeURIComponent(sym.symbol)}`,
    { note, expected_revision: state.revision }), `${sym.symbol}: đã lưu`);
}

// -- symbol picker ----------------------------------------------------------------------------

function renderCatalog() {
  const list = $("add-list");
  const symbols = state.catalog || [];
  const query = $("add-search").value.trim().toUpperCase();
  const shown = query ? symbols.filter((s) => s.symbol.includes(query) || s.base_asset.includes(query)) : symbols;
  const limit = 300;
  const items = shown.slice(0, limit).map((s) => {
    const added = state.registered.has(s.symbol);
    return el("li", {},
      el("span", {}, el("span", { class: "sym" }, s.symbol), el("span", { class: "sub" }, s.base_asset)),
      el("button", {
        class: added ? "btn small" : "btn small btn-primary", type: "button",
        onclick: () => addSymbol(s.symbol), ...(added ? { disabled: "" } : {}),
      }, added ? "Đã có" : "Thêm"));
  });
  if (!items.length) items.push(el("li", { class: "empty" }, "Không tìm thấy mã."));
  list.replaceChildren(...items);
  $("add-status").textContent = `${shown.length} / ${symbols.length} mã USDT perpetual đang giao dịch trên Binance`
    + (shown.length > limit ? ` · hiện ${limit} mã đầu, gõ để lọc thêm` : "");
}

async function openAdd() {
  $("add-search").value = "";
  $("add-dialog").showModal();
  $("add-search").focus();
  if (state.catalog) { renderCatalog(); return; }
  $("add-list").replaceChildren();
  $("add-status").textContent = "Đang tải danh sách mã từ Binance…";
  try {
    const data = await api("GET", "/api/symbols/catalog");
    state.catalog = data.symbols;
    renderCatalog();
  } catch (error) {
    $("add-status").textContent = `Không tải được danh sách: ${error.message}`;
  }
}

async function addSymbol(symbol) {
  const result = await run(() => api("POST", "/api/symbols", { symbol, expected_revision: state.revision }),
    (r) => `${r.symbol}: đã thêm vào danh sách`);
  if (result) {
    state.registered.add(result.symbol);
    renderCatalog();
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("refresh-btn").addEventListener("click", refresh);
  $("add-open").addEventListener("click", openAdd);
  $("add-close").addEventListener("click", () => $("add-dialog").close());
  $("add-search").addEventListener("input", renderCatalog);
  $("edit-save").addEventListener("click", saveEdit);
  $("edit-cancel").addEventListener("click", () => $("edit-dialog").close());
  refresh();
});
