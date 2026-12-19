(() => {
  const state = {
    meta: null,
    smtp: null,
    preflight: null,
    jobs: [],
    activeView: "import", // "import" | "detail"
    activeTab: "volumes", // "volumes" | "pages" | "report"
    selectedJobId: null,
    stagedMode: null, // "upload" | "paths"
    stagedUploadFiles: [],
    stagedLocalPaths: [],
    batchMode: "separate",
    outputFormat: "epub",
    readingDirection: "rtl",
    provider: "qq",
    pollTimer: null,
    draftJobId: null,
    draftUpdatedAt: null,
    draftIncluded: new Set(),
    draftDirty: false,
    visiblePageCount: 60,
    lightboxIdx: -1,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function toast(msg, kind = "info") {
    const el = document.createElement("div");
    el.className = `toast ${kind === "error" ? "toast-error" : kind === "ok" ? "toast-ok" : ""}`;
    el.textContent = msg;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    let val = bytes;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i++;
    }
    return `${val.toFixed(i === 0 ? 0 : val >= 100 ? 1 : 2)} ${units[i]}`;
  }

  function statusInfo(st) {
    const map = {
      queued: ["排队中", "pill-running", "dot-running"],
      ingesting: ["清洗解包中", "pill-running", "dot-running"],
      optimizing: ["画面瘦身中", "pill-running", "dot-running"],
      packaging: ["EPUB 打包中", "pill-running", "dot-running"],
      ready: ["已就绪", "pill-ready", "dot-ok"],
      sending: ["推送中", "pill-running", "dot-running"],
      completed: ["已推送", "pill-ok", "dot-ok"],
      failed: ["失败", "pill-error", "dot-error"],
    };
    return map[st] || [st, "pill-ready", "dot-neutral"];
  }

  function volStatusInfo(st) {
    const map = {
      pending: ["待推送", "pill-ready"],
      sending: ["推送中", "pill-running"],
      sent: ["已发送", "pill-ok"],
      failed: ["发送失败", "pill-error"],
    };
    return map[st] || [st, "pill-ready"];
  }

  function fileTag(name) {
    const low = name.toLowerCase();
    if (low.endsWith(".pdf")) return "PDF";
    if (low.endsWith(".zip") || low.endsWith(".cbz")) return "ZIP";
    if (low.endsWith(".rar") || low.endsWith(".cbr")) return "RAR";
    if (low.endsWith(".7z") || low.endsWith(".cb7")) return "7Z";
    if (low.endsWith(".tar") || low.endsWith(".tgz") || low.endsWith(".gz")) return "TAR";
    if (/\.(png|jpe?g|webp|bmp|gif|tiff?|avif|heic)$/.test(low)) return "图片";
    return "文件夹";
  }

  async function api(url, options = {}) {
    const res = await fetch(url, options);
    const contentType = res.headers.get("content-type") || "";
    const body = contentType.includes("application/json") ? await res.json() : await res.text();
    if (!res.ok) {
      const detail = typeof body === "object" && body && body.detail ? body.detail : String(body || res.statusText);
      throw new Error(detail);
    }
    return body;
  }

  // ---------- View & Tab Navigation ----------
  function switchView(view) {
    state.activeView = view;
    const isImport = view === "import";
    $("importView").classList.toggle("hidden", !isImport);
    $("detailView").classList.toggle("hidden", isImport);
    $("btnNavImport").classList.toggle("active", isImport);
    renderSidebarJobs();
    if (!isImport) {
      renderSelectedJob();
    }
  }

  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll("#detailTabsBar .tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    $("tabPanelVolumes").classList.toggle("hidden", tab !== "volumes");
    $("tabPanelPages").classList.toggle("hidden", tab !== "pages");
    $("tabPanelReport").classList.toggle("hidden", tab !== "report");
  }

  // ---------- Init, Meta & Preflight ----------
  async function loadMeta() {
    const meta = await api("/api/meta");
    state.meta = meta;
    state.smtp = meta.smtp;

    const devSelect = $("optDevice");
    devSelect.innerHTML = "";
    for (const p of meta.device_profiles) {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.name;
      devSelect.appendChild(opt);
    }

    applyOptionsToForm(meta.default_options);
    renderSmtpStatus();
  }

  function policyValueFromOptions(opts) {
    const mode = opts?.split_mode || "single_autofit";
    if (mode === "split") {
      const mb = opts?.max_volume_mb || 25;
      return mb <= 18 ? "split:18" : "split:25";
    }
    return mode === "single_keep" ? "single_keep" : "single_autofit";
  }

  function parseSplitPolicy(val) {
    if (val === "single_keep") return { split_mode: "single_keep", max_volume_mb: 0 };
    if (val && val.startsWith("split:")) {
      return { split_mode: "split", max_volume_mb: parseFloat(val.split(":")[1]) || 25 };
    }
    return { split_mode: "single_autofit", max_volume_mb: 0, auto_fit_mb: 26 };
  }

  function applyOptionsToForm(opts) {
    if (!opts) return;
    $("optDevice").value = opts.device_profile || "kpw3";
    state.outputFormat = opts.output_format || "epub";
    document.querySelectorAll("[data-fmt]").forEach((b) => {
      b.classList.toggle("active", b.dataset.fmt === state.outputFormat);
    });
    state.readingDirection = opts.reading_direction || "rtl";
    document.querySelectorAll("[data-dir]").forEach((b) => {
      b.classList.toggle("active", b.dataset.dir === state.readingDirection);
    });
    $("optSplitPolicy").value = policyValueFromOptions(opts);
    $("optGrayscale").checked = opts.grayscale !== false;
    $("optAutoCrop").checked = opts.auto_crop !== false;
    $("optEnhance").checked = opts.enhance_contrast !== false;
    $("optWebtoon").checked = opts.webtoon_split !== false;
    $("optSpread").value = opts.spread_mode || "split";
    $("optQuality").value = String(opts.jpeg_quality ?? 80);
    $("optQualityVal").textContent = String(opts.jpeg_quality ?? 80);
    $("optAutoSend").checked = Boolean(opts.auto_send);
    updateStartButtonLabel();
    renderPresetSummary();
  }

  function readOptionsFromForm() {
    const sp = parseSplitPolicy($("optSplitPolicy").value);
    return {
      device_profile: $("optDevice").value,
      output_format: state.outputFormat,
      reading_direction: state.readingDirection,
      grayscale: $("optGrayscale").checked,
      auto_crop: $("optAutoCrop").checked,
      enhance_contrast: $("optEnhance").checked,
      spread_mode: $("optSpread").value,
      webtoon_split: $("optWebtoon").checked,
      jpeg_quality: parseInt($("optQuality").value, 10) || 80,
      split_mode: sp.split_mode,
      auto_fit_mb: sp.auto_fit_mb || 26.0,
      max_volume_mb: sp.max_volume_mb,
      pdf_dpi: 260,
      auto_send: $("optAutoSend").checked,
    };
  }

  function renderPresetSummary() {
    const opts = readOptionsFromForm();
    const devMap = { kpw3: "KPW3", basic: "Basic", kpw5: "KPW5", scribe: "Scribe", colorsoft: "Colorsoft" };
    const splitLabel =
      opts.split_mode === "split"
        ? `${opts.max_volume_mb}MB 分卷`
        : opts.split_mode === "single_keep"
        ? "整本不分卷"
        : "整本不分卷 · 智能压图";
    const chips = [
      `${devMap[opts.device_profile] || opts.device_profile} ${opts.grayscale ? "黑白" : "彩色"}`,
      opts.output_format === "pdf" ? "瘦身 PDF" : "兼容 EPUB",
      opts.reading_direction === "rtl" ? "日漫右开" : "左开",
      splitLabel,
    ];
    if (opts.auto_crop) chips.push("切白边");
    if (opts.spread_mode === "split") chips.push("跨页拆分");
    if (opts.webtoon_split) chips.push("条漫切页");

    const wrap = $("presetSummaryChips");
    wrap.innerHTML = chips.map((c) => `<span class="preset-chip">${escapeHtml(c)}</span>`).join("");
  }

  function updateStartButtonLabel() {
    const autoSend = $("optAutoSend").checked;
    const fmtLabel = state.outputFormat === "pdf" ? "PDF" : "EPUB";
    $("btnStartJob").textContent = autoSend ? "开始清洗并推送到 Kindle" : `开始清洗并打包 ${fmtLabel}`;
  }

  function renderSmtpStatus() {
    const cfg = state.smtp;
    const dot = $("smtpDot");
    const title = $("smtpDockTitle");
    const sub = $("smtpStatusText");

    const ready = cfg && cfg.sender_email && cfg.kindle_email && cfg.has_auth_code;
    if (ready) {
      dot.className = "dock-dot dot-ok";
      title.textContent = "QQ 邮箱推送已就绪";
      sub.textContent = `${cfg.sender_email} → ${cfg.kindle_email}`;
    } else {
      dot.className = "dock-dot dot-warn";
      title.textContent = "未配置推送邮箱";
      sub.textContent = "点击填写 QQ 授权码与 Kindle 地址";
    }
  }

  async function loadPreflight(showToastOnDone = false) {
    $("preflightDot").className = "dock-dot dot-neutral";
    $("preflightPillText").textContent = "环境自检中...";
    try {
      const report = await api("/api/preflight");
      state.preflight = report;
      renderPreflight();
      if (showToastOnDone) toast("已完成本机前置环境自检", "ok");
    } catch {
      $("preflightDot").className = "dock-dot dot-warn";
      $("preflightPillText").textContent = "环境自检失败";
    }
  }

  function renderPreflight() {
    const r = state.preflight;
    if (!r) return;
    const dot = $("preflightDot");
    const title = $("preflightPillText");
    const sub = $("preflightDockSub");
    const alertBanner = $("preflightAlertBanner");

    const errorItems = r.items.filter((i) => i.status === "error");
    const sysWarnItems = r.items.filter((i) => i.status === "warn" && i.id !== "smtp_net");

    if (errorItems.length > 0) {
      dot.className = "dock-dot dot-error";
      title.textContent = `环境异常 (${errorItems.length})`;
      sub.textContent = errorItems[0].summary;
      alertBanner.classList.remove("hidden");
      $("preflightAlertText").innerHTML = `<strong>启动自检发现异常：</strong>${escapeHtml(
        errorItems.map((e) => `${e.name}：${e.summary}`).join("；")
      )}`;
    } else if (sysWarnItems.length > 0) {
      dot.className = "dock-dot dot-warn";
      title.textContent = `环境提醒 (${sysWarnItems.length})`;
      sub.textContent = sysWarnItems[0].summary;
      alertBanner.classList.add("hidden");
    } else {
      dot.className = "dock-dot dot-ok";
      title.textContent = r.is_frozen_exe ? "免装环境就绪" : "运行环境就绪";
      sub.textContent = r.is_frozen_exe ? "已内嵌引擎 · 无需装 Python" : `Python ${r.python_version} · 全部通过`;
      alertBanner.classList.add("hidden");
    }

    $("preflightSub").textContent = `${r.os_info} · ${r.is_frozen_exe ? "绿色免安装版" : "源码模式"}`;
    $("preflightCheckedAt").textContent = `最近检测：${r.checked_at}`;
    $("preflightNote").classList.toggle("hidden", !r.is_frozen_exe);

    const list = $("preflightList");
    list.innerHTML = "";
    const badgeMap = { ok: ["正常", "pill-ok"], warn: ["提醒", "pill-warn"], error: ["异常", "pill-error"] };

    for (const item of r.items) {
      const [bText, bCls] = badgeMap[item.status] || [item.status, "pill-ready"];
      const row = document.createElement("div");
      row.className = "check-row";
      const main = document.createElement("div");
      main.className = "check-main";
      main.innerHTML = `
        <div class="check-head">
          <span>${escapeHtml(item.name)}</span>
          <span class="pill ${bCls}">${bText}</span>
        </div>
        <div class="check-summary">${escapeHtml(item.summary)}</div>
        ${item.detail ? `<div class="check-detail">${escapeHtml(item.detail)}</div>` : ""}
      `;
      row.appendChild(main);

      if (item.action_url && item.action_hint) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-ghost btn-sm";
        btn.textContent = `${item.action_hint} ↗`;
        btn.onclick = () => {
          api("/api/open-external-url", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: item.action_url }),
          }).catch(() => {});
        };
        row.appendChild(btn);
      } else if (item.id === "smtp_net" && item.status !== "ok") {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary btn-sm";
        btn.textContent = "去配置";
        btn.onclick = () => {
          closePreflightModal();
          openSettingsModal();
        };
        row.appendChild(btn);
      }
      list.appendChild(row);
    }
  }

  function openPreflightModal() {
    if (!state.preflight) loadPreflight(false);
    else renderPreflight();
    $("preflightModal").classList.remove("hidden");
  }
  function closePreflightModal() {
    $("preflightModal").classList.add("hidden");
  }

  // ---------- Staging Files ----------
  function renderStaged() {
    const box = $("stagedBox");
    const list = $("stagedList");
    const batchRow = $("batchModeRow");
    const startBtn = $("btnStartJob");

    const items =
      state.stagedMode === "paths"
        ? state.stagedLocalPaths.map((p) => ({ label: p.split(/[\\/]/).pop() || p, full: p }))
        : state.stagedUploadFiles.map((x) => ({ label: x.relPath || x.file.name, full: x.relPath || x.file.name }));

    if (items.length === 0) {
      box.classList.add("hidden");
      startBtn.disabled = true;
      return;
    }

    box.classList.remove("hidden");
    startBtn.disabled = false;
    $("stagedSummary").textContent =
      state.stagedMode === "paths" ? `已选 ${items.length} 项本地路径（零拷贝）` : `已拖入 ${items.length} 个文件`;

    list.innerHTML = "";
    const maxShow = 30;
    items.slice(0, maxShow).forEach((item) => {
      const li = document.createElement("li");
      li.className = "staged-chip";
      li.title = item.full;
      li.innerHTML = `<span class="staged-chip-name">${escapeHtml(item.label)}</span><span class="staged-chip-tag">${fileTag(item.label)}</span>`;
      list.appendChild(li);
    });
    if (items.length > maxShow) {
      const li = document.createElement("li");
      li.className = "staged-chip";
      li.textContent = `还有 ${items.length - maxShow} 项...`;
      list.appendChild(li);
    }

    const nonImages = items.filter((it) => fileTag(it.label) !== "图片");
    if (nonImages.length > 1) {
      batchRow.classList.remove("hidden");
    } else {
      batchRow.classList.add("hidden");
      state.batchMode = "merge";
    }
  }

  function clearStaged() {
    state.stagedMode = null;
    state.stagedUploadFiles = [];
    state.stagedLocalPaths = [];
    $("fileInput").value = "";
    $("bookTitleInput").value = "";
    renderStaged();
  }

  async function collectDroppedEntries(dataTransfer) {
    const filesOut = [];
    async function walkEntry(entry, prefix = "") {
      if (entry.isFile) {
        const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
        filesOut.push({ file, relPath: prefix ? `${prefix}/${file.name}` : file.name });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        const readBatch = () => new Promise((resolve, reject) => reader.readEntries(resolve, reject));
        let batch = await readBatch();
        while (batch.length > 0) {
          for (const child of batch) {
            await walkEntry(child, prefix ? `${prefix}/${entry.name}` : entry.name);
          }
          batch = await readBatch();
        }
      }
    }

    const items = Array.from(dataTransfer.items || []);
    const entries = items
      .map((i) => (typeof i.webkitGetAsEntry === "function" ? i.webkitGetAsEntry() : null))
      .filter(Boolean);

    if (entries.length > 0) {
      for (const e of entries) await walkEntry(e);
    } else {
      for (const f of Array.from(dataTransfer.files || [])) {
        filesOut.push({ file: f, relPath: f.name });
      }
    }
    return filesOut;
  }

  async function submitJob() {
    const options = readOptionsFromForm();
    if (options.auto_send) {
      const cfg = state.smtp;
      if (!cfg || !cfg.sender_email || !cfg.kindle_email || !cfg.has_auth_code) {
        toast("请先配置 QQ 邮箱授权码与 Kindle 地址，或关闭「自动推送」", "error");
        openSettingsModal();
        return;
      }
    }

    const btn = $("btnStartJob");
    btn.disabled = true;
    const prevText = btn.textContent;
    btn.textContent = "正在创建任务...";

    try {
      let resp;
      const bookTitle = $("bookTitleInput").value.trim();

      if (state.stagedMode === "paths") {
        resp = await api("/api/jobs/from-paths", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            paths: state.stagedLocalPaths,
            book_title: bookTitle || null,
            batch_mode: state.batchMode,
            options,
          }),
        });
      } else {
        const fd = new FormData();
        for (const item of state.stagedUploadFiles) {
          fd.append("files", item.file, item.relPath || item.file.name);
        }
        fd.append("book_title", bookTitle);
        fd.append("batch_mode", state.batchMode);
        fd.append("options_json", JSON.stringify(options));
        resp = await api("/api/jobs/upload", { method: "POST", body: fd });
      }

      clearStaged();
      if (resp.jobs && resp.jobs.length > 0) {
        state.selectedJobId = resp.jobs[0].job_id;
        state.activeTab = "volumes";
        toast(`已创建 ${resp.jobs.length} 个清洗任务`, "ok");
        await refreshJobs();
        switchView("detail");
        ensurePolling();
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.textContent = prevText;
      renderStaged();
    }
  }

  // ---------- Jobs & Detail Rendering ----------
  async function refreshJobs() {
    const data = await api("/api/jobs");
    state.jobs = data.jobs || [];

    if (state.selectedJobId && !state.jobs.some((j) => j.job_id === state.selectedJobId)) {
      state.selectedJobId = state.jobs.length ? state.jobs[0].job_id : null;
      if (!state.selectedJobId) switchView("import");
    }

    renderSidebarJobs();
    if (state.activeView === "detail") {
      renderSelectedJob();
    }

    const anyActive = state.jobs.some((j) =>
      ["queued", "ingesting", "optimizing", "packaging", "sending"].includes(j.status)
    );
    if (!anyActive && state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function ensurePolling() {
    if (state.pollTimer) return;
    state.pollTimer = setInterval(() => {
      refreshJobs().catch(() => {});
    }, 900);
  }

  function renderSidebarJobs() {
    const list = $("jobList");
    $("jobCountBadge").textContent = String(state.jobs.length);
    list.innerHTML = "";

    if (state.jobs.length === 0) {
      list.innerHTML = '<div class="sidebar-empty">暂无处理记录<br/>拖入漫画即可开始</div>';
      return;
    }

    for (const job of state.jobs) {
      const [label, , dotCls] = statusInfo(job.status);
      const isSelected = state.activeView === "detail" && job.job_id === state.selectedJobId;
      const item = document.createElement("button");
      item.type = "button";
      item.className = `job-nav-item ${isSelected ? "active" : ""}`;
      item.onclick = () => {
        state.selectedJobId = job.job_id;
        state.visiblePageCount = 60;
        switchTab("volumes");
        switchView("detail");
      };

      const sidebarCover = (job.pages || []).find((p) => p.included) || (job.pages || [])[0];
      const coverHtml = sidebarCover
        ? `<img src="/api/jobs/${job.job_id}/pages/${encodeURIComponent(sidebarCover.filename)}" loading="lazy" alt="" />`
        : `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>`;

      const subText = job.volumes.length
        ? `${job.report?.final_page_count || 0}页 · ${job.volumes.length}卷 · ${label}`
        : `${label} ${job.progress}%`;

      item.innerHTML = `
        <div class="job-nav-thumb">${coverHtml}</div>
        <div class="job-nav-body">
          <span class="job-nav-title">${escapeHtml(job.book_title)}</span>
          <span class="job-nav-meta">
            <span class="status-dot-sm ${dotCls}"></span>
            <span>${escapeHtml(subText)}</span>
          </span>
        </div>
      `;
      list.appendChild(item);
    }
  }

  function syncDraftForJob(job) {
    if (state.draftJobId !== job.job_id || (!state.draftDirty && state.draftUpdatedAt !== job.updated_at)) {
      state.draftJobId = job.job_id;
      state.draftUpdatedAt = job.updated_at;
      state.draftIncluded = new Set(job.pages.filter((p) => p.included).map((p) => p.page_id));
      state.draftDirty = false;
      $("editBookTitle").value = job.book_title;
      $("editOutputFmt").value = job.options.output_format || "epub";
      $("editReadingDir").value = job.options.reading_direction;
      $("editSplitPolicy").value = policyValueFromOptions(job.options);
    }
  }

  function renderSelectedJob() {
    const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
    if (!job) {
      switchView("import");
      return;
    }

    const [stText, stCls] = statusInfo(job.status);
    $("detailTitle").textContent = job.book_title;
    const badge = $("detailStatusBadge");
    badge.textContent = stText;
    badge.className = `pill ${stCls}`;
    $("detailStageMsg").textContent = job.stage_message || "";

    const thumbBox = $("detailCoverThumb");
    const activeCoverPage = (job.pages || []).find((p) => p.included) || (job.pages || [])[0];
    if (activeCoverPage) {
      const firstUrl = `/api/jobs/${job.job_id}/pages/${encodeURIComponent(activeCoverPage.filename)}`;
      if (thumbBox.dataset.src !== firstUrl) {
        thumbBox.dataset.src = firstUrl;
        thumbBox.innerHTML = `<img src="${firstUrl}" alt="" />`;
      }
    } else {
      thumbBox.dataset.src = "";
      thumbBox.innerHTML =
        '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>';
    }

    const isBusy = ["queued", "ingesting", "optimizing", "packaging", "sending"].includes(job.status);
    $("progressTrack").classList.toggle("hidden", !isBusy);
    if (isBusy) $("progressBar").style.width = `${Math.max(5, job.progress)}%`;

    if (job.error) {
      $("detailErrorBox").classList.remove("hidden");
      $("detailErrorText").textContent = job.error;
    } else {
      $("detailErrorBox").classList.add("hidden");
    }

    const hasResult = job.volumes && job.volumes.length > 0;
    const hasPages = job.pages && job.pages.length > 0;
    const changeCoverBtn = $("btnChangeCover");
    const quickRepackBtn = $("btnQuickRepack");
    changeCoverBtn.classList.toggle("hidden", !hasPages);
    quickRepackBtn.classList.toggle("hidden", !hasPages);
    changeCoverBtn.disabled = isBusy;
    quickRepackBtn.disabled = isBusy;

    const sendAllBtn = $("btnSendAll");
    sendAllBtn.classList.toggle("hidden", !hasResult);
    if (hasResult) {
      sendAllBtn.disabled = job.status === "sending";
      const allSent = job.volumes.every((v) => v.send_status === "sent");
      sendAllBtn.textContent =
        job.status === "sending" ? "正在推送..." : allSent ? "重新推送到 Kindle" : "一键推送到 Kindle";
    }

    const r = job.report || {};
    if (r.final_page_count > 0 || hasResult) {
      $("reportMetrics").classList.remove("hidden");
      $("detailTabsBar").classList.remove("hidden");

      const orig = r.original_total_bytes || 0;
      const out = r.output_total_bytes || r.cleaned_total_bytes || 0;
      $("metricSize").textContent = `${formatBytes(orig)} → ${formatBytes(out)}`;
      if (orig > 0 && out > 0) {
        const diffPct = Math.round(((orig - out) / orig) * 100);
        $("metricRatio").textContent = diffPct >= 0 ? `↓ ${diffPct}%` : `↑ ${Math.abs(diffPct)}%`;
      } else {
        $("metricRatio").textContent = "已瘦身";
      }

      const fmtText = job.options?.output_format === "pdf" ? "PDF" : "EPUB";
      $("metricPages").textContent = `${r.final_page_count} 页 · ${job.volumes.length} 卷 ${fmtText}`;
      const junkCnt = (r.skipped_junk_files || []).length;
      const errCnt = (r.corrupted_files || []).length;
      const warnCnt = (r.warnings || []).length;
      $("metricCleaned").textContent = junkCnt + errCnt > 0 ? `过滤 ${junkCnt} 垃圾 · ${errCnt} 损坏` : "全部健康无损坏";

      $("tabPagesCount").textContent = String(job.pages.length);
      const reportIssues = junkCnt + errCnt + warnCnt;
      const repBadge = $("tabReportCount");
      repBadge.textContent = String(reportIssues);
      repBadge.classList.toggle("hidden", reportIssues === 0);

      renderVolumes(job);
      renderMiniPreview(job);
      renderCleanLog(r);
    } else {
      $("reportMetrics").classList.add("hidden");
      $("detailTabsBar").classList.add("hidden");
      $("volumesList").innerHTML = "";
      $("miniPreviewSection").classList.add("hidden");
    }

    if (job.pages && job.pages.length > 0 && !["queued", "ingesting", "optimizing", "packaging"].includes(job.status)) {
      syncDraftForJob(job);
      renderRepackBanner();
      renderPagesGrid(job);
    }

    switchTab(state.activeTab);
  }

  function renderVolumes(job) {
    const container = $("volumesList");
    container.innerHTML = "";
    for (const vol of job.volumes) {
      const [vLabel, vCls] = volStatusInfo(vol.send_status);
      const row = document.createElement("div");
      row.className = "volume-row";

      const sentText = vol.sent_at ? ` · 推送于 ${vol.sent_at}` : "";
      const left = document.createElement("div");
      left.className = "volume-left";
      const volExt = vol.filename.toLowerCase().endsWith(".pdf") ? "PDF" : "EPUB";
      left.innerHTML = `
        <div class="volume-icon">${volExt}</div>
        <div class="volume-info">
          <span class="volume-name">${escapeHtml(vol.filename)}</span>
          <span class="volume-sub">${vol.page_count} 页 · ${formatBytes(vol.size_bytes)} · 书名「${escapeHtml(vol.title)}」${sentText}</span>
          ${vol.send_error ? `<span class="volume-err">${escapeHtml(vol.send_error)}</span>` : ""}
        </div>
      `;

      const actions = document.createElement("div");
      actions.className = "volume-actions";

      const pill = document.createElement("span");
      pill.className = `pill ${vCls}`;
      pill.textContent = vLabel;

      const revealBtn = document.createElement("button");
      revealBtn.type = "button";
      revealBtn.className = "btn btn-ghost btn-sm";
      revealBtn.textContent = "定位";
      revealBtn.onclick = () => {
        api(`/api/jobs/${job.job_id}/volumes/${vol.volume_index}/reveal`, { method: "POST" }).catch((e) =>
          toast(e.message, "error")
        );
      };

      const sendBtn = document.createElement("button");
      sendBtn.type = "button";
      sendBtn.className = "btn btn-secondary btn-sm";
      sendBtn.disabled = job.status === "sending";
      sendBtn.textContent = vol.send_status === "sent" ? "重发" : "推送";
      sendBtn.onclick = () => sendVolumes(job.job_id, [vol.volume_index]);

      actions.append(pill, revealBtn, sendBtn);
      row.append(left, actions);
      container.appendChild(row);
    }
  }

  function renderMiniPreview(job) {
    const section = $("miniPreviewSection");
    const strip = $("miniPreviewStrip");
    if (!job.pages || job.pages.length === 0) {
      section.classList.add("hidden");
      return;
    }
    section.classList.remove("hidden");
    strip.innerHTML = "";
    const activePages = job.pages.filter((p) => p.included);
    const sample = (activePages.length ? activePages : job.pages).slice(0, 6);
    sample.forEach((p, idx) => {
      const box = document.createElement("div");
      box.className = "mini-thumb";
      box.title = `${idx === 0 ? "书架封面 · " : ""}第 ${p.index} 页 · 点击用 KPW3 边框放大查看`;
      const realIdx = job.pages.findIndex((item) => item.page_id === p.page_id);
      box.onclick = () => openLightbox(realIdx >= 0 ? realIdx : idx);
      box.innerHTML = `${idx === 0 ? '<span class="mini-cover-tag">封面</span>' : ""}<img src="/api/jobs/${job.job_id}/pages/${encodeURIComponent(p.filename)}" loading="lazy" alt="第 ${p.index} 页" />`;
      strip.appendChild(box);
    });
  }

  function renderCleanLog(report) {
    const box = $("cleanLogBox");
    const fmts = Object.entries(report.detected_formats || {})
      .map(([k, v]) => `${k} × ${v}`)
      .join(" · ");
    const blocks = [`<div><strong>识别到的源格式：</strong>${escapeHtml(fmts || "无")}</div>`];

    if ((report.warnings || []).length) {
      blocks.push(`<div style="margin-top:12px"><strong>自动修正与提示（${report.warnings.length}）</strong><ul>${report.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul></div>`);
    }
    if ((report.corrupted_files || []).length) {
      blocks.push(`<div style="margin-top:12px"><strong>跳过损坏或加密文件（${report.corrupted_files.length}）</strong><ul>${report.corrupted_files.map((c) => `<li>${escapeHtml(c)}</li>`).join("")}</ul></div>`);
    }
    if ((report.skipped_junk_files || []).length) {
      const sample = report.skipped_junk_files.slice(0, 40);
      const more = report.skipped_junk_files.length > 40 ? `<li>... 等共 ${report.skipped_junk_files.length} 项</li>` : "";
      blocks.push(`<div style="margin-top:12px"><strong>已自动过滤垃圾文件（${report.skipped_junk_files.length}）</strong><ul>${sample.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}${more}</ul></div>`);
    }
    if (blocks.length === 1) {
      blocks.push('<div style="margin-top:10px">所有输入文件均健康有效，未检测到垃圾或损坏文件。</div>');
    }
    box.innerHTML = blocks.join("");
  }

  function renderRepackBanner() {
    const banner = $("repackBanner");
    if (state.draftDirty) {
      banner.classList.remove("hidden");
      const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
      const total = job ? job.pages.length : 0;
      $("repackHint").textContent = `当前保留 ${state.draftIncluded.size}/${total} 页（设置已变更），需重新生成 EPUB`;
    } else {
      banner.classList.add("hidden");
    }
  }

  function renderPagesGrid(job) {
    const grid = $("pagesGrid");
    grid.innerHTML = "";
    const pages = job.pages;
    const limit = Math.min(pages.length, state.visiblePageCount);
    const firstIncludedPage = pages.find((item) => state.draftIncluded.has(item.page_id));
    const activeCoverId = firstIncludedPage ? firstIncludedPage.page_id : null;

    for (let i = 0; i < limit; i++) {
      const p = pages[i];
      const included = state.draftIncluded.has(p.page_id);
      const isCover = p.page_id === activeCoverId;
      const card = document.createElement("div");
      card.className = `page-card ${included ? "" : "excluded"}`;
      card.title = `${p.source_name}${p.note ? ` (${p.note})` : ""}\n点击切换保留 / 剔除`;
      card.onclick = () => {
        if (state.draftIncluded.has(p.page_id)) {
          if (state.draftIncluded.size <= 1) {
            toast("至少需要保留 1 页漫画", "error");
            return;
          }
          state.draftIncluded.delete(p.page_id);
        } else {
          state.draftIncluded.add(p.page_id);
        }
        state.draftDirty = true;
        renderRepackBanner();
        renderPagesGrid(job);
      };

      const imgUrl = `/api/jobs/${job.job_id}/pages/${encodeURIComponent(p.filename)}`;
      card.innerHTML = `
        ${isCover ? '<span class="page-cover-tag">书架封面</span>' : ""}
        <div class="page-thumb-wrap"><img src="${imgUrl}" loading="lazy" alt="第 ${p.index} 页" /></div>
        <div class="page-foot">
          <span>#${p.index}${p.note ? ` · ${escapeHtml(p.note.slice(0, 5))}` : ""}</span>
          <span>${Math.round(p.size_bytes / 1024)} KB</span>
        </div>
      `;

      if (!isCover) {
        const setCoverBtn = document.createElement("button");
        setCoverBtn.type = "button";
        setCoverBtn.className = "page-set-cover-btn";
        setCoverBtn.textContent = "设为封面";
        setCoverBtn.title = "将此页提到第 1 页并设为 Kindle 书架封面";
        setCoverBtn.onclick = (e) => {
          e.stopPropagation();
          setPageAsCover(job.job_id, p.page_id);
        };
        card.appendChild(setCoverBtn);
      }

      const zoomBtn = document.createElement("button");
      zoomBtn.type = "button";
      zoomBtn.className = "page-zoom-btn";
      zoomBtn.title = "KPW3 大图预览";
      zoomBtn.innerHTML =
        '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>';
      zoomBtn.onclick = (e) => {
        e.stopPropagation();
        openLightbox(i);
      };
      card.appendChild(zoomBtn);
      grid.appendChild(card);
    }

    if (pages.length > limit) {
      $("galleryMoreWrap").classList.remove("hidden");
      $("btnLoadMorePages").textContent = `加载更多（已显示 ${limit}/${pages.length} 页）`;
    } else {
      $("galleryMoreWrap").classList.add("hidden");
    }
  }

  async function setPageAsCover(jobId, pageId) {
    try {
      const sp = parseSplitPolicy($("editSplitPolicy").value);
      await api(`/api/jobs/${jobId}/repack`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          included_page_ids: Array.from(state.draftIncluded),
          book_title: $("editBookTitle").value.trim() || undefined,
          output_format: $("editOutputFmt").value,
          reading_direction: $("editReadingDir").value,
          split_mode: sp.split_mode,
          max_volume_mb: sp.max_volume_mb,
          cover_page_id: pageId,
        }),
      });
      state.draftDirty = false;
      state.draftJobId = null;
      toast("已设为书架封面并重新打包 EPUB", "ok");
      await refreshJobs();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function uploadCustomCover(jobId, file) {
    const btn = $("btnChangeCover");
    btn.disabled = true;
    const prev = btn.textContent;
    btn.textContent = "上传封面中...";
    try {
      const fd = new FormData();
      fd.append("file", file, file.name);
      await api(`/api/jobs/${jobId}/cover`, { method: "POST", body: fd });
      state.draftDirty = false;
      state.draftJobId = null;
      toast("已更换封面并重新打包 EPUB", "ok");
      await refreshJobs();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = prev;
    }
  }

  async function repackCurrentJob() {
    const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
    if (!job) return;
    const btn = $("btnRepack");
    const qBtn = $("btnQuickRepack");
    btn.disabled = true;
    qBtn.disabled = true;
    btn.textContent = "重新打包中...";
    qBtn.textContent = "打包中...";
    try {
      const sp = parseSplitPolicy($("editSplitPolicy").value);
      await api(`/api/jobs/${job.job_id}/repack`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          included_page_ids: Array.from(state.draftIncluded),
          book_title: $("editBookTitle").value.trim() || job.book_title,
          output_format: $("editOutputFmt").value,
          reading_direction: $("editReadingDir").value,
          split_mode: sp.split_mode,
          max_volume_mb: sp.max_volume_mb,
        }),
      });
      state.draftDirty = false;
      state.draftJobId = null;
      toast("已按最新规范重新打包 EPUB", "ok");
      await refreshJobs();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      qBtn.disabled = false;
      btn.textContent = "秒速重新打包 EPUB";
      qBtn.textContent = "重新打包";
    }
  }

  async function sendVolumes(jobId, volumeIndices = null) {
    if (state.draftDirty) {
      toast("你有未保存的删页或书名修改，请先点击「秒速重新打包 EPUB」", "error");
      switchTab("pages");
      return;
    }
    try {
      await api(`/api/jobs/${jobId}/send`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ volume_indices: volumeIndices }),
      });
      toast("正在通过 QQ 邮箱推送到 Kindle...", "ok");
      await refreshJobs();
      ensurePolling();
    } catch (err) {
      toast(err.message, "error");
      if (err.message.includes("请先填写") || err.message.includes("授权码")) {
        openSettingsModal();
      }
    }
  }

  // ---------- Lightbox ----------
  function openLightbox(idx) {
    const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
    if (!job || !job.pages.length) return;
    state.lightboxIdx = Math.max(0, Math.min(job.pages.length - 1, idx));
    renderLightbox();
    $("lightboxModal").classList.remove("hidden");
  }

  function renderLightbox() {
    const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
    if (!job || state.lightboxIdx < 0) return;
    const p = job.pages[state.lightboxIdx];
    const included = state.draftIncluded.has(p.page_id);
    $("lbTitle").textContent = `第 ${p.index} / ${job.pages.length} 页`;
    $("lbMeta").textContent = `${p.width}×${p.height} · ${formatBytes(p.size_bytes)}${p.note ? ` · ${p.note}` : ""}`;
    $("lbImage").src = `/api/jobs/${job.job_id}/pages/${encodeURIComponent(p.filename)}`;
    $("lbToggleInclude").textContent = included ? "剔除此页" : "恢复此页";
    $("lbPrev").disabled = state.lightboxIdx === 0;
    $("lbNext").disabled = state.lightboxIdx >= job.pages.length - 1;
  }

  function closeLightbox() {
    $("lightboxModal").classList.add("hidden");
    state.lightboxIdx = -1;
  }

  // ---------- Settings Modal ----------
  function setProviderUI(provider, applyPreset = true) {
    state.provider = provider;
    document.querySelectorAll("#providerTabs .seg-opt").forEach((b) => {
      b.classList.toggle("active", b.dataset.provider === provider);
    });
    if (applyPreset && state.meta && state.meta.smtp_presets[provider] && provider !== "custom") {
      const p = state.meta.smtp_presets[provider];
      $("cfgSmtpHost").value = p.smtp_host;
      $("cfgSmtpPort").value = p.smtp_port;
      $("cfgUseSsl").checked = p.use_ssl;
    }
  }

  function checkCnWarning() {
    const val = $("cfgKindleEmail").value.trim().toLowerCase();
    $("cnKindleWarn").classList.toggle("hidden", !val.endsWith("@kindle.cn"));
  }

  function openSettingsModal() {
    const cfg = state.smtp || {};
    setProviderUI(cfg.provider || "qq", false);
    $("cfgSenderEmail").value = cfg.sender_email || "";
    $("cfgKindleEmail").value = cfg.kindle_email || "";
    $("cfgAuthCode").value = "";
    $("cfgAuthHint").textContent = cfg.has_auth_code ? `已加密保存 (${cfg.auth_code_hint})` : "尚未设置";
    $("cfgSmtpHost").value = cfg.smtp_host || "smtp.qq.com";
    $("cfgSmtpPort").value = cfg.smtp_port || 465;
    $("cfgInterval").value = cfg.send_interval_sec ?? 6;
    $("cfgUseSsl").checked = cfg.use_ssl !== false;
    $("settingsTestFeedback").classList.add("hidden");
    checkCnWarning();
    $("settingsModal").classList.remove("hidden");
  }

  function closeSettingsModal() {
    $("settingsModal").classList.add("hidden");
  }

  function showSettingsFeedback(msg, ok) {
    const el = $("settingsTestFeedback");
    el.textContent = msg;
    el.className = `inline-alert ${ok ? "alert-ok" : "alert-danger"}`;
  }

  async function saveSettings(silent = false) {
    const payload = {
      provider: state.provider,
      smtp_host: $("cfgSmtpHost").value.trim(),
      smtp_port: parseInt($("cfgSmtpPort").value, 10) || 465,
      use_ssl: $("cfgUseSsl").checked,
      sender_email: $("cfgSenderEmail").value.trim(),
      kindle_email: $("cfgKindleEmail").value.trim(),
      auth_code: $("cfgAuthCode").value.trim() || null,
      send_interval_sec: parseFloat($("cfgInterval").value) || 6,
    };
    const updated = await api("/api/config/smtp", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.smtp = updated;
    $("cfgAuthCode").value = "";
    $("cfgAuthHint").textContent = updated.has_auth_code ? `已加密保存 (${updated.auth_code_hint})` : "尚未设置";
    renderSmtpStatus();
    loadPreflight(false);
    if (!silent) toast("邮箱配置已加密保存到本地", "ok");
    return updated;
  }

  // ---------- Event Wiring ----------
  function bindEvents() {
    $("btnNavImport").addEventListener("click", () => switchView("import"));

    const dropZone = $("dropZone");
    const fileInput = $("fileInput");

    dropZone.addEventListener("click", (e) => {
      if (e.target.closest("button")) return;
      fileInput.click();
    });

    fileInput.addEventListener("change", () => {
      const files = Array.from(fileInput.files || []);
      if (!files.length) return;
      state.stagedMode = "upload";
      state.stagedLocalPaths = [];
      state.stagedUploadFiles = files.map((f) => ({ file: f, relPath: f.webkitRelativePath || f.name }));
      renderStaged();
    });

    ["dragenter", "dragover"].forEach((ev) => {
      dropZone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropZone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      dropZone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropZone.classList.remove("dragover");
      });
    });
    dropZone.addEventListener("drop", async (e) => {
      const collected = await collectDroppedEntries(e.dataTransfer);
      if (!collected.length) return;
      state.stagedMode = "upload";
      state.stagedLocalPaths = [];
      state.stagedUploadFiles = collected;
      renderStaged();
    });

    $("btnPickLocalFiles").addEventListener("click", async () => {
      try {
        const res = await api("/api/dialog/pick-files", { method: "POST" });
        if (res.paths && res.paths.length) {
          state.stagedMode = "paths";
          state.stagedUploadFiles = [];
          state.stagedLocalPaths = res.paths;
          renderStaged();
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btnPickLocalFolder").addEventListener("click", async () => {
      try {
        const res = await api("/api/dialog/pick-folder", { method: "POST" });
        if (res.paths && res.paths.length) {
          state.stagedMode = "paths";
          state.stagedUploadFiles = [];
          state.stagedLocalPaths = res.paths;
          renderStaged();
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btnClearStaged").addEventListener("click", clearStaged);

    // Collapsible advanced preset drawer
    $("btnToggleAdvanced").addEventListener("click", () => {
      const drawer = $("advancedDrawer");
      const open = drawer.classList.toggle("hidden") === false;
      $("advancedToggleText").textContent = open ? "收起参数" : "自定义参数";
      $("advancedChevron").style.transform = open ? "rotate(180deg)" : "";
    });

    document.querySelectorAll("[data-batch]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.batchMode = btn.dataset.batch;
        document.querySelectorAll("[data-batch]").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });

    document.querySelectorAll("[data-fmt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.outputFormat = btn.dataset.fmt;
        document.querySelectorAll("[data-fmt]").forEach((b) => b.classList.toggle("active", b === btn));
        updateStartButtonLabel();
        renderPresetSummary();
      });
    });

    document.querySelectorAll("[data-dir]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.readingDirection = btn.dataset.dir;
        document.querySelectorAll("[data-dir]").forEach((b) => b.classList.toggle("active", b === btn));
        renderPresetSummary();
      });
    });

    ["optDevice", "optSplitPolicy", "optGrayscale", "optAutoCrop", "optEnhance", "optWebtoon", "optSpread"].forEach((id) => {
      $(id).addEventListener("change", () => {
        if (id === "optDevice") {
          const prof = state.meta?.device_profiles?.find((p) => p.id === $("optDevice").value);
          if (prof) $("optGrayscale").checked = prof.grayscale_default;
        }
        renderPresetSummary();
      });
    });

    $("optQuality").addEventListener("input", () => {
      $("optQualityVal").textContent = $("optQuality").value;
    });
    $("optAutoSend").addEventListener("change", updateStartButtonLabel);
    $("btnStartJob").addEventListener("click", submitJob);

    // Detail Tabs
    document.querySelectorAll("#detailTabsBar .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    $("btnGoToGallery").addEventListener("click", () => switchTab("pages"));

    // Dock & Header Actions
    $("preflightPill").addEventListener("click", openPreflightModal);
    $("btnBannerPreflight").addEventListener("click", openPreflightModal);
    $("btnClosePreflight").addEventListener("click", closePreflightModal);
    $("btnPreflightDone").addEventListener("click", closePreflightModal);
    $("btnRerunPreflight").addEventListener("click", () => loadPreflight(true));
    $("preflightModal").addEventListener("click", (e) => {
      if (e.target === $("preflightModal")) closePreflightModal();
    });

    $("btnOpenSettings").addEventListener("click", openSettingsModal);
    $("smtpStatusPill").addEventListener("click", openSettingsModal);
    $("btnErrorOpenSettings").addEventListener("click", openSettingsModal);
    $("btnCloseSettings").addEventListener("click", closeSettingsModal);
    $("settingsModal").addEventListener("click", (e) => {
      if (e.target === $("settingsModal")) closeSettingsModal();
    });

    $("btnOpenOutputRoot").addEventListener("click", () => {
      api("/api/open-output-root", { method: "POST" }).catch((e) => toast(e.message, "error"));
    });
    $("btnOpenSendToKindle").addEventListener("click", () => {
      api("/api/open-sendtokindle", { method: "POST" }).catch((e) => toast(e.message, "error"));
    });
    $("btnOpenJobFolder").addEventListener("click", () => {
      if (!state.selectedJobId) return;
      api(`/api/jobs/${state.selectedJobId}/open-output`, { method: "POST" }).catch((e) => toast(e.message, "error"));
    });
    $("btnDeleteJob").addEventListener("click", async () => {
      if (!state.selectedJobId) return;
      if (!confirm("确定删除此任务及其生成的 EPUB 文件吗？")) return;
      try {
        await api(`/api/jobs/${state.selectedJobId}`, { method: "DELETE" });
        state.selectedJobId = null;
        state.draftJobId = null;
        toast("已删除任务");
        await refreshJobs();
        if (!state.jobs.length) switchView("import");
        else {
          state.selectedJobId = state.jobs[0].job_id;
          renderSelectedJob();
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btnSendAll").addEventListener("click", () => {
      if (state.selectedJobId) sendVolumes(state.selectedJobId, null);
    });

    $("btnSelectAllPages").addEventListener("click", () => {
      const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
      if (!job) return;
      state.draftIncluded = new Set(job.pages.map((p) => p.page_id));
      state.draftDirty = true;
      renderRepackBanner();
      renderPagesGrid(job);
    });

    ["editBookTitle", "editOutputFmt", "editReadingDir", "editSplitPolicy"].forEach((id) => {
      $(id).addEventListener("change", () => {
        state.draftDirty = true;
        renderRepackBanner();
      });
      $(id).addEventListener("input", () => {
        state.draftDirty = true;
        renderRepackBanner();
      });
    });

    $("btnRepack").addEventListener("click", repackCurrentJob);
    $("btnQuickRepack").addEventListener("click", repackCurrentJob);
    $("btnChangeCover").addEventListener("click", () => {
      if (!state.selectedJobId) return;
      $("coverFileInput").value = "";
      $("coverFileInput").click();
    });
    $("coverFileInput").addEventListener("change", () => {
      const f = $("coverFileInput").files?.[0];
      if (f && state.selectedJobId) {
        uploadCustomCover(state.selectedJobId, f);
      }
    });
    $("btnLoadMorePages").addEventListener("click", () => {
      state.visiblePageCount += 80;
      const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
      if (job) renderPagesGrid(job);
    });

    // Settings Controls
    document.querySelectorAll("#providerTabs .seg-opt").forEach((btn) => {
      btn.addEventListener("click", () => setProviderUI(btn.dataset.provider, true));
    });
    $("cfgKindleEmail").addEventListener("input", checkCnWarning);

    $("btnSaveSettings").addEventListener("click", async () => {
      try {
        await saveSettings(false);
        closeSettingsModal();
      } catch (err) {
        showSettingsFeedback(err.message, false);
      }
    });

    $("btnTestSmtp").addEventListener("click", async () => {
      const btn = $("btnTestSmtp");
      btn.disabled = true;
      btn.textContent = "测试中...";
      try {
        await saveSettings(true);
        const res = await api("/api/config/smtp/test", { method: "POST" });
        showSettingsFeedback(res.message, true);
      } catch (err) {
        showSettingsFeedback(err.message, false);
      } finally {
        btn.disabled = false;
        btn.textContent = "测试登录";
      }
    });

    $("btnTestDelivery").addEventListener("click", async () => {
      const btn = $("btnTestDelivery");
      btn.disabled = true;
      btn.textContent = "发送中...";
      try {
        await saveSettings(true);
        const res = await api("/api/config/smtp/test-delivery", { method: "POST" });
        showSettingsFeedback(res.message, true);
        toast("测试电子书已发出，请留意 KPW3 Wi-Fi 同步", "ok");
      } catch (err) {
        showSettingsFeedback(err.message, false);
      } finally {
        btn.disabled = false;
        btn.textContent = "发 1 页测试书";
      }
    });

    // Lightbox
    $("lbClose").addEventListener("click", closeLightbox);
    $("lightboxModal").addEventListener("click", (e) => {
      if (e.target === $("lightboxModal")) closeLightbox();
    });
    $("lbPrev").addEventListener("click", () => {
      if (state.lightboxIdx > 0) {
        state.lightboxIdx--;
        renderLightbox();
      }
    });
    $("lbNext").addEventListener("click", () => {
      const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
      if (job && state.lightboxIdx < job.pages.length - 1) {
        state.lightboxIdx++;
        renderLightbox();
      }
    });
    $("lbToggleInclude").addEventListener("click", () => {
      const job = state.jobs.find((j) => j.job_id === state.selectedJobId);
      if (!job || state.lightboxIdx < 0) return;
      const p = job.pages[state.lightboxIdx];
      if (state.draftIncluded.has(p.page_id)) {
        if (state.draftIncluded.size <= 1) {
          toast("至少保留 1 页", "error");
          return;
        }
        state.draftIncluded.delete(p.page_id);
      } else {
        state.draftIncluded.add(p.page_id);
      }
      state.draftDirty = true;
      renderLightbox();
      renderRepackBanner();
      renderPagesGrid(job);
    });

    document.addEventListener("keydown", (e) => {
      if (state.lightboxIdx >= 0) {
        if (e.key === "Escape") closeLightbox();
        else if (e.key === "ArrowLeft") $("lbPrev").click();
        else if (e.key === "ArrowRight") $("lbNext").click();
      } else if (e.key === "Escape") {
        if (!$("preflightModal").classList.contains("hidden")) closePreflightModal();
        else if (!$("settingsModal").classList.contains("hidden")) closeSettingsModal();
      }
    });
  }

  async function boot() {
    bindEvents();
    try {
      await loadMeta();
      loadPreflight(false);
      await refreshJobs();
      const anyActive = state.jobs.some((j) =>
        ["queued", "ingesting", "optimizing", "packaging", "sending"].includes(j.status)
      );
      if (anyActive) ensurePolling();
    } catch (err) {
      toast(`初始化失败：${err.message}`, "error");
    }
  }

  boot();
})();
