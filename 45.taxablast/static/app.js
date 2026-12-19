/* TaxaBLAST front-end — no build step, no external dependencies. */
(function () {
  "use strict";

  const API = "api/";
  const STORE_KEY = "taxablast.jobs.v1";
  const ACTIVE = new Set(["queued", "running"]);
  const STATUS_TEXT = {
    queued: "排队中", running: "运行中", complete: "完成", error: "失败",
    HITS: "有命中", NO_HITS: "无命中"
  };
  const TASK_TEXT = {
    "blastn": "blastn", "megablast": "megablast", "dc-megablast": "dc-megablast",
    "blastp": "blastp", "blastx": "blastx"
  };
  const RANKS = ["realm", "subrealm", "kingdom", "subkingdom", "phylum", "subphylum",
    "class", "subclass", "order", "suborder", "family", "subfamily",
    "genus", "subgenus", "species"];

  const state = { files: [], jobs: new Map(), polling: false };

  const $ = (sel) => document.querySelector(sel);

  function t(en, zh) {
    try {
      if (window.PVDB_i18n && typeof window.PVDB_i18n.t === "function") {
        return window.PVDB_i18n.t(en, zh);
      }
    } catch (_) {}
    try {
      return (localStorage.getItem("pvdb_lang") || "en") === "zh" ? zh : en;
    } catch (_) {
      return en;
    }
  }

  function h(tag, props, ...children) {
    const node = document.createElement(tag);
    if (props) {
      for (const [key, value] of Object.entries(props)) {
        if (value === null || value === undefined || value === false) continue;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else if (key === "html") node.innerHTML = value;
        else if (key.startsWith("on") && typeof value === "function") {
          node.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (key === "dataset") {
          for (const [k, v] of Object.entries(value)) node.dataset[k] = v;
        } else {
          node.setAttribute(key, value === true ? "" : String(value));
        }
      }
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(typeof child === "string" || typeof child === "number"
        ? document.createTextNode(String(child)) : child);
    }
    return node;
  }

  function fmtBytes(n) {
    if (!Number.isFinite(n)) return "-";
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / 1024 / 1024).toFixed(1) + " MB";
  }

  function fmtEvalue(v) {
    if (v === 0 || v === "0") return "0";
    const n = Number(v);
    if (!Number.isFinite(n)) return String(v ?? "-");
    if (n < 1e-4 || n >= 1e4) return n.toExponential(1);
    return String(Number(n.toPrecision(3)));
  }

  function fmtDate(ts) {
    if (!ts) return "-";
    return new Date(ts * 1000).toLocaleString("zh-CN", { hour12: false });
  }

  function fmtDay(ts) {
    if (!ts) return "-";
    return new Date(ts * 1000).toLocaleDateString("zh-CN");
  }

  function fmtDuration(seconds) {
    if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) {
      return "-";
    }
    const total = Math.max(0, Math.round(Number(seconds)));
    if (total < 60) return total + " 秒";
    const m = Math.floor(total / 60), s = total % 60;
    if (m < 60) return m + " 分 " + s + " 秒";
    return Math.floor(m / 60) + " 小时 " + (m % 60) + " 分";
  }

  function jobIdFromUrl() {
    try {
      const id = new URL(location.href).searchParams.get("job");
      return id && /^[0-9a-f]{8,64}$/i.test(id) ? id : null;
    } catch (_) {
      return null;
    }
  }

  function jobUrl(id) {
    const u = new URL(location.href);
    u.searchParams.delete("embed");  // shared links open the normal page
    u.searchParams.set("job", id);
    return u.toString();
  }

  function setUrlJob(id) {
    try {
      const u = new URL(location.href);
      if (id) u.searchParams.set("job", id);
      else u.searchParams.delete("job");
      history.replaceState(null, "", u.toString());
    } catch (_) {}
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "readonly");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch (_) {
      return false;
    }
  }

  function highlightJob(id) {
    const card = document.querySelector('.job[data-id="' + id + '"]');
    if (!card) return;
    card.classList.add("highlight");
    card.scrollIntoView({ block: "center", behavior: "smooth" });
    setTimeout(() => card.classList.remove("highlight"), 2500);
  }

  function lineageList(lineage) {
    if (!lineage) return [];
    return RANKS.filter((r) => lineage[r]).map((r) => lineage[r]);
  }

  function loadJobIds() {
    try {
      const arr = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
      return Array.isArray(arr) ? arr.filter((x) => x && x.id) : [];
    } catch (_) {
      return [];
    }
  }

  function saveJobIds() {
    const arr = Array.from(state.jobs.values())
      .sort((a, b) => (b.created || 0) - (a.created || 0))
      .slice(0, 50)
      .map((j) => ({ id: j.id, created: j.created }));
    try { localStorage.setItem(STORE_KEY, JSON.stringify(arr)); } catch (_) {}
  }

  async function jsonFetch(url, options) {
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, options));
    let body = null;
    try { body = await res.json(); } catch (_) {}
    if (!res.ok) {
      const msg = (body && body.error) || (res.status === 413
        ? "文件超过服务器上传上限" : "请求失败（HTTP " + res.status + "）");
      throw new Error(msg);
    }
    return body;
  }

  // ---------------------------------------------------------------- 健康状态
  async function checkHealth() {
    const box = $("#health");
    try {
      const info = await jsonFetch(API + "health");
      if (!info.ready) {
        box.hidden = false;
        box.className = "health bad";
        box.textContent = info.backend === "ictv"
          ? "ICTV 公共服务暂时不可用，无法提交任务。"
          : "TaxaBLAST 镜像尚未就绪（" + info.image + "），暂时无法提交任务。";
      } else if (info.disk_free_gb < 2) {
        box.hidden = false;
        box.className = "health warn";
        box.textContent = "服务器磁盘剩余 " + info.disk_free_gb + " GB，低于安全阈值，可能拒绝新任务。";
      } else {
        box.hidden = true;
      }
    } catch (err) {
      box.hidden = false;
      box.className = "health bad";
      box.textContent = "服务健康检查失败：" + err.message;
    }
  }

  // ---------------------------------------------------------------- 文件选择
  function addFiles(list) {
    const errBox = $("#form-error");
    errBox.textContent = "";
    const existing = new Set(state.files.map((f) => f.name + ":" + f.size));
    for (const file of Array.from(list || [])) {
      const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
      if (![".fa", ".fasta", ".fna", ".fas", ".seq", ".txt", ".faa"].includes(ext)) {
        errBox.textContent = file.name + "：不支持的文件类型";
        continue;
      }
      const key = file.name + ":" + file.size;
      if (existing.has(key)) continue;
      existing.add(key);
      state.files.push(file);
    }
    renderFileList();
  }

  function removeFile(index) {
    state.files.splice(index, 1);
    renderFileList();
  }

  function renderFileList() {
    const list = $("#file-list");
    list.textContent = "";
    let total = 0;
    state.files.forEach((file, index) => {
      total += file.size;
      list.appendChild(h("li", { class: "file-item" },
        h("span", { class: "file-name", text: file.name }),
        h("span", { class: "file-size", text: fmtBytes(file.size) }),
        h("button", {
          class: "icon-btn", type: "button", title: "移除",
          "aria-label": "移除 " + file.name,
          onclick: () => removeFile(index)
        }, "×")
      ));
    });
    if (state.files.length) {
      const over = total > window.TAXABLAST.maxBytes;
      const nFiles = state.files.length;
      const totalText = t(
        nFiles + (nFiles === 1 ? " file" : " files") + " · " + fmtBytes(total)
          + (over ? " · over " + fmtBytes(window.TAXABLAST.maxBytes) + " limit" : ""),
        "共 " + nFiles + " 个文件 · " + fmtBytes(total)
          + (over ? " · 超过 " + fmtBytes(window.TAXABLAST.maxBytes) + " 上限" : "")
      );
      list.appendChild(h("li", { class: "file-total" + (over ? " over" : "") }, totalText));
    }
    $("#submit-btn").disabled = state.files.length === 0;
  }

  // ---------------------------------------------------------------- 任务提交
  async function submitJob(event) {
    event.preventDefault();
    const btn = $("#submit-btn");
    const errBox = $("#form-error");
    errBox.textContent = "";
    if (!state.files.length) return;

    const total = state.files.reduce((sum, f) => sum + f.size, 0);
    if (total > window.TAXABLAST.maxBytes) {
      errBox.textContent = "文件总大小超过上限（" + fmtBytes(window.TAXABLAST.maxBytes) + "）";
      return;
    }

    const data = new FormData();
    state.files.forEach((file) => data.append("files", file, file.name));
    data.append("task", $("#task").value);
    data.append("max_target_seqs", $("#max-target").value);
    data.append("max_hsps", $("#max-hsps").value);
    const nameInput = $("#job-name");
    if (nameInput && nameInput.value.trim()) data.append("name", nameInput.value.trim());

    btn.disabled = true;
    btn.textContent = "提交中…";
    try {
      const body = await jsonFetch(API + "jobs", { method: "POST", body: data });
      const job = body.job;
      state.jobs.set(job.id, job);
      state.files = [];
      if (nameInput) nameInput.value = "";
      renderFileList();
      saveJobIds();
      setUrlJob(job.id);
      renderJobs();
      highlightJob(job.id);
      schedulePoll(600);
    } catch (err) {
      errBox.textContent = err.message;
    } finally {
      btn.disabled = state.files.length === 0;
      btn.textContent = "开始比对";
    }
  }

  // ---------------------------------------------------------------- 任务渲染
  function jobStatusBadge(status) {
    const cls = status === "complete" ? "ok" : status === "error" ? "bad"
      : status === "running" ? "run" : "wait";
    return h("span", { class: "badge " + cls, text: STATUS_TEXT[status] || status });
  }

  function renderJobs() {
    const container = $("#jobs");
    container.textContent = "";
    const jobs = Array.from(state.jobs.values())
      .sort((a, b) => (b.created || 0) - (a.created || 0));
    $("#empty-state").hidden = jobs.length > 0;
    for (const job of jobs) container.appendChild(renderJob(job));
  }

  function renderJob(job) {
    const card = h("article", { class: "job", dataset: { id: job.id } });
    const copyBtn = h("button", { class: "btn ghost small", type: "button", text: "复制链接" });
    copyBtn.addEventListener("click", async () => {
      const ok = await copyText(jobUrl(job.id));
      copyBtn.textContent = ok ? "已复制" : "复制失败";
      setTimeout(() => { copyBtn.textContent = "复制链接"; }, 1600);
    });

    const head = h("div", { class: "job-head" },
      jobStatusBadge(job.status),
      h("span", { class: "job-name", title: job.name || "", text: job.name || "(unnamed)" }),
      h("span", { class: "job-task", text: job.task }),
      h("span", { class: "spacer" }),
      copyBtn
    );
    if (job.status === "complete") {
      head.appendChild(h("a", {
        class: "btn ghost small", href: API + "jobs/" + job.id + "/result.json"
      }, "JSON"));
      head.appendChild(h("a", {
        class: "btn ghost small", href: API + "jobs/" + job.id + "/result.tsv"
      }, "TSV"));
      head.appendChild(h("a", {
        class: "btn ghost small", href: API + "jobs/" + job.id + "/result.csv"
      }, "CSV"));
      head.appendChild(h("a", {
        class: "btn ghost small", href: API + "jobs/" + job.id + "/summary.svg"
      }, "SVG"));
      head.appendChild(h("a", {
        class: "btn ghost small", href: API + "jobs/" + job.id + "/download.zip"
      }, "ZIP"));
    }
    card.appendChild(head);

    const names = (job.input_names || []).map((x) => x.name || x).join("、");
    const meta = h("div", { class: "job-meta" },
      h("span", { text: names || "—" }),
      h("span", { text: job.sequence_count + " 条序列" }),
      h("span", { text: "用时 " + fmtDuration(job.duration) }),
      h("span", { text: "保留至 " + fmtDay(job.expires_at) }),
      job.message ? h("span", { class: "job-msg", text: job.message }) : null
    );
    card.appendChild(meta);

    const detail = h("div", { class: "job-detail" },
      h("span", { class: "mono", title: "Job UID", text: "UID " + job.id }),
      h("span", { text: "提交 " + fmtDate(job.created) }),
      h("span", { text: "引擎 " + (job.backend === "local" ? "本地容器镜像" : "ICTV 公共服务") })
    );
    if (job.summary && (job.summary.database_title || job.summary.program_name)) {
      detail.appendChild(h("span", {
        text: "数据库 " + (job.summary.database_title || "-")
          + " · 程序 " + (job.summary.program_name || "-")
      }));
    }
    card.appendChild(detail);

    if (ACTIVE.has(job.status)) {
      card.appendChild(h("div", { class: "progress" }, h("div", { class: "bar" })));
    }

    if (job.status === "complete" && job.summary) {
      card.appendChild(renderSummary(job));
    }
    if (job.status === "error" && job.message) {
      card.appendChild(h("pre", { class: "error-box", text: job.message }));
    }
    return card;
  }

  function renderSummary(job) {
    const wrap = h("div", { class: "summary" });
    for (const file of job.summary.files || []) {
      const fileBox = h("section", { class: "result-file" },
        h("h3", null, file.filename || "(unnamed)", " ",
          h("span", { class: "muted", text: (file.sequences || []).length + " 条" }))
      );
      if (file.errors && file.errors.length) {
        fileBox.appendChild(h("div", { class: "error-box", text: file.errors.join("\n") }));
      }
      for (const seq of file.sequences || []) {
        fileBox.appendChild(renderSequence(job, file, seq));
      }
      wrap.appendChild(fileBox);
    }
    return wrap;
  }

  function renderSequence(job, file, seq) {
    const box = h("div", { class: "seq" });
    const top = seq.top_hit;
    const lineage = top ? lineageList(top.lineage) : [];
    const species = top && top.lineage ? top.lineage.species : null;

    const head = h("div", { class: "seq-head" },
      h("code", { class: "seq-id", text: seq.qseqid || "(no id)" }),
      h("span", { class: "muted", text: (seq.length || 0) + " nt/aa" }),
      h("span", {
        class: "badge " + (seq.status === "HITS" ? "ok" : "wait"),
        text: STATUS_TEXT[seq.status] || seq.status || "-"
      }),
      h("span", { class: "muted", text: (seq.hit_count || 0) + " 条命中" })
    );
    box.appendChild(head);

    if (top) {
      box.appendChild(h("div", { class: "top-hit" },
        h("strong", { text: species || top.sseqid || "-" }),
        h("span", { class: "muted", text: top.sseqid || "" }),
        h("span", { class: "metric", text: "一致性 " + Number(top.pident).toFixed(1) + "%" }),
        h("span", { class: "metric", text: "E=" + fmtEvalue(top.evalue) }),
        h("span", { class: "metric", text: "bitscore " + Number(top.bitscore).toFixed(0) })
      ));
      if (lineage.length) {
        box.appendChild(h("div", { class: "lineage", title: lineage.join(" > ") },
          lineage.join(" › ")));
      }
    } else if (seq.errors && seq.errors.length) {
      box.appendChild(h("div", { class: "error-box", text: seq.errors.join("\n") }));
    }

    const detail = h("div", { class: "hits", hidden: true });
    const toggle = h("button", {
      class: "btn ghost small", type: "button", text: "查看全部命中",
      onclick: async () => {
        if (!detail.hidden) { detail.hidden = true; toggle.textContent = "查看全部命中"; return; }
        if (!detail.dataset.loaded) {
          toggle.disabled = true;
          toggle.textContent = "加载中…";
          try {
            const res = await fetch(API + "jobs/" + job.id + "/result.json",
              { credentials: "same-origin" });
            if (!res.ok) throw new Error("HTTP " + res.status);
            const full = await res.json();
            const seqFull = findSequence(full, file.filename, seq.qseqid);
            renderHits(detail, seqFull ? seqFull.hits : [], seq.length, job.id);
            detail.dataset.loaded = "1";
          } catch (err) {
            detail.textContent = "加载失败：" + err.message;
            detail.className = "hits error-box";
          } finally {
            toggle.disabled = false;
            toggle.textContent = "收起命中";
          }
        } else {
          toggle.textContent = "收起命中";
        }
        detail.hidden = false;
      }
    });
    box.appendChild(toggle);
    box.appendChild(detail);
    return box;
  }

  function findSequence(result, filename, qseqid) {
    for (const file of result.files || []) {
      if (file.filename !== filename) continue;
      for (const seq of file.sequences || []) if (seq.qseqid === qseqid) return seq;
    }
    return null;
  }

  function renderHits(container, hits, queryLength, jobId) {
    container.textContent = "";
    if (!hits || !hits.length) {
      container.appendChild(h("div", { class: "muted", text: "没有命中。" }));
      return;
    }
    const table = h("table", { class: "hits-table" },
      h("thead", null, h("tr", null,
        ["参考序列", "物种 / 谱系", "一致性", "覆盖", "E 值", "bitscore", ""]
          .map((t) => h("th", { text: t })))
      )
    );
    const tbody = h("tbody");
    for (const hit of hits) {
      const meta = hit.sseq_ictv || {};
      const lin = meta.lineage || {};
      const line = lineageList(lin);
      const cov = queryLength && hit.qstart && hit.qend
        ? Math.min(100, ((hit.qend - hit.qstart + 1) / queryLength) * 100) : null;
      const csv = basename(hit.blast_csv);
      const html = basename(hit.blast_html);
      tbody.appendChild(h("tr", null,
        h("td", null, h("code", { text: hit.sseqid || "-" })),
        h("td", null,
          h("div", { text: lin.species || "-" }),
          h("div", { class: "muted small", text: line.join(" › ") })),
        h("td", { text: Number(hit.pident).toFixed(1) + "%" }),
        h("td", { text: cov === null ? "-" : cov.toFixed(0) + "%" }),
        h("td", { text: "E=" + fmtEvalue(hit.evalue) }),
        h("td", { text: Number(hit.bitscore).toFixed(0) }),
        h("td", { class: "nowrap" },
          csv ? h("a", { class: "link", href: fileUrl(jobId, csv), text: "CSV" }) : null,
          csv && html ? " · " : null,
          html ? h("a", { class: "link", href: fileUrl(jobId, html), text: "HTML" }) : null)
      ));
    }
    table.appendChild(tbody);
    container.appendChild(table);
  }

  function basename(path) {
    if (!path) return "";
    return String(path).split(/[\\/]/).pop();
  }

  function fileUrl(jobId, name) {
    return jobId ? API + "jobs/" + jobId + "/files/" + encodeURIComponent(name) : "#";
  }

  // ---------------------------------------------------------------- 轮询
  async function pollOnce() {
    if (state.polling) return;
    const active = Array.from(state.jobs.values()).filter((j) => ACTIVE.has(j.status));
    if (!active.length) return;
    state.polling = true;
    try {
      for (const job of active) {
        try {
          const body = await jsonFetch(API + "jobs/" + job.id);
          const updated = body.job;
          updated.summary = body.summary || null;
          state.jobs.set(job.id, updated);
          const card = document.querySelector('.job[data-id="' + job.id + '"]');
          if (card) card.replaceWith(renderJob(updated));
        } catch (err) {
          if (/\b404\b/.test(err.message)) {
            state.jobs.delete(job.id);
            saveJobIds();
            const card = document.querySelector('.job[data-id="' + job.id + '"]');
            if (card) card.remove();
          }
        }
      }
      $("#empty-state").hidden = state.jobs.size > 0;
    } finally {
      state.polling = false;
    }
    if (Array.from(state.jobs.values()).some((j) => ACTIVE.has(j.status))) {
      setTimeout(pollOnce, 1500);
    }
  }

  function schedulePoll(delay) {
    setTimeout(pollOnce, delay || 1500);
  }

  // ---------------------------------------------------------------- 启动
  async function restoreJobs() {
    const saved = loadJobIds();
    const urlId = jobIdFromUrl();
    const ids = saved.map((item) => item.id);
    if (urlId && !ids.includes(urlId)) ids.unshift(urlId);
    let urlMissing = false;
    for (const id of ids) {
      try {
        const body = await jsonFetch(API + "jobs/" + id);
        const job = body.job;
        job.summary = body.summary || null;
        state.jobs.set(job.id, job);
      } catch (_) {
        if (id === urlId) urlMissing = true;
      }
    }
    saveJobIds();
    renderJobs();
    if (urlId) highlightJob(urlId);
    if (urlMissing) {
      $("#empty-state").hidden = true;
      $("#jobs").appendChild(h("div", { class: "error-box" },
        "没有找到任务 " + urlId + "（不存在、已超过 " + window.TAXABLAST.retentionDays
        + " 天保留期，或链接不完整）。"));
    }
    if (Array.from(state.jobs.values()).some((j) => ACTIVE.has(j.status))) schedulePoll(500);
  }

  function bind() {
    const dropzone = $("#dropzone");
    const input = $("#file-input");
    dropzone.addEventListener("click", () => input.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); }
    });
    input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });

    ["dragenter", "dragover"].forEach((ev) => dropzone.addEventListener(ev, (e) => {
      e.preventDefault(); dropzone.classList.add("over");
    }));
    ["dragleave", "drop"].forEach((ev) => dropzone.addEventListener(ev, (e) => {
      e.preventDefault(); dropzone.classList.remove("over");
    }));
    dropzone.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files) addFiles(e.dataTransfer.files);
    });

    $("#job-form").addEventListener("submit", submitJob);
    $("#clear-btn").addEventListener("click", () => {
      if (!confirm("只清除本机记录，服务器上的结果仍保留 " + window.TAXABLAST.retentionDays
        + " 天（任务链接仍可打开）。继续？")) return;
      state.jobs.clear();
      localStorage.removeItem(STORE_KEY);
      setUrlJob(null);
      renderJobs();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bind();
    renderFileList();
    checkHealth();
    restoreJobs();
    setInterval(checkHealth, 60000);
  });
})();
