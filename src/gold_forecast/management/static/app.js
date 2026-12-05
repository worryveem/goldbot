// Goldbot management dashboard (vanilla JS). Every value is rendered with textContent:
// no HTML is ever built from API data. Mutations send X-Goldbot-Request + expected_revision.
"use strict";

const state = {
  revision: null, timer: null, refreshMs: 5000, editing: null, busy: false,
  send: {}, logOpen: {},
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

function utc(iso) {
  if (!iso) return "–";
  return iso.replace("T", " ").replace(/(\.\d+)?(\+00:00|Z)$/, " UTC");
}

function when(iso) {
  return iso ? `${utc(iso)} (${age(iso)})` : "–";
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
  H1: "Khung H1, lọc xu hướng H4",
  M15: "Khung M15 độc lập (DEC-M15-001)",
};

function stat(label, value) {
  return el("div", {}, el("dt", {}, label), el("dd", {}, value ?? "–"));
}

function botCard(bot) {
  const name = bot.bot;
  const ctl = bot.control || {};
  const rt = Object.values(bot.symbols || {})[0] || {};
  const alive = bot.process_alive;
  const stopping = Boolean(ctl.stop_requested_at) && alive;
  let label = STATE_LABEL[bot.state] || bot.state;
  if (stopping) label = "Đang dừng…";
  if (bot.heartbeat_elsewhere) label = "Chạy ở nơi khác";
  const head = el("div", { class: "card-head" },
    el("div", { class: "bot-title" }, el("h3", {}, `Bot ${name}`),
      el("span", { class: `badge big ${stopping ? "warn" : BADGE[bot.state] ?? ""}` }, label)),
    el("span", { class: "muted" }, Object.keys(bot.symbols || {}).join(", ")));
  const telegram = bot.sending_enabled === null || bot.sending_enabled === undefined ? "–"
    : bot.sending_enabled ? "BẬT (gửi tín hiệu)" : "TẮT (chỉ ghi lại)";
  const reasons = (rt.last_cycle_reasons || []).join(", ");
  const stats = el("dl", { class: "stats" },
    stat("Uptime", alive ? duration(bot.uptime_seconds) : "–"),
    stat("Heartbeat gần nhất", when(bot.last_heartbeat)),
    stat("Chu kỳ gần nhất", rt.last_cycle_status
      ? `${rt.last_cycle_status}${reasons ? ` (${reasons})` : ""}` : "–"),
    stat("Số chu kỳ / tín hiệu mới", rt.cycles !== undefined ? `${rt.cycles} / ${rt.new_decisions ?? 0}` : "–"),
    stat("Nến đóng gần nhất", utc(rt.last_h1_close)),
    stat("Dữ liệu thị trường OK", when(bot.last_market_data_at)),
    stat("Telegram", telegram),
    stat("PID", bot.pid),
  );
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
    const checked = state.send[name] ?? false;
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
    el("pre", {}, (ctl.log_tail || []).join("\n") || "Chưa có log."));

  const cls = bot.state === "RUNNING" ? "running" : bot.state === "ERROR" ? "error" : "";
  return el("article", { class: `card bot-card ${cls}` }, head,
    el("p", { class: "bot-sub" }, BOT_DESC[name] || ""), stats, messages, controls,
    bot.control ? log : null);
}

function renderBots(data) {
  $("bots").replaceChildren(...data.bots.map(botCard));
  const running = data.bots.filter((b) => b.process_alive).map((b) => b.bot);
  $("bots-info").textContent = `${running.length ? `Đang chạy: ${running.join(", ")}` : "Không có bot nào chạy"}`
    + ` · tối đa ${data.config.max_running_bots ?? 1} bot cùng lúc (một IP Binance)`;
}

function renderBanner(data) {
  const banner = $("banner");
  const bot = data.bot;
  let text = "";
  if (bot.process_alive && bot.hot_reload_active && !data.registry.applied_by_bot) {
    text = "Bot chưa áp dụng thay đổi mới nhất của danh sách mã (sẽ áp dụng ở chu kỳ tiếp theo).";
  } else if (bot.process_alive && !bot.hot_reload_active) {
    text = "Bot chạy chế độ một mã: thay đổi danh sách mã được lưu nhưng chỉ có hiệu lực khi "
      + "đặt management.bot.apply_registry: true rồi bật lại bot H1.";
  }
  banner.textContent = text;
  banner.classList.toggle("hidden", !text);
}

function manifestCell(manifests) {
  const parts = [];
  for (const tf of ["H1", "H4", "M15"]) {
    const m = (manifests || {})[tf] || {};
    if (tf === "M15" && !m.exists) continue;
    let text = `${tf}: chưa có`;
    let cls = "warn";
    if (m.exists && m.error) { text = `${tf}: lỗi`; cls = "err"; }
    else if (m.exists) {
      text = `${tf}: ${m.live_alerts_allowed ? "ATR đạt" : `ATR ${m.atr_status || "?"}`}`;
      cls = m.live_alerts_allowed ? "ok" : "warn";
    }
    parts.push(badge(text, "small " + cls));
  }
  return el("div", { class: "actions" }, ...parts);
}

function symbolRow(sym) {
  const rt = sym.runtime || {};
  const actions = el("div", { class: "actions" },
    el("button", { class: "btn small", type: "button", onclick: () => togglePause(sym) },
      sym.paused ? "Tiếp tục" : "Tạm dừng"),
    el("button", { class: "btn small", type: "button", onclick: () => openEdit(sym) }, "Sửa / manifest"),
    el("button", { class: "btn small", type: "button", onclick: () => revalidate(sym) }, "Kiểm tra lại"),
    el("button", { class: "btn small btn-danger", type: "button", onclick: () => removeSymbol(sym) }, "Xóa"),
  );
  const v = sym.validation || {};
  const validation = v.error ? `exchangeInfo: ${v.error}`
    : v.tick_size ? `tick ${v.tick_size} · step ${v.step_size} · ${v.contract_type || ""}` : "chưa kiểm tra";
  return el("tr", {},
    el("td", { dataLabel: "Mã" },
      el("span", { class: "sym" }, sym.symbol),
      sym.primary ? el("span", { class: "sub" }, "mã chính (config)") : null,
      el("span", { class: "sub" }, validation)),
    el("td", { dataLabel: "Trạng thái" },
      badge(sym.effective_state),
      sym.bot_timeframe ? el("span", { class: "sub" }, `bot ${sym.bot_timeframe}`) : null,
      sym.paused ? el("span", { class: "sub" }, "đã tạm dừng trong registry") : null,
      sym.hint ? el("span", { class: "sub" }, sym.hint) : null),
    el("td", { dataLabel: "Manifest" }, manifestCell(sym.manifests)),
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
  state.refreshMs = Math.max(1000, (data.config.refresh_seconds || 5) * 1000);
  renderBots(data);
  renderBanner(data);
  const body = $("symbols-body");
  const rows = data.symbols.map(symbolRow);
  if (!rows.length) rows.push(el("tr", {}, el("td", { class: "empty", colspan: "7" }, "Chưa có mã nào.")));
  body.replaceChildren(...rows);
  $("registry-info").textContent =
    `revision ${data.registry.revision}${data.registry.stored ? "" : " (mặc định từ config)"} · tối đa ${data.config.max_symbols} mã`;
  const extra = $("extra-running");
  extra.textContent = data.running_not_registered.length
    ? `Bot đang chạy mã không có trong danh sách: ${data.running_not_registered.join(", ")}` : "";
  extra.classList.toggle("hidden", !data.running_not_registered.length);
  $("refreshed").textContent = `Cập nhật ${new Date().toLocaleTimeString()}`;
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

function provisionText(result) {
  const p = result && result.provision;
  if (!p) return "";
  if (!p.ok) return ` · Tạo manifest thất bại: ${p.error}`;
  return ` · Manifest: ${Object.entries(p.timeframes).map(([k, v]) => `${k} ${v}`).join(", ")}`;
}

function startBot(name) {
  const send = Boolean(state.send[name]);
  const msg = `Bật bot ${name}${send ? " và GỬI tín hiệu Telegram" : " (chỉ ghi lại, không gửi Telegram)"}?`
    + "\nBot đọc dữ liệu công khai Binance mỗi 30 giây, không đặt lệnh.";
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
  $("edit-title").textContent = `Sửa ${sym.symbol}`;
  $("edit-note").value = sym.note || "";
  const m = sym.manifests || {};
  for (const tf of ["H1", "H4"]) {
    const input = $(`edit-${tf.toLowerCase()}`);
    const exists = m[tf] && m[tf].exists;
    input.value = exists ? (m[tf].analysis_start_utc || "") : (sym[`${tf.toLowerCase()}_anchor`] || "");
    input.disabled = Boolean(exists);
  }
  const locked = ["H1", "H4"].filter((tf) => m[tf] && m[tf].exists);
  $("edit-hint").textContent = locked.length
    ? `Manifest ${locked.join(", ")} đã tồn tại: mốc cố định, không ghi đè (DOW-20).`
    : "Mốc là giờ mở của một nến (UTC); cần ít nhất số nến warm-up sau mốc.";
  $("edit-provision").disabled = locked.length === 2;
  $("edit-dialog").showModal();
}

function editPayload() {
  const sym = state.editing;
  const payload = { expected_revision: state.revision };
  const note = $("edit-note").value.trim();
  if (note !== (sym.note || "")) payload.note = note;
  for (const tf of ["h1", "h4"]) {
    const input = $(`edit-${tf}`);
    if (!input.disabled && input.value.trim() !== (sym[`${tf}_anchor`] || "")) {
      payload[`${tf}_anchor`] = input.value.trim() || null;
    }
  }
  return payload;
}

async function saveEdit(withProvision) {
  const sym = state.editing;
  const payload = editPayload();
  $("edit-dialog").close();
  if (withProvision) {
    if (payload.note !== undefined) {
      const saved = await run(() => api("PATCH", `/api/symbols/${encodeURIComponent(sym.symbol)}`,
        { note: payload.note, expected_revision: payload.expected_revision }));
      if (!saved) return;
      payload.expected_revision = saved.revision;
      delete payload.note;
    }
    await run(() => api("POST", `/api/symbols/${encodeURIComponent(sym.symbol)}/provision`, payload),
      (r) => `${sym.symbol}${provisionText(r)}`);
    return;
  }
  if (Object.keys(payload).length === 1) { toast("Không có thay đổi"); return; }
  await run(() => api("PATCH", `/api/symbols/${encodeURIComponent(sym.symbol)}`, payload), `${sym.symbol}: đã lưu`);
}

async function validateSymbol() {
  const symbol = $("add-symbol").value.trim();
  const out = $("validate-result");
  if (!symbol) { out.textContent = "Nhập mã trước"; return; }
  out.textContent = "Đang kiểm tra…";
  const result = await run(() => api("POST", "/api/symbols/validate", { symbol }));
  if (!result) { out.textContent = ""; return; }
  const c = result.check;
  out.textContent = c.ok
    ? `✓ ${c.symbol}: ${c.details.contract_type}, ${c.details.base_asset}/${c.details.quote_asset}, tick ${c.details.tick_size}, step ${c.details.step_size}`
    : `✗ ${c.reason}`;
}

async function addSymbol(event) {
  event.preventDefault();
  const payload = {
    symbol: $("add-symbol").value.trim(),
    note: $("add-note").value.trim(),
    paused: $("add-paused").checked,
    expected_revision: state.revision,
  };
  for (const tf of ["h1", "h4"]) {
    const value = $(`add-${tf}`).value.trim();
    if (value) payload[`${tf}_anchor`] = value;
  }
  const result = await run(() => api("POST", "/api/symbols", payload),
    (r) => `${r.symbol}: đã thêm${provisionText(r)}`);
  if (result) {
    $("add-form").reset();
    $("validate-result").textContent = "";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("refresh-btn").addEventListener("click", refresh);
  $("validate-btn").addEventListener("click", validateSymbol);
  $("add-form").addEventListener("submit", addSymbol);
  $("edit-save").addEventListener("click", () => saveEdit(false));
  $("edit-provision").addEventListener("click", () => saveEdit(true));
  $("edit-cancel").addEventListener("click", () => $("edit-dialog").close());
  refresh();
});
