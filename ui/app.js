/* OpenLiveHelper 前端逻辑：无框架、无外部依赖，直接操作 DOM */

const $ = (sel) => document.querySelector(sel);

let state = null;
let lastSeq = 0;
let platform = "bilibili";
let logCount = 0;
let pollTimer = null;

/* ---------------- 基础请求 ---------------- */
async function api(path, body) {
  const options = body === undefined
    ? {}
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(path, options);
  let data = {};
  try {
    data = await response.json();
  } catch (err) {
    throw new Error("服务返回内容异常");
  }
  if (!response.ok || data.ok === false) {
    throw new Error(data.error || `请求失败（${response.status}）`);
  }
  return data;
}

function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = "toast show" + (isError ? " err" : "");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.className = "toast"; }, 2600);
}

/* ---------------- 载入与填充 ---------------- */
async function loadState() {
  state = await api("/api/state");
  const cfg = state.config;

  renderProviders(state.providers);
  setPlatform(cfg.live.platform || "bilibili", true);
  fillForm(cfg);
  renderVoices(state.voices, cfg.tts.voice);
  renderEngine(state.engine);
  $("#relayUrl").textContent = state.relay_url;
  const backend = state.tts_status.backend;
  $("#ttsHint").textContent = backend && backend !== "未初始化"
    ? `当前语音引擎：${backend === "sapi" ? "Windows SAPI（系统内置）" : "System.Speech（系统内置）"}，无需任何密钥。`
    : "使用 Windows 自带语音，无需任何密钥；装了更多中文语音包会自动出现在列表里。";
}

function fillForm(cfg) {
  $("#baseUrl").value = cfg.llm.base_url || "";
  $("#apiKey").value = cfg.llm.api_key || "";
  $("#model").value = cfg.llm.model || "";
  $("#provider").value = cfg.llm.provider || "qwen";
  $("#replyMode").value = cfg.rules.reply_mode || "raw";

  $("#rate").value = cfg.tts.rate;
  $("#volume").value = cfg.tts.volume;
  $("#rateLabel").textContent = cfg.tts.rate;
  $("#volumeLabel").textContent = cfg.tts.volume;

  $("#danmakuSpeak").checked = !!cfg.rules.danmaku_speak;
  $("#giftThanks").checked = !!cfg.rules.gift_thanks;
  $("#songRequest").checked = !!cfg.rules.song_request;
  $("#greetEnter").checked = !!cfg.rules.greet_enter;
  $("#giftThanksText").value = cfg.rules.gift_thanks_text || "";
  $("#maxChars").value = cfg.rules.max_chars;
  $("#minInterval").value = cfg.rules.min_interval;
  $("#maxPerMinute").value = cfg.rules.max_per_minute;
  $("#ignoreKeywords").value = (cfg.rules.ignore_keywords || []).join(", ");

  $("#simInterval").value = cfg.sim.interval;
  $("#simGift").checked = !!cfg.sim.with_gift;

  $("#roomId").value = cfg.live[`${platform}_room_id`] || "";
  $("#llmTag").textContent = providerLabel(cfg.llm.provider);
}

function collectConfig() {
  const provider = $("#provider").value;
  return {
    llm: {
      provider,
      base_url: $("#baseUrl").value.trim(),
      api_key: $("#apiKey").value.trim(),
      model: $("#model").value.trim(),
    },
    tts: {
      voice: $("#voice").value,
      rate: Number($("#rate").value),
      volume: Number($("#volume").value),
    },
    live: {
      platform,
      [`${platform}_room_id`]: $("#roomId").value.trim(),
    },
    rules: {
      danmaku_speak: $("#danmakuSpeak").checked,
      gift_thanks: $("#giftThanks").checked,
      song_request: $("#songRequest").checked,
      greet_enter: $("#greetEnter").checked,
      reply_mode: $("#replyMode").value,
      gift_thanks_text: $("#giftThanksText").value.trim() || "谢谢老板，爱你！",
      max_chars: clamp(Number($("#maxChars").value) || 40, 10, 200),
      min_interval: clamp(Number($("#minInterval").value) || 0, 0, 10),
      max_per_minute: clamp(Number($("#maxPerMinute").value) || 24, 1, 120),
      ignore_keywords: $("#ignoreKeywords").value
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean),
    },
    sim: {
      interval: clamp(Number($("#simInterval").value) || 3, 0.5, 60),
      with_gift: $("#simGift").checked,
    },
  };
}

function renderProviders(providers) {
  const select = $("#provider");
  select.innerHTML = "";
  (providers || []).forEach((item) => {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.label;
    select.appendChild(option);
  });
}

function providerLabel(id) {
  const found = (state?.providers || []).find((item) => item.id === id);
  return found ? found.label : id;
}

function applyProvider(id) {
  const provider = (state?.providers || []).find((item) => item.id === id);
  if (!provider) return;
  if (provider.base_url) $("#baseUrl").value = provider.base_url;
  const list = $("#modelList");
  list.innerHTML = "";
  (provider.models || []).forEach((name) => {
    const option = document.createElement("option");
    option.value = name;
    list.appendChild(option);
  });
  if (provider.models && provider.models.length && !$("#model").value) {
    $("#model").value = provider.models[0];
  }
  $("#llmTag").textContent = provider.label;
  $("#keyHint").textContent = provider.need_key ? "（需要填写）" : "（本地模型可留空）";
}

function renderVoices(voices, selected) {
  const select = $("#voice");
  select.innerHTML = "";
  const auto = document.createElement("option");
  auto.value = "";
  auto.textContent = "自动（优先中文音色）";
  select.appendChild(auto);
  (voices || []).forEach((voice) => {
    const option = document.createElement("option");
    option.value = voice.id;
    option.textContent = voice.name;
    select.appendChild(option);
  });
  if (selected) {
    const exists = Array.from(select.options).some((option) => option.value === selected);
    select.value = exists ? selected : "";
  }
}

/* ---------------- 平台 ---------------- */
function setPlatform(value, silent = false) {
  platform = value === "douyin" ? "douyin" : "bilibili";
  document.querySelectorAll("#platformSwitch button").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.platform === platform);
  });
  $("#platformTag").textContent = platform === "bilibili" ? "B 站" : "抖音";
  $("#relayBox").hidden = platform !== "douyin";
  $("#roomHint").textContent = platform === "bilibili"
    ? "填直播间地址里的那串数字即可，没开播也能连上收弹幕。"
    : "抖音弹幕通过本地中继推送，房间号仅作标记（详见下方说明）。";
  if (state && !silent) {
    $("#roomId").value = state.config.live[`${platform}_room_id`] || "";
  }
}

/* ---------------- 状态渲染 ---------------- */
function renderEngine(engine) {
  if (!engine) return;
  const { status, stats, sim_running: simRunning } = engine;
  const pill = $("#statusPill");
  const text = $("#statusText");

  pill.classList.remove("live", "error");
  if (status.running) {
    if (status.state === "live" || status.state === "waiting") {
      pill.classList.add("live");
      text.textContent = status.platform === "bilibili" ? "B 站接收中" : "抖音中继中";
    } else if (status.state === "error") {
      pill.classList.add("error");
      text.textContent = "连接异常";
    } else {
      text.textContent = "连接中…";
    }
  } else {
    text.textContent = simRunning ? "模拟测试中" : "未开播";
  }

  const liveBtnText = status.running ? "结束直播" : "一键开播";
  $("#btnLive").textContent = liveBtnText;
  $("#btnLive").classList.toggle("danger", status.running);
  $("#btnLiveInline").textContent = status.running ? "结束接收" : "开始接收弹幕";
  $("#btnLiveInline").classList.toggle("danger", status.running);

  $("#statDanmaku").textContent = stats.danmaku;
  $("#statGift").textContent = stats.gift;
  $("#statSpeak").textContent = stats.speak;
  $("#statSong").textContent = stats.song;

  $("#btnSimToggle").textContent = simRunning ? "停止模拟弹幕" : "开启模拟弹幕";
}

/* ---------------- 日志 ---------------- */
function appendLog(items) {
  if (!items || !items.length) return;
  const box = $("#log");
  const fragment = document.createDocumentFragment();
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = `item ${item.kind || "info"}`;
    const time = document.createElement("span");
    time.className = "t";
    time.textContent = item.time;
    const message = document.createElement("span");
    message.className = "m";
    message.textContent = item.text;
    row.append(time, message);
    fragment.appendChild(row);
    logCount += 1;
  });
  box.appendChild(fragment);
  while (box.childElementCount > 240) {
    box.removeChild(box.firstElementChild);
  }
  if ($("#autoScroll").checked) {
    box.scrollTop = box.scrollHeight;
  }
}

async function poll() {
  try {
    const data = await api(`/api/events?since=${lastSeq}`);
    if (data.events && data.events.length) {
      lastSeq = data.last_seq;
      appendLog(data.events);
    }
    if (data.engine) renderEngine(data.engine);
  } catch (err) {
    // 服务重启时静默重试
  }
}

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(poll, 1000);
}

/* ---------------- 动作 ---------------- */
async function saveConfig(silent = false) {
  const result = await api("/api/config", { config: collectConfig() });
  state.config = result.config;
  if (!silent) toast("配置已保存");
  return result;
}

async function toggleLive() {
  try {
    const running = state?.engine?.status?.running;
    if (running) {
      const data = await api("/api/live/stop", {});
      state.engine = data.engine;
      toast("已结束直播");
    } else {
      await saveConfig(true);
      const data = await api("/api/live/start", {
        platform,
        room_id: $("#roomId").value.trim(),
      });
      state.engine = data.engine;
      toast(platform === "bilibili" ? "开始接收 B 站弹幕" : "抖音中继已开启");
    }
    renderEngine(state.engine);
  } catch (err) {
    toast(err.message, true);
  }
}

async function toggleSim() {
  try {
    const running = state?.engine?.sim_running;
    const path = running ? "/api/sim/stop" : "/api/sim/start";
    const body = running ? {} : { interval: collectConfig().sim.interval, with_gift: $("#simGift").checked };
    const data = await api(path, body);
    state.engine = data.engine;
    renderEngine(state.engine);
    toast(running ? "模拟弹幕已停止" : "模拟弹幕已开启");
  } catch (err) {
    toast(err.message, true);
  }
}

async function testTts() {
  try {
    const text = $("#ttsText").value.trim() || "你好，我是开源直播助手。";
    await saveConfig(true);
    await api("/api/tts/test", { text });
    toast("已发送试听");
  } catch (err) {
    toast(err.message, true);
  }
}

async function testLlm() {
  const btn = $("#btnTestLlm");
  btn.disabled = true;
  btn.textContent = "测试中…";
  $("#llmResult").className = "hint";
  $("#llmResult").textContent = "";
  try {
    await saveConfig(true);
    const data = await api("/api/llm/test", {});
    $("#llmResult").className = "hint ok";
    $("#llmResult").textContent = `连接成功：${data.reply}`;
  } catch (err) {
    $("#llmResult").className = "hint err";
    $("#llmResult").textContent = err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "测试连接";
  }
}

async function sendSim() {
  const content = $("#simContent").value.trim();
  const type = $("#simType").value;
  if (type === "danmaku" && !content) {
    toast("先写一句弹幕内容", true);
    return;
  }
  try {
    await api("/api/sim/send", {
      type,
      user: $("#simUser").value.trim() || "测试观众",
      content: type === "gift" ? "" : content,
      gift: content || "小心心",
      num: 1,
    });
    $("#simContent").value = "";
  } catch (err) {
    toast(err.message, true);
  }
}

/* ---------------- 工具 ---------------- */
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/* ---------------- 事件绑定 ---------------- */
function bind() {
  document.querySelectorAll("#platformSwitch button").forEach((btn) => {
    btn.addEventListener("click", () => setPlatform(btn.dataset.platform));
  });

  $("#provider").addEventListener("change", (event) => applyProvider(event.target.value));
  $("#rate").addEventListener("input", (event) => { $("#rateLabel").textContent = event.target.value; });
  $("#volume").addEventListener("input", (event) => { $("#volumeLabel").textContent = event.target.value; });

  $("#btnToggleKey").addEventListener("click", () => {
    const input = $("#apiKey");
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    $("#btnToggleKey").textContent = showing ? "显示" : "隐藏";
  });

  $("#btnSave").addEventListener("click", () => saveConfig().catch((err) => toast(err.message, true)));
  $("#btnLive").addEventListener("click", toggleLive);
  $("#btnLiveInline").addEventListener("click", toggleLive);
  $("#btnSimToggle").addEventListener("click", toggleSim);
  $("#btnSimSend").addEventListener("click", sendSim);
  $("#btnTtsTest").addEventListener("click", testTts);
  $("#btnTestLlm").addEventListener("click", testLlm);
  $("#btnClearLog").addEventListener("click", () => { $("#log").innerHTML = ""; lastSeq = 0; });

  $("#simContent").addEventListener("keydown", (event) => {
    if (event.key === "Enter") sendSim();
  });
  $("#roomId").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !state?.engine?.status?.running) toggleLive();
  });

  document.querySelectorAll("input, select").forEach((el) => {
    el.addEventListener("change", () => { /* 用户可以手动点保存，也可以直接开播时自动保存 */ });
  });
}

/* ---------------- 启动 ---------------- */
(async function init() {
  bind();
  try {
    await loadState();
  } catch (err) {
    toast(`无法连接本地服务：${err.message}`, true);
  }
  startPolling();
  poll();
})();