/* Flux Realism Studio —— 前端交互 */
(function () {
  "use strict";

  var CONFIG = window.__APP_CONFIG__ || {};
  var DEFAULT_MODEL = "XLabs-AI/flux-RealismLora";
  var $ = function (id) { return document.getElementById(id); };

  var PROMPT_VERSIONS = [
    {
      id: "v1",
      label: "V1",
      title: "基础描述",
      note: "只写主体，看模型默认怎么理解",
      prompt: "a Chinese college student reading a book in a library",
    },
    {
      id: "v2",
      label: "V2",
      title: "场景与光线",
      note: "加入地点、窗户、自然光、桌面和背景",
      prompt: "a candid photograph of a Chinese university student sitting by a window in a campus library, reading a paperback book, soft late-afternoon daylight, wooden table, blurred bookshelves in the background, natural colors, realistic skin texture",
    },
    {
      id: "v3",
      label: "V3",
      title: "真实感约束",
      note: "加入镜头、景深、抓拍感和排除项",
      prompt: "a candid photograph of a Chinese university student sitting by a window in a campus library, reading a paperback book, soft late-afternoon daylight coming through the window, slight dust in the air, natural skin texture, simple beige sweater, wooden table, blurred bookshelves in the background, 35mm lens, f/2.0, shallow depth of field, realistic colors, documentary photography style, no text, no watermark, no logo",
    },
  ];

  var MODEL_LABELS = {
    "XLabs-AI/flux-RealismLora": "XLabs-AI/flux-RealismLora · 作业指定真实感 LoRA · fal-ai / HF Space 回退",
    "black-forest-labs/FLUX.1-dev": "black-forest-labs/FLUX.1-dev · 备用 Flux 模型 · fal-ai",
  };

  var state = {
    version: "v3",
    loading: false,
    current: null,
    images: [],
    history: [],
  };

  var promptInput = $("prompt");
  var promptCount = $("prompt-count");
  var versionGrid = $("version-grid");
  var modelSelect = $("model");
  var generateBtn = $("generate-btn");
  var generateLabel = $("generate-label");
  var copyBtn = $("copy-btn");
  var clearBtn = $("clear-btn");
  var tokenWarning = $("token-warning");
  var apiStatus = $("api-status");
  var resultStatus = $("result-status");
  var resultFrame = $("result-frame");
  var resultImage = $("result-image");
  var emptyState = $("empty-state");
  var loadingState = $("loading-state");
  var errorState = $("error-state");
  var errorMessage = $("error-message");
  var errorAttempts = $("error-attempts");
  var resultMeta = $("result-meta");
  var resultActions = $("result-actions");
  var downloadBtn = $("download-btn");
  var viewLogBtn = $("view-log-btn");
  var gallery = $("gallery");
  var galleryCount = $("gallery-count");
  var logBox = $("log");
  var logStatus = $("log-status");
  var historyList = $("history-list");

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function truncate(value, length) {
    var text = String(value == null ? "" : value);
    return text.length <= length ? text : text.slice(0, length - 1) + "…";
  }

  function formatBytes(bytes) {
    var n = Number(bytes || 0);
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / 1048576).toFixed(2) + " MB";
  }

  function formatTime(iso) {
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso || "");
    return date.toLocaleString("zh-CN", { hour12: false });
  }

  function shortEndpoint(endpoint) {
    var text = String(endpoint || "");
    if (text.indexOf("router.huggingface.co") !== -1) return "router.huggingface.co";
    if (text.indexOf("api-inference.huggingface.co") !== -1) return "api-inference.huggingface.co";
    return truncate(text, 38);
  }

  function updateCount() {
    promptCount.textContent = promptInput.value.length + " / 2000";
  }

  function renderVersionCards() {
    versionGrid.innerHTML = PROMPT_VERSIONS.map(function (version) {
      var active = state.version === version.id;
      return '<button type="button" class="version-card' + (active ? " active" : "") +
        '" data-version="' + esc(version.id) + '" aria-pressed="' + active + '">' +
        '<span class="version-label">' + esc(version.label) + "</span>" +
        "<strong>" + esc(version.title) + "</strong>" +
        "<small>" + esc(version.note) + "</small>" +
        "</button>";
    }).join("");
    versionGrid.querySelectorAll("[data-version]").forEach(function (button) {
      button.addEventListener("click", function () {
        setVersion(button.dataset.version);
      });
    });
  }

  function setVersion(id) {
    var version = PROMPT_VERSIONS.filter(function (item) { return item.id === id; })[0];
    if (!version) return;
    state.version = id;
    promptInput.value = version.prompt;
    updateCount();
    renderVersionCards();
  }

  function renderModelOptions() {
    var models = (CONFIG.allowedModels && CONFIG.allowedModels.length)
      ? CONFIG.allowedModels.slice()
      : [DEFAULT_MODEL, "black-forest-labs/FLUX.1-dev"];
    var defaultModel = CONFIG.defaultModel || DEFAULT_MODEL;
    if (models.indexOf(defaultModel) === -1) models.unshift(defaultModel);
    modelSelect.innerHTML = models.map(function (model) {
      var label = MODEL_LABELS[model] || model;
      return '<option value="' + esc(model) + '">' + esc(label) + "</option>";
    }).join("");
    modelSelect.value = defaultModel;
  }

  function renderApiStatus() {
    if (CONFIG.tokenConfigured) {
      apiStatus.textContent = "API 已配置";
      apiStatus.className = "status-pill";
      tokenWarning.hidden = true;
    } else {
      apiStatus.textContent = "缺少 HF_TOKEN";
      apiStatus.className = "status-pill warn";
      tokenWarning.hidden = false;
    }
  }

  function showLoading(prompt, model) {
    emptyState.hidden = true;
    errorState.hidden = true;
    resultImage.hidden = true;
    loadingState.hidden = false;
    resultMeta.hidden = true;
    resultActions.hidden = true;
    resultStatus.textContent = "生成中";
    resultStatus.className = "status-chip busy";
    logStatus.textContent = "请求中";
    logStatus.className = "status-chip busy";
    logBox.textContent = "正在调用 /api/generate ...\n" +
      "模型: " + model + "\n" +
      "提示词: " + truncate(prompt, 200) + "\n\n" +
      "等待服务端返回图片；成功后这里会显示真实的 HTTP 状态、端点、耗时和尝试记录。";
  }

  function renderMeta(record) {
    var chips = [];
    chips.push('<span class="meta-chip' + (record.fallback ? " warn" : "") + '"><strong>模型</strong> ' +
      esc(record.modelUsed || record.modelRequested || "") + "</span>");
    if (record.provider) {
      chips.push('<span class="meta-chip"><strong>提供方</strong> ' + esc(record.provider) + "</span>");
    }
    if (record.fallback) {
      chips.push('<span class="meta-chip warn"><strong>回退</strong> ' +
        esc(record.fallbackNote || "备用路径") + "</span>");
    }
    chips.push('<span class="meta-chip good"><strong>HTTP</strong> ' + esc(record.status || "") + "</span>");
    chips.push('<span class="meta-chip"><strong>耗时</strong> ' + (Number(record.elapsedMs || 0) / 1000).toFixed(2) + " s</span>");
    chips.push('<span class="meta-chip"><strong>大小</strong> ' + esc(formatBytes(record.imageBytes)) + "</span>");
    chips.push('<span class="meta-chip"><strong>端点</strong> ' + esc(shortEndpoint(record.endpoint)) + "</span>");
    resultMeta.innerHTML = chips.join("");
  }

  function showSuccess(record) {
    var source = record.imageDataUrl || record.imageUrl;
    if (source) {
      resultImage.src = source;
      resultImage.alt = "Flux 生成结果";
      resultImage.hidden = false;
    } else {
      resultImage.hidden = true;
    }
    emptyState.hidden = true;
    loadingState.hidden = true;
    errorState.hidden = true;
    resultStatus.textContent = "完成";
    resultStatus.className = "status-chip ok";
    logStatus.textContent = "HTTP " + (record.status || 200);
    logStatus.className = "status-chip ok";
    renderMeta(record);
    resultMeta.hidden = false;
    downloadBtn.href = record.imageUrl || record.imageDataUrl || "#";
    downloadBtn.download = "flux-realism-" + (record.requestId || "image") + ".png";
    resultActions.hidden = false;
    logBox.textContent = formatRecord(record);
    state.current = record;
    if (!state.images.some(function (item) { return item.requestId === record.requestId; })) {
      state.images.unshift(record);
      state.images = state.images.slice(0, 8);
      renderGallery();
    }
  }

  function showError(error) {
    var payload = error || {};
    emptyState.hidden = true;
    loadingState.hidden = true;
    resultImage.hidden = true;
    errorState.hidden = false;
    errorMessage.textContent = payload.message || "未知错误";
    var attempts = payload.attempts || [];
    errorAttempts.hidden = attempts.length === 0;
    errorAttempts.textContent = attempts.length ? JSON.stringify(attempts, null, 2) : "";
    resultStatus.textContent = "失败";
    resultStatus.className = "status-chip error";
    logStatus.textContent = "调用失败";
    logStatus.className = "status-chip error";
    resultMeta.hidden = true;
    resultActions.hidden = true;
    logBox.textContent = formatRecord(payload);
    state.current = null;
  }

  function formatRecord(record) {
    if (!record) return "还没有调用记录。";
    var lines = [];
    var copy = Object.assign({}, record);
    delete copy.imageDataUrl;
    if (record.ok) {
      lines.push("状态: HTTP " + (record.status || 200) + " · 图片已返回");
      lines.push("请求 ID: " + (record.requestId || "—"));
      lines.push("时间: " + formatTime(record.timestamp));
      lines.push("模型（请求）: " + (record.modelRequested || "—"));
      lines.push("模型（实际）: " + (record.modelUsed || "—") + (record.fallback ? "（" + (record.fallbackNote || "备用路径") + "）" : ""));
      if (record.provider) lines.push("提供方: " + record.provider);
      lines.push("端点: " + (record.endpoint || "—"));
      lines.push("耗时: " + (Number(record.elapsedMs || 0) / 1000).toFixed(2) + " s");
      lines.push("图片大小: " + formatBytes(record.imageBytes));
    } else {
      lines.push("状态: 失败" + (record.status ? " · HTTP " + record.status : ""));
      lines.push("错误码: " + (record.code || "unknown"));
      lines.push("错误信息: " + (record.message || "—"));
      lines.push("请求 ID: " + (record.requestId || "—"));
      if (record.elapsedMs) lines.push("耗时: " + (Number(record.elapsedMs) / 1000).toFixed(2) + " s");
    }
    if (record.attempts && record.attempts.length) {
      lines.push("");
      lines.push("尝试记录:");
      record.attempts.forEach(function (attempt, index) {
        lines.push("  " + (index + 1) + ". " + attempt.model);
        lines.push("     " + (attempt.endpoint || "—"));
        lines.push("     HTTP " + (attempt.status == null ? "—" : attempt.status) +
          " · " + (Number(attempt.elapsedMs || 0) / 1000).toFixed(2) + " s" +
          (attempt.bytes ? " · " + attempt.bytes + " bytes" : ""));
        if (attempt.provider) lines.push("     provider: " + attempt.provider);
        if (attempt.error) lines.push("     " + attempt.error);
      });
    }
    lines.push("");
    lines.push("原始记录（已移除图片 base64）:");
    lines.push(JSON.stringify(copy, null, 2));
    return lines.join("\n");
  }

  function renderGallery() {
    galleryCount.textContent = state.images.length + " 张";
    if (!state.images.length) {
      gallery.innerHTML = '<div class="gallery-empty">本次会话还没有生成图片</div>';
      return;
    }
    gallery.innerHTML = state.images.map(function (image, index) {
      return '<button type="button" class="gallery-item" data-index="' + index + '" title="' +
        esc(image.prompt) + '">' +
        '<img src="' + esc(image.imageUrl || image.imageDataUrl) + '" alt="生成图像缩略图">' +
        "<small>" + esc(formatTime(image.timestamp)) + " · " + esc(image.modelUsed || "") + "</small>" +
        "</button>";
    }).join("");
    gallery.querySelectorAll("[data-index]").forEach(function (button) {
      button.addEventListener("click", function () {
        var record = state.images[Number(button.dataset.index)];
        if (record) showSuccess(record);
      });
    });
  }

  function showHistoryRecord(record) {
    if (!record) return;
    if (record.imageUrl) {
      resultImage.src = record.imageUrl;
      resultImage.alt = "历史生成结果";
      resultImage.hidden = false;
    } else {
      resultImage.hidden = true;
    }
    emptyState.hidden = true;
    loadingState.hidden = true;
    errorState.hidden = true;
    resultStatus.textContent = "历史调用";
    resultStatus.className = "status-chip";
    logStatus.textContent = "HTTP " + (record.status || 200);
    logStatus.className = "status-chip ok";
    renderMeta(record);
    resultMeta.hidden = false;
    downloadBtn.href = record.imageUrl || "#";
    downloadBtn.download = "flux-realism-" + (record.requestId || "image") + ".png";
    resultActions.hidden = false;
    logBox.textContent = formatRecord(record);
    state.current = record;
  }

  function renderHistory(logs) {
    state.history = logs || [];
    if (!state.history.length) {
      historyList.innerHTML = '<p class="history-empty">暂无</p>';
      return;
    }
    historyList.innerHTML = state.history.map(function (record, index) {
      return '<button type="button" class="history-item" data-index="' + index + '">' +
        "<strong>" + esc(record.modelUsed || record.modelRequested || "未知模型") +
        ' <span class="ok">· HTTP ' + esc(record.status || 200) + "</span></strong>" +
        "<small>" + esc(formatTime(record.timestamp)) + " · " +
        (Number(record.elapsedMs || 0) / 1000).toFixed(1) + " s</small>" +
        "<small>" + esc(truncate(record.prompt || "", 60)) + "</small>" +
        "</button>";
    }).join("");
    historyList.querySelectorAll("[data-index]").forEach(function (button) {
      button.addEventListener("click", function () {
        var record = state.history[Number(button.dataset.index)];
        if (record) showHistoryRecord(record);
      });
    });
  }

  function fetchLogs() {
    return fetch("/api/logs?limit=8")
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data || !data.ok || !Array.isArray(data.logs)) return;
        renderHistory(data.logs);
        if (data.logs.length && !state.current) {
          showHistoryRecord(data.logs[0]);
        }
      })
      .catch(function () { /* 历史记录不是核心功能，失败时保持空状态即可 */ });
  }

  function generate() {
    if (state.loading) return;
    var prompt = promptInput.value.trim();
    if (!prompt) {
      showError({ ok: false, code: "empty_prompt", message: "提示词不能为空，请先写一段描述或选择一个版本。" });
      return;
    }
    var model = modelSelect.value;
    state.loading = true;
    generateBtn.disabled = true;
    generateLabel.textContent = "正在生成...";
    showLoading(prompt, model);

    fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: prompt, model: model }),
    })
      .then(function (response) {
        return response.json().catch(function () {
          return { ok: false, code: "bad_response", message: "服务端返回了无法解析的响应（HTTP " + response.status + "）。" };
        }).then(function (data) {
          if (response.ok && data && data.ok) {
            showSuccess(data);
          } else {
            showError(data || { ok: false, message: "请求失败" });
          }
        });
      })
      .catch(function (error) {
        showError({
          ok: false,
          code: "network_error",
          message: "无法连接本地 Flask 服务：" + (error && error.message ? error.message : String(error)),
        });
      })
      .finally(function () {
        state.loading = false;
        generateBtn.disabled = false;
        generateLabel.textContent = "生成图像";
      });
  }

  function legacyCopy(text) {
    var textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.top = "-1000px";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    textarea.setSelectionRange(0, textarea.value.length);
    try {
      var ok = document.execCommand("copy");
      document.body.removeChild(textarea);
      return ok;
    } catch (error) {
      document.body.removeChild(textarea);
      return false;
    }
  }

  function copyPrompt() {
    var text = promptInput.value;
    if (!text) return;
    function done(ok) {
      copyBtn.textContent = ok ? "已复制" : "复制失败";
      setTimeout(function () { copyBtn.textContent = "复制提示词"; }, 1300);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }).catch(function () { done(legacyCopy(text)); });
    } else {
      done(legacyCopy(text));
    }
  }

  function init() {
    renderApiStatus();
    renderModelOptions();
    renderVersionCards();
    setVersion("v3");
    updateCount();
    renderGallery();

    promptInput.addEventListener("input", function () {
      updateCount();
      if (state.version !== "custom") {
        state.version = "custom";
        renderVersionCards();
      }
    });
    generateBtn.addEventListener("click", generate);
    copyBtn.addEventListener("click", copyPrompt);
    clearBtn.addEventListener("click", function () {
      promptInput.value = "";
      state.version = "custom";
      updateCount();
      renderVersionCards();
      promptInput.focus();
    });
    viewLogBtn.addEventListener("click", function () {
      var panel = document.querySelector(".log-panel");
      if (panel) panel.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    fetchLogs();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
