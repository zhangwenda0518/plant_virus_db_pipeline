/* PVDP — /analyze/ four-step workbench.
 * Vanilla JS, no build step, no external dependencies.
 * Loads tool metadata from /data/analysis_tools.json at runtime.
 */
(function () {
  "use strict";

  var SCHEMA_URL = "/data/analysis_tools.json";
  var EXAMPLE_URL = "/examples/input/tmv_NC_001367.1.fasta";
  var PUBLIC_EXAMPLES = {
    end_to_end: {
      id: "end_to_end",
      base: "/examples/output/end_to_end/",
      recordUrl: "/examples/",
      inputUrl: EXAMPLE_URL,
      titleEn: "Saved public example — TMV end_to_end",
      titleZh: "公开存档示例 — 烟草花叶病毒 end_to_end"
    }
  };
  var POLL_MS = 2500;
  var MAX_BYTES = 2 * 1024 * 1024;
  var RESULT_TIMEOUT_MS = 30 * 60 * 1000;
  var ACTIVE_JOB_KEY = "pvdb_analyze_active_job_v1";
  var ACTIVE_JOB_TTL_MS = 24 * 60 * 60 * 1000;
  var FALLBACK_FASTA_SEQ = "ATGGCTTACGGCATCGATCGTAGCTAGCTAGCATCGATCGATCGTAGCTAGCTAGC";
  var FALLBACK_FASTA = ">example\n" + FALLBACK_FASTA_SEQ.repeat(5).match(/.{1,70}/g).join("\n");

  var KNOWN_BLOCKS = [
    "classification", "annotation", "host_vector", "symptoms", "quarantine",
    "primers", "identity", "phylogeny", "evidence"
  ];
  var BLOCK_TITLES = {
    classification: ["Classification", "分类"],
    annotation: ["Annotation", "注释"],
    host_vector: ["Host & vector", "宿主与媒介"],
    symptoms: ["Symptoms", "症状"],
    quarantine: ["Quarantine", "检疫"],
    primers: ["Primers", "引物"],
    identity: ["Identity", "同一性"],
    phylogeny: ["Phylogeny", "系统发育"],
    evidence: ["Evidence", "证据"]
  };
  var KIND_ORDER = ["workflow", "server", "browser"];
  var KIND_LABELS = {
    workflow: ["Workflow", "工作流"],
    server: ["Server job", "服务器任务"],
    browser: ["Browser-local", "浏览器本地"]
  };

  var state = {
    schema: null,
    tools: [],
    selectedId: null,
    valuesByTool: {},
    validation: { ok: false, empty: true, error: "", records: [], totalNt: 0, warnings: [] },
    loading: false,
    touched: false,
    proteinInput: false,
    jobId: null,
    resultTimer: null,
    resultStartedAt: 0,
    resultErrors: 0,
    resultStatus: "",
    resultGeneration: 0,
    exampleId: null
  };

  function $(sel) { return document.querySelector(sel); }
  function $$(sel) { return Array.prototype.slice.call(document.querySelectorAll(sel)); }

  function isZh() {
    try {
      if (window.PVDB_i18n && typeof window.PVDB_i18n.lang === "function") {
        return String(window.PVDB_i18n.lang()).toLowerCase().indexOf("zh") === 0;
      }
    } catch (_) {}
    try {
      return String(localStorage.getItem("pvdb_lang") || "en").toLowerCase() === "zh";
    } catch (_) {}
    return false;
  }

  function t(en, zh) {
    try {
      if (window.PVDB_i18n && typeof window.PVDB_i18n.t === "function") {
        var val = window.PVDB_i18n.t(en, zh);
        if (val !== undefined && val !== null && val !== "") return val;
      }
    } catch (_) {}
    return isZh() ? (zh || en) : en;
  }

  function pickText(en, zh) {
    return isZh() && zh ? zh : en;
  }

  function toolDisplayName(tool) {
    if (!tool) return "";
    return (isZh() && tool.name_zh) ? tool.name_zh : (tool.name || tool.id);
  }

  function h(tag, props) {
    var node = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (key) {
        var value = props[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else if (key === "dataset") {
          Object.keys(value).forEach(function (k) { node.dataset[k] = value[k]; });
        } else if (key === "style" && typeof value === "object") {
          Object.keys(value).forEach(function (k) { node.style[k] = value[k]; });
        } else if (key.slice(0, 2) === "on" && typeof value === "function") {
          node.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (typeof value === "boolean" && (key === "disabled" || key === "checked" || key === "selected" || key === "hidden" || key === "readOnly")) {
          node[key] = value;
        } else {
          node.setAttribute(key, value);
        }
      });
    }
    for (var i = 2; i < arguments.length; i++) appendChildren(node, arguments[i]);
    return node;
  }

  function appendChildren(node, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) {
      child.forEach(function (c) { appendChildren(node, c); });
      return;
    }
    if (child.nodeType) {
      node.appendChild(child);
    } else {
      node.appendChild(document.createTextNode(String(child)));
    }
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function showErrorBox(box, message, linkHref, linkLabel) {
    if (!box) return;
    clear(box);
    box.hidden = false;
    if (message) box.appendChild(document.createTextNode(String(message) + " "));
    if (linkHref) {
      var a = h("a", { href: linkHref, text: linkLabel || linkHref });
      box.appendChild(a);
    }
  }

  function hideBox(box) {
    if (!box) return;
    box.hidden = true;
    clear(box);
  }

  function getPath(obj, path) {
    if (!path) return obj;
    return String(path).split(".").reduce(function (acc, part) {
      if (acc === null || acc === undefined) return undefined;
      return acc[part];
    }, obj);
  }

  function validJobId(id) {
    return /^[A-Za-z0-9._-]{4,128}$/.test(String(id || ""));
  }

  function epochSeconds(value) {
    if (typeof value === "number" && isFinite(value)) {
      return value > 1e12 ? value / 1000 : value;
    }
    if (typeof value === "string" && value) {
      var parsed = Date.parse(value);
      if (isFinite(parsed)) return parsed / 1000;
    }
    return Date.now() / 1000;
  }

  function loadActiveJob() {
    try {
      var raw = localStorage.getItem(ACTIVE_JOB_KEY);
      if (!raw) return null;
      var obj = JSON.parse(raw);
      if (!obj || !validJobId(obj.job_id)) return null;
      return obj;
    } catch (_) {
      return null;
    }
  }

  function saveActiveJob(patch) {
    if (!patch || !validJobId(patch.job_id)) return null;
    var cur = loadActiveJob();
    if (!cur || cur.job_id !== String(patch.job_id)) {
      cur = { job_id: String(patch.job_id), title: "", service: "analyze", status: "queued" };
    }
    Object.keys(patch).forEach(function (key) {
      if (patch[key] !== undefined && patch[key] !== null) cur[key] = patch[key];
    });
    if (!validJobId(cur.job_id)) return null;
    if (!cur.added) cur.added = Date.now();
    cur.saved_at = Date.now();
    try { localStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(cur)); } catch (_) {}
    return cur;
  }

  function clearActiveJob() {
    try { localStorage.removeItem(ACTIVE_JOB_KEY); } catch (_) {}
  }

  function jobIsFresh(job) {
    if (!job) return false;
    var when = Number(job.saved_at || 0) || (Number(job.updated || 0) * 1000);
    return !when || (Date.now() - when) <= ACTIVE_JOB_TTL_MS;
  }

  function hideResumeTask() {
    var bar = $("#resume-task");
    if (bar) bar.hidden = true;
  }

  function showResumeTask(job) {
    var bar = $("#resume-task");
    var text = $("#resume-task-text");
    var link = $("#resume-task-link");
    if (!bar || !text || !link || !job) return;
    var title = job.title ? String(job.title) : t("PVDP Analyze task", "PVDP 分析任务");
    var status = String(job.status || "").toLowerCase();
    var statusLabel = status === "complete" || status === "done" ? t("completed", "已完成")
      : status === "error" || status === "failed" ? t("failed", "失败")
      : status === "running" ? t("running", "运行中") : t("saved", "已保存");
    clear(text);
    text.appendChild(document.createTextNode(title + " · " + statusLabel + " · "));
    text.appendChild(h("code", { text: job.job_id }));
    var href = "/analyze/?jobID=" + encodeURIComponent(job.job_id);
    link.href = href;
    link.textContent = t("Open last task", "打开最近任务");
    bar.hidden = false;
  }

  function updateJobIdDisplay(jobId) {
    var code = $("#result-jobid");
    if (code) code.textContent = jobId ? String(jobId) : "—";
    var btn = $("#copy-jobid");
    if (btn) btn.disabled = !jobId;
  }

  function fmtValue(value) {
    if (value === null || value === undefined) return "—";
    if (typeof value === "boolean") return value ? "true" : "false";
    if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
    if (typeof value === "string") return value;
    if (Array.isArray(value)) {
      if (value.every(function (x) { return x === null || x === undefined || typeof x !== "object"; })) {
        return value.join(", ");
      }
      try { return JSON.stringify(value); } catch (_) { return String(value); }
    }
    try { return JSON.stringify(value); } catch (_) { return String(value); }
  }

  function formatBytes(n) {
    var bytes = Number(n) || 0;
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function formatTime(value) {
    if (value === null || value === undefined || value === "") return "";
    var d;
    if (typeof value === "number") {
      d = new Date(value < 1e12 ? value * 1000 : value);
    } else if (typeof value === "string" && /^\d+(\.\d+)?$/.test(value)) {
      var n = Number(value);
      d = new Date(n < 1e12 ? n * 1000 : n);
    } else {
      d = new Date(String(value));
    }
    if (isNaN(d.getTime())) return String(value);
    try { return d.toLocaleString(); } catch (_) { return d.toISOString(); }
  }

  function maskId(id) {
    var s = String(id || "");
    if (!s) return "—";
    if (s.length <= 8) return s.slice(0, 2) + "…";
    return s.slice(0, 4) + "…" + s.slice(-4);
  }

  /* ------------------------------------------------------------ FASTA parsing */

  function parseFasta(rawText, opts) {
    opts = opts || {};
    var text = String(rawText || "");
    var protein = !!opts.protein;
    var maxRecords = opts.maxRecords && Number(opts.maxRecords) > 0 ? Number(opts.maxRecords) : 0;
    var minLen = opts.minLen && Number(opts.minLen) > 0 ? Number(opts.minLen) : 0;
    var result = { ok: false, empty: false, error: "", records: [], totalNt: 0, warnings: [] };

    if (!text.trim()) {
      result.empty = true;
      result.error = t(
        "Paste or upload a FASTA sequence first.",
        "请先粘贴或上传 FASTA 序列。"
      );
      return result;
    }

    var byteLength = text.length;
    try { byteLength = new Blob([text]).size; } catch (_) {}
    if (byteLength > MAX_BYTES) {
      result.error = t(
        "Input is too large (" + formatBytes(byteLength) + "; 2 MB maximum).",
        "输入过大（" + formatBytes(byteLength) + "；上限 2 MB）。"
      );
      return result;
    }

    var allowed = protein
      ? /^[ACDEFGHIKLMNPQRSTVWYXBZJUO*.-]+$/i
      : /^[ACGTUNRYSWKMBDHV.-]+$/i;
    var lines = text.replace(/\r\n?/g, "\n").split("\n");
    var records = [];
    var current = null;

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].trim();
      if (!line) continue;
      if (line.charAt(0) === ">") {
        if (current) {
          if (!current.seq) {
            result.error = t(
              "Header '" + current.name + "' has no sequence residues.",
              "标题“" + current.name + "”没有序列残基。"
            );
            result.records = records;
            return result;
          }
          records.push(current);
        }
        var name = line.slice(1).trim();
        if (!name) {
          result.error = t(
            "Empty FASTA header on line " + (i + 1) + "; add a record name after '>'.",
            "第 " + (i + 1) + " 行 FASTA 标题为空；请在 '>' 后填写记录名称。"
          );
          result.records = records;
          return result;
        }
        current = { name: name, seq: "" };
      } else {
        if (!current) {
          result.error = t(
            "Line " + (i + 1) + ": sequence data appears before the first '>' header.",
            "第 " + (i + 1) + " 行：序列数据出现在第一个 '>' 标题之前。"
          );
          result.records = records;
          return result;
        }
        var residues = line.replace(/\s+/g, "").toUpperCase();
        if (!residues) continue;
        if (!allowed.test(residues)) {
          var bad = "";
          for (var j = 0; j < residues.length; j++) {
            if (!allowed.test(residues.charAt(j))) { bad = residues.charAt(j); break; }
          }
          result.error = t(
            "Line " + (i + 1) + ": invalid " + (protein ? "protein" : "nucleotide") +
              " residue '" + bad + "'. Use " +
              (protein ? "amino-acid letters" : "the IUPAC nucleotide alphabet ACGTUN") +
              " (case-insensitive).",
            "第 " + (i + 1) + " 行：无效的" + (protein ? "蛋白" : "核苷酸") +
              "残基 '" + bad + "'。请使用" +
              (protein ? "氨基酸字母" : "IUPAC 核苷酸字母 ACGTUN") + "（不区分大小写）。"
          );
          result.records = records;
          return result;
        }
        current.seq += residues;
      }
    }
    if (current) {
      if (!current.seq) {
        result.error = t(
          "Header '" + current.name + "' has no sequence residues.",
          "标题“" + current.name + "”没有序列残基。"
        );
        result.records = records;
        return result;
      }
      records.push(current);
    }
    if (!records.length) {
      result.error = t(
        "No FASTA records were found. Start with a '>' header line followed by sequence.",
        "未找到 FASTA 记录。请以 '>' 标题行开始，后接序列。"
      );
      return result;
    }
    if (maxRecords && records.length > maxRecords) {
      result.error = t(
        "Too many records (" + records.length + "; limit " + maxRecords + " for this program).",
        "记录过多（" + records.length + " 条；本程序上限 " + maxRecords + " 条）。"
      );
      result.records = records;
      result.totalNt = records.reduce(function (a, r) { return a + r.seq.length; }, 0);
      return result;
    }
    result.records = records;
    result.totalNt = records.reduce(function (a, r) { return a + r.seq.length; }, 0);
    result.ok = true;
    if (minLen) {
      var shortCount = records.filter(function (r) { return r.seq.length < minLen; }).length;
      if (shortCount > 0) {
        result.warnings.push(t(
          shortCount + " record(s) are shorter than the current min_len (" + minLen +
            " nt) and may be rejected by the backend.",
          shortCount + " 条记录短于当前 min_len（" + minLen + " nt），可能被后端拒绝。"
        ));
      }
    }
    return result;
  }

  /* ------------------------------------------------------------ schema loading */

  function currentTool() {
    if (!state.schema || !state.selectedId) return null;
    for (var i = 0; i < state.tools.length; i++) {
      if (state.tools[i].id === state.selectedId) return state.tools[i];
    }
    return null;
  }

  function initValues(tool) {
    if (!tool) return;
    if (!state.valuesByTool[tool.id]) {
      var obj = {};
      (tool.params || []).forEach(function (p) { obj[p.key] = p.default; });
      state.valuesByTool[tool.id] = obj;
    }
  }

  function getParamValue(tool, key) {
    if (!tool) return undefined;
    initValues(tool);
    if (Object.prototype.hasOwnProperty.call(state.valuesByTool[tool.id], key)) {
      return state.valuesByTool[tool.id][key];
    }
    var found = (tool.params || []).filter(function (p) { return p.key === key; })[0];
    return found ? found.default : undefined;
  }

  function setParamValue(tool, key, value) {
    if (!tool) return;
    initValues(tool);
    state.valuesByTool[tool.id][key] = value;
  }

  function collectParams(tool) {
    var out = {};
    (tool.params || []).forEach(function (p) {
      var v = getParamValue(tool, p.key);
      if (p.type === "number" || p.type === "range") {
        if (v !== "" && v !== null && v !== undefined && Number.isFinite(Number(v))) v = Number(v);
      } else if (p.type === "checkbox") {
        v = !!v;
      } else if (p.type === "text" || p.type === "select") {
        v = v === null || v === undefined ? "" : String(v);
      }
      out[p.key] = v;
    });
    return out;
  }

  function validateParamValues(tool) {
    var params = tool.params || [];
    for (var i = 0; i < params.length; i++) {
      var p = params[i];
      var v = getParamValue(tool, p.key);
      if (p.type === "number" || p.type === "range") {
        var n = Number(v);
        if (v === "" || v === null || v === undefined || !Number.isFinite(n)) {
          return t(
            "Parameter \"" + p.label + "\" must be a number.",
            "参数“" + p.label + "”必须是数字。"
          );
        }
        if (p.min !== null && p.min !== undefined && n < Number(p.min)) {
          return t(
            "Parameter \"" + p.label + "\" must be at least " + p.min + ".",
            "参数“" + p.label + "”不能小于 " + p.min + "。"
          );
        }
        if (p.max !== null && p.max !== undefined && n > Number(p.max)) {
          return t(
            "Parameter \"" + p.label + "\" must be at most " + p.max + ".",
            "参数“" + p.label + "”不能大于 " + p.max + "。"
          );
        }
      }
      if (p.type === "select" && Array.isArray(p.options) && p.options.length) {
        var ok = p.options.some(function (o) { return String(o.value) === String(v); });
        if (!ok) {
          return t(
            "Parameter \"" + p.label + "\" has an unknown option: " + String(v) + ".",
            "参数“" + p.label + "”包含未知选项：" + String(v) + "。"
          );
        }
      }
    }
    return "";
  }

  function maxRecordsFor(tool) {
    if (tool && (tool.params || []).some(function (p) { return p.key === "max_sequences"; })) {
      var n = Number(getParamValue(tool, "max_sequences"));
      if (Number.isFinite(n) && n > 0) return n;
    }
    return 100;
  }

  function runValidation() {
    var tool = currentTool();
    if (!tool) {
      state.validation = { ok: false, empty: true, error: "", records: [], totalNt: 0, warnings: [] };
      return state.validation;
    }
    var textarea = $("#fasta-input");
    var raw = textarea ? textarea.value : "";
    var protein = state.proteinInput && Array.isArray(tool.inputs) && tool.inputs.indexOf("protein") !== -1;
    var result = parseFasta(raw, {
      protein: protein,
      maxRecords: maxRecordsFor(tool),
      minLen: Number(getParamValue(tool, "min_len")) || 0
    });
    state.validation = result;
    return result;
  }

  /* ------------------------------------------------------------ wizard rendering */

  function renderToolList() {
    var wrap = $("#tool-list");
    clear(wrap);
    var tools = state.tools || [];
    var groups = {};
    tools.forEach(function (tool) {
      var kind = tool.kind || "server";
      if (!groups[kind]) groups[kind] = [];
      groups[kind].push(tool);
    });
    var order = KIND_ORDER.concat(Object.keys(groups).filter(function (k) { return KIND_ORDER.indexOf(k) === -1; }));
    order.forEach(function (kind) {
      var list = groups[kind];
      if (!list || !list.length) return;
      var labels = KIND_LABELS[kind] || [kind, kind];
      var group = h("div", { class: "wb-tool-group" });
      group.appendChild(h("p", { class: "wb-tool-group-title", text: pickText(labels[0], labels[1]) + " (" + list.length + ")" }));
      var grid = h("div", { class: "wb-tool-grid" });
      list.slice().sort(function (a, b) {
        return (Number(a.order) || 0) - (Number(b.order) || 0) || String(a.id).localeCompare(String(b.id));
      }).forEach(function (tool) {
        var radioId = "tool-radio-" + tool.id;
        var selected = tool.id === state.selectedId;
        var card = h("div", { class: "wb-tool-card" + (selected ? " wb-is-selected" : ""), dataset: { toolId: tool.id } });
        var label = h("label", { class: "wb-tool-card-label", for: radioId });
        var radio = h("input", {
          type: "radio", name: "tool", id: radioId, value: tool.id,
          checked: selected
        });
        radio.addEventListener("change", function () { selectTool(tool.id); });
        label.appendChild(radio);
        var main = h("span", { class: "wb-tool-card-main" });
        main.appendChild(h("span", { class: "wb-tool-card-name", text: toolDisplayName(tool) }));
        main.appendChild(h("span", { class: "wb-tool-card-tag", text: pickText(tool.tagline || "", tool.tagline_zh || "") }));
        label.appendChild(main);
        card.appendChild(label);
        var foot = h("div", { class: "wb-tool-card-foot" });
        var kMeta = KIND_LABELS[kind] || [kind, kind];
        foot.appendChild(h("span", { class: "wb-kind-badge wb-kind-" + kind, text: pickText(kMeta[0], kMeta[1]) }));
        var links = h("span", { class: "wb-tool-card-links" });
        if (tool.help_url) {
          links.appendChild(h("a", {
            href: tool.help_url, target: "_blank", rel: "noopener",
            text: t("Help", "说明")
          }));
        }
        if (tool.launch_url) {
          links.appendChild(h("a", {
            href: tool.launch_url, target: "_blank", rel: "noopener",
            text: t("Open page", "打开页面")
          }));
        }
        foot.appendChild(links);
        card.appendChild(foot);
        grid.appendChild(card);
      });
      group.appendChild(grid);
      wrap.appendChild(group);
    });
  }

  function renderToolDescription(tool) {
    var desc = $("#tool-description");
    clear(desc);
    if (!tool) {
      desc.appendChild(h("p", {
        class: "wb-muted",
        text: t(
          "Select one program above, or pick a step from the chain guide. Only the selected program runs when you press Submit.",
          "请在上方选择一个程序，或从上方分析链中选取一步。点击提交时只会运行所选程序。"
        )
      }));
      return;
    }
    var kind = tool.kind || "server";
    var kMeta = KIND_LABELS[kind] || [kind, kind];
    desc.appendChild(h("h3", { text: toolDisplayName(tool) }));
    desc.appendChild(h("p", { text: pickText(tool.tagline || "", tool.tagline_zh || "") }));
    desc.appendChild(h("p", {}, h("span", { class: "wb-kind-badge wb-kind-" + kind, text: pickText(kMeta[0], kMeta[1]) }), " ", h("span", { class: "wb-muted", text: tool.category || "" })));
    if (tool.runtime_note) {
      desc.appendChild(h("div", { class: "wb-note" }, h("b", { text: t("Runtime: ", "运行：") }), pickText(tool.runtime_note, tool.runtime_note_zh)));
    }
    if (tool.evidence_note) {
      desc.appendChild(h("div", { class: "wb-note wb-warn" }, h("b", { text: t("Interpretation boundary: ", "解读边界：") }), pickText(tool.evidence_note, tool.evidence_note_zh)));
    }
  }

  function optionValueLabel(p, value) {
    var opts = Array.isArray(p.options) ? p.options : [];
    for (var i = 0; i < opts.length; i++) {
      if (String(opts[i].value) === String(value)) return opts[i].label || String(opts[i].value);
    }
    return String(value);
  }

  function defaultText(p) {
    var v = p.default;
    if (typeof v === "boolean") return v ? "true" : "false";
    if (v === null || v === undefined) return "—";
    if (v === "") return t("(empty)", "（空）");
    if (p.type === "select") {
      var lbl = optionValueLabel(p, v);
      return String(v) + (lbl && lbl !== String(v) ? " (" + lbl + ")" : "");
    }
    return String(v);
  }

  function metaText(p) {
    var parts = [t("Default: ", "默认：") + defaultText(p)];
    if (p.type === "number" || p.type === "range") {
      var lo = p.min !== null && p.min !== undefined ? p.min : "?";
      var hi = p.max !== null && p.max !== undefined ? p.max : "?";
      var range = t("Range: ", "范围：") + lo + "–" + hi;
      if (p.step !== null && p.step !== undefined) range += " (" + t("step ", "步长 ") + p.step + (p.unit ? ", " + p.unit : "") + ")";
      else if (p.unit) range += " " + p.unit;
      parts.push(range);
    } else if (p.type === "select") {
      var vals = (p.options || []).map(function (o) { return String(o.value); });
      parts.push(t("Options: ", "选项：") + vals.join(", "));
    } else if (p.type === "checkbox") {
      parts.push("true / false");
    }
    return parts.join(" · ");
  }

  function buildParamField(tool, p, disabled) {
    var inputId = "param-" + p.key;
    var helpId = "help-" + p.key;
    var metaId = "meta-" + p.key;
    var field = h("div", { class: "wb-param" + (disabled ? " wb-param-is-disabled" : ""), dataset: { paramKey: p.key } });
    var head = h("div", { class: "wb-param-head" });
    var labelWrap = h("div", { class: "wb-param-label-wrap" });
    var paramLabel = pickText(p.label || p.key, p.label_zh || "");
    labelWrap.appendChild(h("label", { class: "wb-param-label", for: inputId, text: paramLabel }));
    head.appendChild(labelWrap);
    var helpBtn = h("button", {
      type: "button", class: "wb-param-help-toggle",
      "aria-expanded": "false", "aria-controls": helpId,
      "aria-label": t("Show help for ", "显示帮助：") + paramLabel,
      title: t("Show help", "显示帮助"),
      text: "ⓘ"
    });
    head.appendChild(helpBtn);
    field.appendChild(head);

    var control = h("div", { class: "wb-param-control" });
    var value = p.default;
    var inputEl = null;
    var rangeOut = null;
    var current = getParamValue(tool, p.key);
    if (current !== undefined) value = current;

    function onChange() {
      if (p.type === "checkbox") setParamValue(tool, p.key, !!inputEl.checked);
      else if (p.type === "number" || p.type === "range") {
        setParamValue(tool, p.key, inputEl.value === "" ? "" : Number(inputEl.value));
      } else {
        setParamValue(tool, p.key, inputEl.value);
      }
      if (rangeOut) rangeOut.textContent = String(inputEl.value) + (p.unit === "%" ? "%" : "");
      if (state.selectedId === tool.id) {
        updateSubmitSummary(tool);
        if (p.key === "max_sequences" || p.key === "min_len") {
          runValidation();
          renderStats(state.validation);
          renderInputStatus(state.validation);
        }
      }
    }

    if (p.type === "number") {
      inputEl = h("input", {
        type: "number", id: inputId, name: p.key, value: value,
        min: p.min !== null && p.min !== undefined ? p.min : null,
        max: p.max !== null && p.max !== undefined ? p.max : null,
        step: p.step !== null && p.step !== undefined ? p.step : "any",
        "aria-describedby": metaId + " " + helpId,
        disabled: !!disabled
      });
      inputEl.addEventListener("input", onChange);
      inputEl.addEventListener("change", onChange);
      control.appendChild(inputEl);
      if (p.unit) control.appendChild(h("span", { class: "wb-param-unit", text: p.unit }));
    } else if (p.type === "range") {
      inputEl = h("input", {
        type: "range", id: inputId, name: p.key, value: value,
        min: p.min, max: p.max, step: p.step !== null && p.step !== undefined ? p.step : 1,
        "aria-describedby": metaId + " " + helpId,
        disabled: !!disabled
      });
      rangeOut = h("output", {
        class: "wb-param-range-out", for: inputId,
        text: String(value) + (p.unit === "%" ? "%" : "")
      });
      inputEl.addEventListener("input", onChange);
      inputEl.addEventListener("change", onChange);
      control.appendChild(inputEl);
      control.appendChild(rangeOut);
      if (p.unit) control.appendChild(h("span", { class: "wb-param-unit", text: p.unit }));
    } else if (p.type === "select") {
      inputEl = h("select", {
        id: inputId, name: p.key, "aria-describedby": metaId + " " + helpId,
        disabled: !!disabled
      });
      (p.options || []).forEach(function (o) {
        var opt = h("option", { value: o.value, text: o.label || String(o.value) });
        if (String(o.value) === String(value)) opt.selected = true;
        inputEl.appendChild(opt);
      });
      inputEl.addEventListener("change", onChange);
      control.appendChild(inputEl);
    } else if (p.type === "checkbox") {
      inputEl = h("input", {
        type: "checkbox", id: inputId, name: p.key,
        checked: !!value, "aria-describedby": metaId + " " + helpId,
        disabled: !!disabled
      });
      inputEl.addEventListener("change", onChange);
      control.appendChild(inputEl);
      control.appendChild(h("span", { class: "wb-param-unit", text: t("Enable", "启用") }));
    } else {
      inputEl = h("input", {
        type: "text", id: inputId, name: p.key, value: value === null || value === undefined ? "" : value,
        "aria-describedby": metaId + " " + helpId,
        disabled: !!disabled,
        placeholder: p.key === "title" ? t("Optional title", "可选标题") : ""
      });
      inputEl.addEventListener("input", onChange);
      inputEl.addEventListener("change", onChange);
      control.appendChild(inputEl);
    }
    field.appendChild(control);
    field.appendChild(h("div", { class: "wb-param-meta", id: metaId, text: metaText(p) }));

    var helpBox = h("div", { class: "wb-param-help", id: helpId, hidden: true });
    helpBox.appendChild(h("span", { text: pickText(p.help || "", p.help_zh || "") }));
    field.appendChild(helpBox);
    helpBtn.addEventListener("click", function () {
      var expanded = helpBtn.getAttribute("aria-expanded") === "true";
      helpBtn.setAttribute("aria-expanded", expanded ? "false" : "true");
      helpBox.hidden = expanded;
    });
    return field;
  }

  function renderParams(tool) {
    var container = $("#params-container");
    clear(container);
    var note = $("#launch-note");
    clear(note);
    if (!tool) {
      container.appendChild(h("div", {
        class: "wb-param",
        text: t(
          "Select a program in Step 2 to see its parameters.",
          "请在步骤 2 选择程序后查看参数。"
        )
      }));
      return;
    }
    var submit = tool.submit || {};
    var isLaunch = submit.mode === "launch";
    if (isLaunch) {
      note.hidden = false;
      note.appendChild(h("strong", { text: t("This tool opens its own page; parameters are set there.", "此工具会打开自身页面；参数在该页面设置。") }));
      note.appendChild(document.createTextNode(" " + (submit.note || t(
        "No unified programmatic job endpoint is confirmed; FASTA is copied to the clipboard (best-effort) and the tool page opens in a new tab.",
        "未确认统一的程序化任务端点；将尽力把 FASTA 复制到剪贴板，并在新标签页打开工具页。"
      ))));
      if ((tool.params || []).length) {
        note.appendChild(document.createTextNode(" " + t(
          "The controls below are documented for reference only and are not transmitted; change them on the tool page after it opens.",
          "下列控件仅作文档参考，不会被传递；请在工具打开后于该页面修改。"
        )));
      }
    } else {
      note.hidden = true;
    }
    var params = tool.params || [];
    if (!params.length) {
      container.appendChild(h("div", { class: "wb-param", text: t(
        "This tool has no tunable job parameters in its current interface.",
        "该工具当前界面没有可调任务参数。"
      ) }));
      return;
    }
    var disabled = isLaunch;
    var normal = params.filter(function (p) { return !p.advanced; });
    var advanced = params.filter(function (p) { return !!p.advanced; });
    if (normal.length) {
      var grid = h("div", { class: "wb-params" });
      normal.forEach(function (p) { grid.appendChild(buildParamField(tool, p, disabled)); });
      container.appendChild(grid);
    }
    if (advanced.length) {
      var details = h("details", { class: "wb-advanced" });
      details.appendChild(h("summary", { text: t("Advanced parameters", "高级参数") + " (" + advanced.length + ")" }));
      details.appendChild(h("p", {
        class: "wb-advanced-caution",
        text: t(
          "Caution: change these only when you understand how they affect classification, runtime or interpretation. Defaults are suitable for most plant-virus queries.",
          "注意：仅在理解这些参数如何影响分类、运行时间或解读时修改。默认值适用于大多数植物病毒查询。"
        )
      }));
      var agrid = h("div", { class: "wb-params" });
      advanced.forEach(function (p) { agrid.appendChild(buildParamField(tool, p, disabled)); });
      details.appendChild(agrid);
      container.appendChild(details);
    }
  }

  function updateProteinToggle(tool) {
    var wrap = $("#protein-toggle-wrap");
    if (!wrap) return;
    var accepts = !!(tool && Array.isArray(tool.inputs) && tool.inputs.indexOf("protein") !== -1);
    wrap.hidden = !accepts;
    if (!accepts) {
      state.proteinInput = false;
      var cb = $("#protein-toggle");
      if (cb) cb.checked = false;
    }
  }

  function renderStats(result) {
    var box = $("#sequence-stats");
    if (!box) return;
    clear(box);
    result = result || state.validation;
    var records = (result && result.records) || [];
    var total = 0;
    var maxLen = 0;
    var minLen = records.length ? Infinity : 0;
    records.forEach(function (r) {
      var len = r && r.seq ? r.seq.length : 0;
      total += len;
      if (len > maxLen) maxLen = len;
      if (len < minLen) minLen = len;
    });
    box.appendChild(h("span", { class: "wb-stat-chip" }, h("b", { text: t("Records: ", "记录数：") }), String(records.length)));
    box.appendChild(h("span", { class: "wb-stat-chip" }, h("b", { text: t("Total nt: ", "总 nt：") }), total.toLocaleString()));
    if (records.length) {
      box.appendChild(h("span", { class: "wb-stat-chip" }, h("b", { text: t("Length: ", "长度：") }), (minLen === maxLen ? String(minLen) : (minLen + "–" + maxLen)) + " nt"));
    }
  }

  function renderInputStatus(result) {
    var box = $("#input-status");
    if (!box) return;
    result = result || state.validation;
    box.classList.remove("wb-is-error", "wb-is-warn", "wb-is-ok");
    if (!result) { box.textContent = ""; return; }
    if (result.empty) {
      if (state.touched) {
        box.textContent = result.error || t("Paste or upload a FASTA sequence first.", "请先粘贴或上传 FASTA 序列。");
        box.classList.add("wb-is-error");
      } else {
        box.textContent = t("No FASTA input yet.", "尚未输入 FASTA。");
      }
      return;
    }
    if (!result.ok) {
      box.textContent = result.error || t("FASTA validation failed.", "FASTA 校验失败。");
      box.classList.add("wb-is-error");
      return;
    }
    if (result.warnings && result.warnings.length) {
      box.textContent = result.warnings.join(" ");
      box.classList.add("wb-is-warn");
      return;
    }
    box.textContent = t(
      "FASTA OK · " + result.records.length + " record(s), " + result.totalNt + " nt.",
      "FASTA 校验通过 · " + result.records.length + " 条记录，" + result.totalNt + " nt。"
    );
    box.classList.add("wb-is-ok");
  }

  function updateSubmitSummary(tool) {
    var box = $("#submit-summary");
    if (!box) return;
    clear(box);
    if (!tool) return;
    var result = state.validation || { records: [] };
    var records = (result.records || []).length;
    var total = (result.records || []).reduce(function (a, r) { return a + (r && r.seq ? r.seq.length : 0); }, 0);
    var submit = tool.submit || {};
    var modeLabel = submit.mode === "launch"
      ? t("Browser-local / launch page", "浏览器本地 / 启动页面")
      : (tool.kind === "workflow" ? t("Server workflow job", "服务器工作流任务") : t("Server job", "服务器任务"));
    var name = isZh() && tool.name_zh ? tool.name_zh : (tool.name || tool.id);
    var line = h("div", { class: "wb-summary-line" });
    line.appendChild(h("span", {}, h("b", { text: t("Program: ", "程序：") }), name));
    line.appendChild(h("span", {}, h("b", { text: t("Records: ", "记录数：") }), String(records)));
    line.appendChild(h("span", {}, h("b", { text: t("Total length: ", "总长度：") }), total.toLocaleString() + " nt"));
    line.appendChild(h("span", {}, h("b", { text: t("Mode: ", "模式：") }), modeLabel));
    box.appendChild(line);
    var noteText;
    if (submit.mode === "launch") {
      noteText = t(
        "Opening copies your FASTA to the clipboard (best-effort) and opens the tool in a new tab; no server job is created.",
        "打开时会尽力把 FASTA 复制到剪贴板，并在新标签页打开工具；不会创建服务器任务。"
      );
    } else if (!state.validation.empty && !state.validation.ok) {
      noteText = t("Fix the FASTA validation error above before submitting.", "提交前请先修正上面的 FASTA 校验错误。");
    } else if (!state.validation.empty && state.validation.ok) {
      noteText = t("Input is valid and will be sent when you submit.", "输入有效，提交时会发送。");
    } else {
      noteText = t("Paste or upload FASTA input in Step 1 to submit a job.", "请在步骤 1 粘贴或上传 FASTA 输入后再提交任务。");
    }
    box.appendChild(h("div", { class: "wb-summary-note", text: noteText }));
  }

  function submitButtonLabels(tool) {
    if (!tool) {
      return {
        label: t("Select a program", "选择分析程序"),
        hint: t("Choose one program in Step 2 first.", "请先在步骤 2 选择一个程序。")
      };
    }
    var submit = tool.submit || {};
    if (submit.mode === "launch") {
      return {
        label: t("Open tool (input copied)", "打开工具（已复制输入）"),
        hint: t("Opens the tool page in a new tab.", "将在新标签页打开工具页面。")
      };
    }
    return {
      label: t("Submit job", "提交任务"),
      hint: t("A server job will be created; you will be taken to its result page.", "将创建服务器任务，并跳转到结果页面。")
    };
  }

  function updateSubmitButton() {
    var btn = $("#submit-btn");
    var spinner = $("#submit-spinner");
    var label = $("#submit-label");
    var hint = $("#submit-hint");
    if (!btn || !label) return;
    var tool = currentTool();
    var labels = submitButtonLabels(tool);
    label.textContent = state.loading ? t("Submitting…", "提交中…") : labels.label;
    if (hint) hint.textContent = labels.hint;
    if (spinner) spinner.hidden = !state.loading;
    btn.disabled = !!state.loading || !state.schema || !tool;
  }

  function clearSubmitMessages() {
    var status = $("#submit-status");
    var err = $("#submit-error");
    if (status) { status.textContent = ""; status.classList.remove("wb-is-error", "wb-is-ok"); }
    hideBox(err);
  }

  function showSubmitStatus(message, ok) {
    var status = $("#submit-status");
    if (!status) return;
    status.textContent = message || "";
    status.classList.remove("wb-is-error", "wb-is-ok");
    if (message && ok) status.classList.add("wb-is-ok");
  }

  function showSubmitError(message) {
    var err = $("#submit-error");
    showErrorBox(err, message, "", "");
  }

  function validateAndUpdate() {
    var tool = currentTool();
    var result = runValidation();
    renderStats(result);
    renderInputStatus(result);
    updateSubmitSummary(tool);
    updateSubmitButton();
    return result;
  }

  function selectTool(id, initial) {
    var tool = null;
    for (var i = 0; i < state.tools.length; i++) {
      if (state.tools[i].id === id) { tool = state.tools[i]; break; }
    }
    if (!tool) tool = state.tools[0];
    if (!tool) return;
    state.selectedId = tool.id;
    initValues(tool);
    $$(".wb-tool-card").forEach(function (card) {
      var on = card.dataset.toolId === tool.id;
      card.classList.toggle("wb-is-selected", on);
      var radio = card.querySelector('input[type="radio"]');
      if (radio) radio.checked = on;
    });
    renderToolDescription(tool);
    renderParams(tool);
    updateProteinToggle(tool);
    if (!initial) clearSubmitMessages();
    validateAndUpdate();
  }

  function resetDefaults() {
    var tool = currentTool();
    if (!tool) return;
    var obj = {};
    (tool.params || []).forEach(function (p) { obj[p.key] = p.default; });
    state.valuesByTool[tool.id] = obj;
    renderParams(tool);
    clearSubmitMessages();
    validateAndUpdate();
  }

  function setFasta(text, sourceLabel) {
    var ta = $("#fasta-input");
    if (!ta) return;
    ta.value = String(text || "");
    state.touched = true;
    if (sourceLabel) {
      var info = $("#file-info");
      if (info) info.textContent = sourceLabel;
    }
    clearSubmitMessages();
    validateAndUpdate();
  }

  /* ------------------------------------------------------------ input actions */

  async function loadExample() {
    var btn = $("#load-example");
    var info = $("#file-info");
    if (btn) btn.disabled = true;
    if (info) info.textContent = t("Loading example…", "正在载入示例…");
    try {
      var res = await fetch(EXAMPLE_URL, { cache: "no-cache" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      var text = await res.text();
      if (!text.trim() || text.indexOf(">") === -1) throw new Error("invalid example FASTA");
      setFasta(text, t("Loaded example: ", "已载入示例：") + EXAMPLE_URL + " (" + formatBytes(new Blob([text]).size) + ")");
    } catch (err) {
      setFasta(FALLBACK_FASTA, t(
        "Example file unavailable; loaded an inline minimal FASTA fallback.",
        "示例文件不可用；已载入内联最小 FASTA 备用序列。"
      ));
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function clearInput() {
    var ta = $("#fasta-input");
    var file = $("#fasta-file");
    var info = $("#file-info");
    if (ta) ta.value = "";
    if (file) file.value = "";
    if (info) info.textContent = "";
    state.touched = false;
    clearSubmitMessages();
    validateAndUpdate();
    if (ta) ta.focus();
  }

  function handleFileChange() {
    var input = $("#fasta-file");
    var info = $("#file-info");
    var file = input && input.files && input.files[0];
    if (!file) return;
    if (info) info.textContent = t("Selected file: ", "已选文件：") + file.name + " (" + formatBytes(file.size) + ")";
    if (file.size > MAX_BYTES) {
      var msg = t(
        "File is too large (" + formatBytes(file.size) + "; 2 MB maximum). Choose a smaller FASTA file.",
        "文件过大（" + formatBytes(file.size) + "；上限 2 MB）。请选择更小的 FASTA 文件。"
      );
      state.touched = true;
      state.validation = { ok: false, empty: false, error: msg, records: [], totalNt: 0, warnings: [] };
      renderStats(state.validation);
      renderInputStatus(state.validation);
      updateSubmitSummary(currentTool());
      if (info) info.textContent = t("Rejected file: ", "已拒绝文件：") + file.name + " (" + formatBytes(file.size) + ")";
      input.value = "";
      return;
    }
    if (typeof FileReader === "undefined") {
      showSubmitError(t("This browser cannot read local files as text.", "此浏览器无法以文本方式读取本地文件。"));
      return;
    }
    var reader = new FileReader();
    reader.onload = function () {
      setFasta(String(reader.result || ""), t("Loaded file: ", "已载入文件：") + file.name + " (" + formatBytes(file.size) + ")");
    };
    reader.onerror = function () {
      showSubmitError(t("Could not read the selected file.", "无法读取所选文件。"));
    };
    reader.readAsText(file);
  }

  /* ------------------------------------------------------------ submit */

  function resolveToken(token, tool, fastaText) {
    if (typeof token !== "string") return token;
    if (token === "$fasta") return fastaText;
    if (token === "$params") return collectParams(tool);
    if (token === "$title") {
      var title = getParamValue(tool, "title");
      return title === undefined || title === null ? "" : String(title);
    }
    if (token.indexOf("$param.") === 0) {
      return getParamValue(tool, token.slice("$param.".length));
    }
    return token;
  }

  async function submitServerJob(tool, fastaText) {
    var submit = tool.submit || {};
    var endpoint = submit.endpoint;
    if (!endpoint) throw new Error(t("No submit endpoint is configured for this tool.", "该工具未配置提交端点。"));
    var method = submit.method || "POST";
    var headers = {};
    var body;
    if (submit.mode === "multipart") {
      var form = new FormData();
      var fileField = submit.file_field || "files";
      var fileName = submit.file_name || "query.fasta";
      form.append(fileField, new Blob([fastaText], { type: "text/plain" }), fileName);
      var fields = submit.fields || {};
      Object.keys(fields).forEach(function (field) {
        var val = resolveToken(fields[field], tool, fastaText);
        if (val !== undefined && val !== null) form.append(field, String(val));
      });
      body = form;
    } else {
      headers["Content-Type"] = submit.content_type || "application/json";
      var template = submit.body || { fasta: "$fasta", params: "$params", title: "$title" };
      var payload = {};
      Object.keys(template).forEach(function (key) {
        payload[key] = resolveToken(template[key], tool, fastaText);
      });
      body = JSON.stringify(payload);
    }
    var res = await fetch(endpoint, { method: method, headers: headers, body: body });
    var raw = await res.text();
    var data = null;
    try { data = raw ? JSON.parse(raw) : null; } catch (_) {}
    if (!res.ok) {
      var message = data && (data.error || data.message) ? (data.error || data.message) : (raw ? raw.slice(0, 300) : ("HTTP " + res.status));
      throw new Error(message || ("HTTP " + res.status));
    }
    if (!data) throw new Error(t("Empty response from the submit endpoint.", "提交端点返回空响应。"));
    return data;
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-1000px";
      ta.style.left = "-1000px";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      if (ta.setSelectionRange) ta.setSelectionRange(0, text.length);
      var ok = false;
      try { ok = !!(document.execCommand && document.execCommand("copy")); } catch (_) { ok = false; }
      document.body.removeChild(ta);
      return ok;
    } catch (_) {
      return false;
    }
  }

  async function onSubmit(event) {
    if (event) event.preventDefault();
    var tool = currentTool();
    if (!state.schema) return;
    clearSubmitMessages();
    if (!tool) {
      showSubmitError(t(
        "Select a program in Step 2 before submitting.",
        "提交前请先在步骤 2 选择一个程序。"
      ));
      return;
    }
    var ta = $("#fasta-input");
    var fastaText = ta ? ta.value : "";
    var submit = tool.submit || {};

    if (submit.mode === "launch") {
      var launchUrl = submit.launch_url || tool.launch_url;
      var absLaunchUrl = launchUrl;
      try { absLaunchUrl = new URL(launchUrl, window.location.href).href; } catch (_) {}
      // Open the tab synchronously in the click stack, before any await, so
      // popup blockers allow it; sever opener to avoid reverse tabnabbing.
      var win = null;
      try { win = window.open("about:blank", "_blank"); } catch (_) { win = null; }
      if (win) {
        try { win.opener = null; } catch (_) {}
      }
      var copied = false;
      if (fastaText && fastaText.trim()) copied = await copyText(fastaText);
      if (win && !win.closed) {
        try { win.location.href = absLaunchUrl; } catch (_) {}
        try { win.opener = null; } catch (_) {}
        if (typeof win.focus === "function") {
          try { win.focus(); } catch (_) {}
        }
      } else {
        win = null;
      }
      if (!win) {
        showSubmitStatus("", false);
        showSubmitError(t(
          "The popup was blocked. Allow popups for this page or open the tool page directly: ",
          "弹窗被拦截。请允许本页弹窗，或直接打开工具页面："
        ) + " " + launchUrl);
      } else {
        showSubmitStatus(
          copied
            ? t("FASTA copied to clipboard; tool page opened in a new tab.", "FASTA 已复制到剪贴板；工具页已在新标签页打开。")
            : t("Tool page opened in a new tab. No FASTA was copied (input empty or clipboard unavailable).", "工具页已在新标签页打开。未复制 FASTA（输入为空或剪贴板不可用）。"),
          true
        );
      }
      return;
    }

    state.touched = true;
    var result = runValidation();
    renderStats(result);
    renderInputStatus(result);
    updateSubmitSummary(tool);
    if (!result.ok) {
      showSubmitError(result.error || t("FASTA validation failed.", "FASTA 校验失败。"));
      if (ta) ta.focus();
      return;
    }
    var paramError = validateParamValues(tool);
    if (paramError) {
      showSubmitError(paramError);
      return;
    }

    state.loading = true;
    updateSubmitButton();
    showSubmitStatus(t("Submitting job…", "正在提交任务…"), false);
    try {
      var data = await submitServerJob(tool, fastaText);
      var idPath = submit.response_id_path || "job_id";
      var jobId = getPath(data, idPath);
      if (!jobId && data && data.job && data.job.id) jobId = data.job.id;
      if (!jobId) throw new Error(t("Response did not include a job id.", "响应中缺少任务 ID。"));
      var page = submit.result_page || "/task-center/?jobID={job_id}";
      var pageUrl = page.replace("{job_id}", encodeURIComponent(String(jobId)));
      var service = tool.id === "taxablast" ? "taxablast" : (tool.id === "evolution" ? "evolution" : "analyze");
      var taskTitle = (tool.name || tool.id || service) + " · " + String(jobId).slice(-8);
      var nowSec = Date.now() / 1000;
      state.loading = false;
      updateSubmitButton();
      if (pageUrl.indexOf("/analyze/") === 0) {
        saveActiveJob({
          job_id: String(jobId), title: taskTitle, service: "analyze", status: "queued",
          url: pageUrl, created: nowSec, updated: nowSec
        });
      }
      if (window.PVDB_tasks && typeof window.PVDB_tasks.track === "function") {
        window.PVDB_tasks.track(String(jobId), {
          service: service, title: taskTitle, status: "queued", url: pageUrl,
          created: nowSec, updated: nowSec, external: pageUrl.indexOf("/task-center/") === 0
        });
      }
      showSubmitStatus(
        t("Job accepted (ID: ", "任务已接受（ID：") + jobId + t("). Opening result page…", "），正在打开结果页…"),
        true
      );
      window.location.href = pageUrl;
    } catch (err) {
      state.loading = false;
      updateSubmitButton();
      showSubmitStatus("", false);
      showSubmitError((err && err.message) ? err.message : String(err));
    }
  }

  /* ------------------------------------------------------------ result mode */

  function setStatusBadge(status) {
    var badge = $("#result-status-badge");
    if (!badge) return;
    var s = String(status || "").toLowerCase();
    badge.textContent = s || "…";
    badge.className = "wb-status-badge";
    if (s === "queued") badge.classList.add("wb-status-queued");
    else if (s === "running") badge.classList.add("wb-status-running");
    else if (s === "done" || s === "complete" || s === "saved") badge.classList.add("wb-status-done");
    else if (s === "error" || s === "failed") badge.classList.add("wb-status-error");
  }

  function setProgress(value) {
    var wrap = $("#result-progress");
    var bar = $("#result-progress-bar");
    if (!wrap || !bar) return;
    var pct = Number(value);
    if (!Number.isFinite(pct)) pct = 0;
    if (pct > 0 && pct <= 1) pct = pct * 100;
    pct = Math.max(0, Math.min(100, Math.round(pct)));
    bar.style.width = pct + "%";
    wrap.setAttribute("aria-valuenow", String(pct));
  }

  function setResultMeta(jobId, data) {
    var meta = $("#result-meta");
    if (!meta) return;
    var bits = [t("Job ID: ", "任务 ID：") + jobId];
    if (data && data.created !== undefined && data.created !== null && data.created !== "") {
      bits.push(t("Created: ", "创建时间：") + formatTime(data.created));
    }
    if (data && data.finished !== undefined && data.finished !== null && data.finished !== "") {
      bits.push(t("Finished: ", "完成时间：") + formatTime(data.finished));
    }
    meta.textContent = bits.join(" · ");
  }

  function renderResultError(message, linkJobId) {
    var box = $("#result-error");
    if (!box) return;
    clear(box);
    box.hidden = false;
    box.appendChild(document.createTextNode(String(message || t("The job could not be loaded.", "无法加载任务。")) + " "));
    var id = linkJobId || state.jobId || "";
    if (id) {
      box.appendChild(h("a", {
        href: "/task-center/?jobID=" + encodeURIComponent(id),
        text: t("Open the Task Center lookup", "在任务中心查看")
      }));
    }
  }

  function restoreWorkbenchChrome() {
    var chip = document.querySelector(".wb-jobid-chip");
    if (chip) chip.hidden = false;
    var eyebrow = $("#result-panel .wb-eyebrow");
    if (eyebrow) {
      eyebrow.setAttribute("data-i18n", "JOB RESULT|任务结果");
      eyebrow.textContent = t("JOB RESULT", "任务结果");
    }
    var title = $("#result-title");
    if (title) {
      title.setAttribute("data-i18n", "Analysis result|分析结果");
      title.textContent = t("Analysis result", "分析结果");
    }
    var pageLink = $("#result-page-link");
    if (pageLink) {
      pageLink.hidden = false;
      pageLink.href = "/task-center/";
      pageLink.setAttribute("data-i18n", "Open in Task Center|在任务中心打开");
      pageLink.textContent = t("Open in Task Center", "在任务中心打开");
    }
    var another = $("#run-another");
    if (another) {
      another.setAttribute("data-i18n", "Run another job|再运行一个任务");
      another.textContent = t("Run another job", "再运行一个任务");
    }
  }

  function showResultPanel(jobId) {
    var panel = $("#result-panel");
    if (!panel) return;
    state.exampleId = null;
    hideResumeTask();
    restoreWorkbenchChrome();
    updateJobIdDisplay(jobId);
    if (window.PVDB_tasks && typeof window.PVDB_tasks.track === "function") {
      window.PVDB_tasks.track(jobId, {
        service: "analyze", url: "/analyze/?jobID=" + encodeURIComponent(jobId)
      });
    }
    panel.hidden = false;
    var title = $("#result-title");
    if (title) title.textContent = t("Analysis result", "分析结果");
    var meta = $("#result-meta");
    if (meta) meta.textContent = t("Job ID: ", "任务 ID：") + jobId;
    var badge = $("#result-status-badge");
    if (badge) badge.textContent = "queued";
    setProgress(0);
    var stage = $("#result-stage");
    if (stage) stage.textContent = t("Checking job status…", "正在检查任务状态…");
    var err = $("#result-error");
    if (err) { err.hidden = true; clear(err); }
    var summary = $("#result-summary");
    if (summary) clear(summary);
    var blocks = $("#result-blocks");
    if (blocks) clear(blocks);
    var dl = $("#result-downloads");
    if (dl) { dl.hidden = true; clear(dl); }
    var pageLink = $("#result-page-link");
    if (pageLink) pageLink.href = "/task-center/?jobID=" + encodeURIComponent(jobId);
    var progressWrap = $("#result-progress-wrap");
    if (progressWrap) progressWrap.hidden = false;
  }

  function stopResultPolling() {
    if (state.resultTimer) {
      clearTimeout(state.resultTimer);
      state.resultTimer = null;
    }
  }

  function logResultError(message) {
    state.resultErrors += 1;
    if (state.resultErrors >= 5) {
      renderResultError(
        t(
          "Could not reach the job status endpoint after several attempts: ",
          "多次尝试后仍无法连接任务状态端点："
        ) + message,
        state.jobId
      );
    }
  }

  function resultTokenCurrent(jobId, gen) {
    return state.jobId === jobId && state.resultGeneration === gen;
  }

  async function startResultMode(jobId) {
    state.jobId = jobId;
    state.resultGeneration += 1;
    var gen = state.resultGeneration;
    state.resultStartedAt = Date.now();
    state.resultErrors = 0;
    state.resultStatus = "";
    stopResultPolling();
    showResultPanel(jobId);
    await pollJob(jobId, gen);
  }

  async function pollJob(jobId, gen) {
    if (gen == null) gen = state.resultGeneration;
    if (!resultTokenCurrent(jobId, gen)) return;
    if (Date.now() - state.resultStartedAt > RESULT_TIMEOUT_MS) {
      renderResultError(
        t(
          "The job is still not finished after 30 minutes. Open the Task Center lookup to check again: ",
          "任务在 30 分钟后仍未完成。请在任务中心重新检查："
        ),
        jobId
      );
      return;
    }
    var statusUrl = "/analyze/api/jobs/" + encodeURIComponent(jobId);
    var res;
    try {
      res = await fetch(statusUrl, { cache: "no-store" });
    } catch (err) {
      if (!resultTokenCurrent(jobId, gen)) return;
      logResultError((err && err.message) || String(err));
      if (state.resultErrors < 5) {
        state.resultTimer = setTimeout(function () { pollJob(jobId, gen); }, POLL_MS);
      }
      return;
    }
    if (!resultTokenCurrent(jobId, gen)) return;
    if (!res.ok) {
      var raw = "";
      try { raw = await res.text(); } catch (_) {}
      if (!resultTokenCurrent(jobId, gen)) return;
      var msg = "HTTP " + res.status;
      try {
        var parsedErr = raw ? JSON.parse(raw) : null;
        if (parsedErr && (parsedErr.error || parsedErr.message)) msg = parsedErr.error || parsedErr.message;
      } catch (_) {}
      if (res.status === 404) {
        renderResultError(
          t(
            "This job was not found on /analyze/api/jobs. It may belong to another tool (TaxaBLAST or Evolution) or have expired. ",
            "在 /analyze/api/jobs 上未找到该任务。它可能属于其他工具（TaxaBLAST 或 Evolution），或已过期。"
          ) + " (" + msg + ")",
          jobId
        );
      } else {
        renderResultError(t("The status request failed: ", "状态请求失败：") + msg, jobId);
      }
      return;
    }
    var data;
    try { data = await res.json(); } catch (err) {
      if (!resultTokenCurrent(jobId, gen)) return;
      renderResultError(t("Could not parse the status response.", "无法解析状态响应。"), jobId);
      return;
    }
    if (!resultTokenCurrent(jobId, gen)) return;
    state.resultErrors = 0;
    renderJobStatus(jobId, data);
    var status = String(data.status || data.state || "").toLowerCase();
    if (status === "done" || status === "complete") {
      await fetchAndRenderResult(jobId, gen);
      return;
    }
    if (status === "error" || status === "failed") {
      saveActiveJob({
        job_id: jobId, status: "error", message: data.message || data.error || "",
        updated: Date.now() / 1000, url: "/analyze/?jobID=" + encodeURIComponent(jobId)
      });
      renderResultError(
        t("The job failed: ", "任务失败：") + (data.message || data.error || t("unknown error", "未知错误")),
        jobId
      );
      var pw = $("#result-progress-wrap");
      if (pw) pw.hidden = true;
      if (window.PVDB_tasks && typeof window.PVDB_tasks.refresh === "function") {
        try { window.PVDB_tasks.refresh(); } catch (_) {}
      }
      return;
    }
    state.resultTimer = setTimeout(function () { pollJob(jobId, gen); }, POLL_MS);
  }

  function renderJobStatus(jobId, data) {
    state.resultStatus = String(data.status || data.state || "").toLowerCase();
    setStatusBadge(data.status || data.state);
    setResultMeta(jobId, data);
    setProgress(data.progress);
    var stage = $("#result-stage");
    if (stage) {
      var bits = [];
      if (data.stage) bits.push(String(data.stage));
      if (data.message) bits.push(String(data.message));
      if (data.progress !== undefined && data.progress !== null) {
        var p = Number(data.progress);
        if (Number.isFinite(p)) {
          if (p > 0 && p <= 1) p = p * 100;
          bits.push(Math.round(p) + "%");
        }
      }
      stage.textContent = bits.length ? bits.join(" · ") : t("Status: ", "状态：") + (data.status || "");
    }
    if (state.resultStatus === "done" || state.resultStatus === "complete") {
      setProgress(100);
    }
    saveActiveJob({
      job_id: jobId,
      title: data.title || undefined,
      status: state.resultStatus,
      progress: data.progress,
      stage: data.stage,
      message: data.message || data.error || undefined,
      created: data.created ? epochSeconds(data.created) : undefined,
      updated: Date.now() / 1000,
      url: "/analyze/?jobID=" + encodeURIComponent(jobId)
    });
  }

  async function fetchAndRenderResult(jobId, gen) {
    if (gen == null) gen = state.resultGeneration;
    if (!resultTokenCurrent(jobId, gen)) return;
    var url = "/analyze/api/jobs/" + encodeURIComponent(jobId) + "/result";
    var res;
    try { res = await fetch(url, { cache: "no-store" }); } catch (err) {
      if (!resultTokenCurrent(jobId, gen)) return;
      renderResultError(t("Could not fetch the result: ", "无法获取结果：") + ((err && err.message) || err), jobId);
      return;
    }
    if (!resultTokenCurrent(jobId, gen)) return;
    if (!res.ok) {
      var text = "";
      try { text = await res.text(); } catch (_) {}
      if (!resultTokenCurrent(jobId, gen)) return;
      renderResultError(t("The result is not ready (HTTP ", "结果尚未就绪（HTTP ") + res.status + "). " + text.slice(0, 200), jobId);
      return;
    }
    var payload;
    try { payload = await res.json(); } catch (err) {
      if (!resultTokenCurrent(jobId, gen)) return;
      renderResultError(t("Could not parse the result JSON.", "无法解析结果 JSON。"), jobId);
      return;
    }
    if (!resultTokenCurrent(jobId, gen)) return;
    var stage = $("#result-stage");
    if (stage) stage.textContent = t("Done.", "已完成。");
    setStatusBadge("done");
    setProgress(100);
    var pw = $("#result-progress-wrap");
    if (pw) pw.hidden = true;
    var err = $("#result-error");
    if (err) { err.hidden = true; clear(err); }
    saveActiveJob({
      job_id: jobId, status: "complete", progress: 100, stage: "done",
      updated: Date.now() / 1000, url: "/analyze/?jobID=" + encodeURIComponent(jobId)
    });
    renderResult(payload, jobId);
    if (window.PVDB_tasks && typeof window.PVDB_tasks.refresh === "function") {
      try { window.PVDB_tasks.refresh(); } catch (_) {}
    }
  }

  function resultHeading(titleEn, titleZh) {
    var h3 = h("h3", { text: titleEn });
    if (titleZh) h3.appendChild(h("span", { class: "wb-block-zh", lang: "zh-CN", text: titleZh }));
    return h3;
  }

  function addKV(container, pairs) {
    var filtered = pairs.filter(function (pair) {
      return pair[1] !== undefined && pair[1] !== null && pair[1] !== "";
    });
    if (!filtered.length) return false;
    var dl = h("dl", { class: "wb-kv" });
    filtered.forEach(function (pair) {
      dl.appendChild(h("dt", { text: pair[0] }));
      dl.appendChild(h("dd", { text: fmtValue(pair[1]) }));
    });
    container.appendChild(dl);
    return true;
  }

  function addTable(container, rows, preferredCols) {
    if (!Array.isArray(rows) || !rows.length) return false;
    var objects = rows.filter(function (r) { return r && typeof r === "object" && !Array.isArray(r); });
    if (!objects.length) {
      var ul = h("ul");
      rows.forEach(function (r) { ul.appendChild(h("li", { text: fmtValue(r) })); });
      container.appendChild(ul);
      return true;
    }
    var keys = [];
    (preferredCols || []).forEach(function (k) {
      if (rows.some(function (r) { return r && typeof r === "object" && Object.prototype.hasOwnProperty.call(r, k); })) keys.push(k);
    });
    rows.forEach(function (r) {
      if (r && typeof r === "object" && !Array.isArray(r)) {
        Object.keys(r).forEach(function (k) { if (keys.indexOf(k) === -1) keys.push(k); });
      }
    });
    if (!keys.length) {
      container.appendChild(h("pre", { text: JSON.stringify(rows, null, 2) }));
      return true;
    }
    var table = h("table", { class: "wb-block-table" });
    var thead = h("thead");
    var headRow = h("tr");
    keys.forEach(function (k) { headRow.appendChild(h("th", { text: String(k).replace(/_/g, " ") })); });
    thead.appendChild(headRow);
    table.appendChild(thead);
    var tbody = h("tbody");
    rows.forEach(function (r) {
      var tr = h("tr");
      keys.forEach(function (k) {
        var val = (r && typeof r === "object") ? getPath(r, k) : undefined;
        tr.appendChild(h("td", { text: fmtValue(val) }));
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    var wrap = h("div", { class: "wb-block-table-wrap" });
    wrap.appendChild(table);
    container.appendChild(wrap);
    return true;
  }

  function emptyNote(container, block) {
    if (block && block.withheld) {
      container.appendChild(h("div", {
        class: "wb-empty",
        text: t(
          "Lookups withheld for an uncertain sequence (not a classification).",
          "序列未确定，相关查询已暂不提供（并非分类结论）。"
        )
      }));
      return;
    }
    container.appendChild(h("div", {
      class: "wb-empty",
      text: t(
        "No record in local datasets; this is not evidence of absence.",
        "本地数据集中无记录；这不代表不存在。"
      )
    }));
  }

  function addBlockNote(container, block) {
    if (block && block.note) {
      container.appendChild(h("p", { class: "wb-note" }, h("b", { text: t("Note: ", "说明：") }), String(block.note)));
    }
  }

  function renderSummary(summary, container) {
    clear(container);
    container.appendChild(resultHeading(t("Summary", "摘要"), ""));
    if (summary === null || summary === undefined) {
      container.appendChild(h("p", { class: "wb-empty", text: t("No summary array was returned.", "未返回摘要数组。") }));
      return;
    }
    var rendered = false;
    if (Array.isArray(summary)) {
      if (!summary.length) {
        container.appendChild(h("p", { class: "wb-empty", text: t("No summary rows were returned.", "未返回摘要行。") }));
        return;
      }
      var allKeyValue = summary.every(function (row) {
        return row && typeof row === "object" && !Array.isArray(row) &&
          Object.prototype.hasOwnProperty.call(row, "key") && Object.prototype.hasOwnProperty.call(row, "value");
      });
      if (allKeyValue) {
        rendered = addTable(container, summary, ["key", "value"]);
      } else {
        rendered = addTable(container, summary, []);
      }
    } else if (typeof summary === "object") {
      var seqRows = Array.isArray(summary.rows) ? summary.rows : null;
      var scalarRows = Object.keys(summary).filter(function (k) {
        return k !== "rows" && !(summary[k] && typeof summary[k] === "object" && Array.isArray(summary[k]));
      }).map(function (k) { return { key: k, value: summary[k] }; });
      if (scalarRows.length) rendered = addTable(container, scalarRows, ["key", "value"]) || rendered;
      if (seqRows && seqRows.length) {
        container.appendChild(h("p", { class: "wb-subhead", text: t("Per-sequence summary", "逐序列摘要") }));
        rendered = addTable(container, seqRows, [
          "query_id", "status", "reason", "confidence", "length",
          "best_accession", "species_ictv", "species_ncbi",
          "kmer_containment", "aligned_identity_pct", "n_orfs"
        ]) || rendered;
      } else if (Array.isArray(summary.rows)) {
        rendered = true;
      }
    } else {
      container.appendChild(h("p", { text: fmtValue(summary) }));
      rendered = true;
    }
    if (!rendered) container.appendChild(h("p", { class: "wb-empty", text: t("No summary rows were returned.", "未返回摘要行。") }));
  }

  function renderBlockClassification(container, b) {
    b = b || {};
    var has = false;
    has = addKV(container, [
      [t("Query ID", "查询 ID"), b.query_id],
      [t("Status", "状态"), b.status],
      [t("Confidence", "置信度"), b.confidence]
    ]) || has;
    if (b.best_hit && typeof b.best_hit === "object") {
      has = addKV(container, [
        [t("Best accession", "最佳 accession"), b.best_hit.accession],
        [t("Species (ICTV)", "物种（ICTV）"), b.best_hit.species_ictv],
        [t("Species (NCBI)", "物种（NCBI）"), b.best_hit.species_ncbi],
        [t("Family", "科"), b.best_hit.family],
        [t("Genus", "属"), b.best_hit.genus],
        [t("Order", "目"), b.best_hit.order],
        [t("Reference length", "参考长度"), b.best_hit.length],
        [t("k-mer containment", "k-mer containment"), b.best_hit.kmer_containment]
      ]) || has;
    }
    if (Array.isArray(b.hits) && b.hits.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Ranked hits", "排序命中") }));
      has = addTable(container, b.hits, ["accession", "species_ictv", "species_ncbi", "family", "genus", "containment", "identity", "evalue"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if (!b.best_hit && (!Array.isArray(b.hits) || !b.hits.length)) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockAnnotation(container, b) {
    b = b || {};
    var has = addKV(container, [[t("Predicted ORFs", "预测 ORF 数"), b.n_orfs]]);
    var orfRows = Array.isArray(b.top_orfs) ? b.top_orfs : (Array.isArray(b.orfs) ? b.orfs : []);
    if (orfRows.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Top ORFs", "主要 ORF") }));
      has = addTable(container, orfRows, ["orf_id", "start", "end", "strand", "length_nt", "length_aa"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if (!orfRows.length) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockHostVector(container, b) {
    b = b || {};
    var has = false;
    if (Array.isArray(b.hosts) && b.hosts.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Hosts", "宿主") }));
      has = addTable(container, b.hosts, ["name", "count", "source"]) || has;
    }
    if (Array.isArray(b.vectors) && b.vectors.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Vectors", "媒介") }));
      has = addTable(container, b.vectors, ["name", "count", "source"]) || has;
    }
    if (Array.isArray(b.transmission) && b.transmission.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Transmission", "传播") }));
      has = addTable(container, b.transmission, ["vector", "mode", "evidence_doi"]) || has;
    }
    if (!has) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockSymptoms(container, b) {
    b = b || {};
    var has = addKV(container, [
      [t("Symptom photos", "症状照片"), b.photo_count],
      [t("Control records", "防控记录"), b.control_count]
    ]);
    if (Array.isArray(b.diseases) && b.diseases.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Disease entities", "疾病实体") }));
      has = addTable(container, b.diseases, ["id", "name", "symptoms"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if (!Array.isArray(b.diseases) || !b.diseases.length) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockQuarantine(container, b) {
    b = b || {};
    var has = addKV(container, [[t("Quarantine rows", "检疫记录数"), b.n_rows]]);
    if (Array.isArray(b.jurisdictions) && b.jurisdictions.length) {
      has = addTable(container, b.jurisdictions, ["iso3", "name", "status_group", "status_raw", "source_url"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if (!Array.isArray(b.jurisdictions) || !b.jurisdictions.length) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockPrimers(container, b) {
    b = b || {};
    var has = addKV(container, [
      [t("Primer pairs", "引物对数"), b.n_pairs],
      [t("Species key", "物种键"), b.species_key]
    ]);
    if (Array.isArray(b.rows) && b.rows.length) {
      has = addTable(container, b.rows, ["type", "fwd", "rev", "pair_id"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if (!Array.isArray(b.rows) || !b.rows.length) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockIdentity(container, b) {
    b = b || {};
    var has = addKV(container, [[t("Method", "方法"), b.method]]);
    if (Array.isArray(b.top_hits) && b.top_hits.length) {
      has = addTable(container, b.top_hits, ["accession", "species", "containment", "jaccard", "aligned_identity_pct"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if (!Array.isArray(b.top_hits) || !b.top_hits.length) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockPhylogeny(container, b) {
    b = b || {};
    var has = addKV(container, [
      [t("Method", "方法"), b.method],
      [t("Tips", "叶节点数"), Array.isArray(b.tips) ? b.tips.length : b.tips]
    ]);
    if (b.newick) {
      container.appendChild(h("pre", { text: String(b.newick) }));
      has = true;
    }
    if (Array.isArray(b.tips) && b.tips.length) {
      var pills = h("div", { class: "wb-pills" });
      b.tips.slice(0, 40).forEach(function (tip) { pills.appendChild(h("span", { class: "wb-pill", text: fmtValue(tip) })); });
      container.appendChild(pills);
      has = true;
    }
    if (!has || (!b.newick && !(Array.isArray(b.tips) && b.tips.length))) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderBlockEvidence(container, b) {
    b = b || {};
    var evCount = b.n_records !== undefined && b.n_records !== null ? b.n_records : b.count;
    var has = addKV(container, [[t("Evidence records", "证据记录数"), evCount]]);
    if (Array.isArray(b.records) && b.records.length) {
      has = addTable(container, b.records, ["id", "species", "dimension", "value", "quote", "source_url", "review_status"]) || has;
    }
    if (Array.isArray(b.sources) && b.sources.length) {
      container.appendChild(h("p", { class: "wb-subhead", text: t("Sources", "来源") }));
      has = addTable(container, b.sources, ["layer", "dataset", "version", "url", "n"]) || has;
    }
    if (!has) emptyNote(container, b);
    else if ((!Array.isArray(b.records) || !b.records.length) && (!Array.isArray(b.sources) || !b.sources.length)) emptyNote(container, b);
    addBlockNote(container, b);
  }

  function renderGenericBlock(container, b) {
    if (b === null || b === undefined) { emptyNote(container); return; }
    if (typeof b !== "object") { container.appendChild(h("p", { text: fmtValue(b) })); return; }
    var keys = Object.keys(b);
    if (!keys.length) { emptyNote(container); return; }
    var shown = false;
    keys.forEach(function (key) {
      var val = b[key];
      if (Array.isArray(val) && val.length && val.some(function (x) { return x && typeof x === "object" && !Array.isArray(x); })) {
        container.appendChild(h("p", { class: "wb-subhead", text: key.replace(/_/g, " ") }));
        shown = addTable(container, val, []) || shown;
      }
    });
    if (!shown) container.appendChild(h("pre", { text: JSON.stringify(b, null, 2) }));
  }

  var BLOCK_RENDERERS = {
    classification: renderBlockClassification,
    annotation: renderBlockAnnotation,
    host_vector: renderBlockHostVector,
    symptoms: renderBlockSymptoms,
    quarantine: renderBlockQuarantine,
    primers: renderBlockPrimers,
    identity: renderBlockIdentity,
    phylogeny: renderBlockPhylogeny,
    evidence: renderBlockEvidence
  };

  function renderBlocks(blocks, container) {
    clear(container);
    if (!blocks || typeof blocks !== "object") {
      emptyNote(container);
      return;
    }
    var keys = KNOWN_BLOCKS.filter(function (k) { return Object.prototype.hasOwnProperty.call(blocks, k); });
    Object.keys(blocks).forEach(function (k) { if (keys.indexOf(k) === -1) keys.push(k); });
    if (!keys.length) {
      emptyNote(container);
      return;
    }
    keys.forEach(function (key) {
      var block = blocks[key];
      var title = BLOCK_TITLES[key] || [String(key).replace(/_/g, " "), ""];
      var card = h("section", { class: "wb-block", dataset: { block: key } });
      card.appendChild(resultHeading(title[0], title[1]));
      var renderer = BLOCK_RENDERERS[key];
      if (renderer) renderer(card, block);
      else renderGenericBlock(card, block);
      container.appendChild(card);
    });
  }

  function renderManifest(manifest) {
    if (!manifest || typeof manifest !== "object" || !Object.keys(manifest).length) return null;
    var det = h("details", { class: "wb-advanced" });
    det.appendChild(h("summary", { text: t("Manifest (run metadata)", "Manifest（运行元数据）") }));
    det.appendChild(h("pre", { text: JSON.stringify(manifest, null, 2) }));
    return det;
  }

  function renderDownloads(jobId, example) {
    var wrap = $("#result-downloads");
    if (!wrap) return;
    clear(wrap);
    wrap.hidden = false;
    if (example) {
      wrap.appendChild(h("a", { href: example.base + "summary.tsv", download: "", text: t("Download summary.tsv", "下载 summary.tsv") }));
      wrap.appendChild(h("a", { href: example.base + "manifest.json", download: "", text: "manifest.json" }));
      wrap.appendChild(h("a", { href: example.base + "blocks.json", download: "", text: "blocks.json" }));
      wrap.appendChild(h("a", { href: example.inputUrl, download: "", text: t("Download input FASTA", "下载输入 FASTA") }));
      wrap.appendChild(h("a", { href: example.recordUrl + "#files", text: t("All example files and notes", "全部示例文件与说明") }));
      return;
    }
    var base = "/analyze/api/jobs/" + encodeURIComponent(jobId);
    wrap.appendChild(h("a", { href: base + "/download.zip", text: t("Download ZIP", "下载 ZIP") }));
    wrap.appendChild(h("a", { href: base + "/files/manifest.json", text: "manifest.json" }));
    wrap.appendChild(h("a", { href: base + "/files/summary.tsv", text: "summary.tsv" }));
    var pageLink = $("#result-page-link");
    if (pageLink) pageLink.href = "/task-center/?jobID=" + encodeURIComponent(jobId);
  }

  function renderResult(payload, jobId, example) {
    payload = payload || {};
    var summaryHost = $("#result-summary");
    if (summaryHost) {
      clear(summaryHost);
      var clsBlock = payload.blocks && payload.blocks.classification;
      if (clsBlock && clsBlock.status === "uncertain") {
        var banner = h("div", { class: "wb-alert wb-alert-info", role: "status" });
        banner.appendChild(h("strong", { text: t("Uncertain result. ", "未确定结果。") }));
        var reasonText = clsBlock.reason === "too_short"
          ? t("The sequence is shorter than the minimum length", "序列短于最小长度")
          : t("Best k-mer containment is below the threshold", "最佳 k-mer containment 低于阈值");
        banner.appendChild(document.createTextNode(t(
          reasonText + ". Species-specific host/vector, symptoms, quarantine, primers and evidence lookups were withheld; a best hit, if shown, is only a similarity suggestion and not a classification.",
          reasonText + "。物种相关的宿主/媒介、症状、检疫、引物与证据查询已暂不提供；即使显示了最佳命中，也仅为相似性建议，并非分类结论。"
        )));
      }
      renderSummary(payload.summary, summaryHost);
      if (banner) summaryHost.insertBefore(banner, summaryHost.firstChild);
      var manifestEl = renderManifest(payload.manifest);
      if (manifestEl) summaryHost.appendChild(manifestEl);
    }
    var blocksHost = $("#result-blocks");
    if (blocksHost) renderBlocks(payload.blocks, blocksHost);
    renderDownloads(jobId, example || null);
    var panel = $("#result-panel");
    if (panel && typeof panel.scrollIntoView === "function") {
      try { panel.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (_) {}
    }
  }

  function showPublicExamplePanel(example) {
    var panel = $("#result-panel");
    if (!panel) return;
    hideResumeTask();
    state.resultGeneration += 1;
    state.exampleId = example.id;
    state.jobId = null;
    state.resultStatus = "saved";
    state.resultErrors = 0;
    stopResultPolling();
    panel.hidden = false;
    var chip = document.querySelector(".wb-jobid-chip");
    if (chip) chip.hidden = true;
    updateJobIdDisplay("");
    var eyebrow = $("#result-panel .wb-eyebrow");
    if (eyebrow) {
      eyebrow.setAttribute("data-i18n", "COMPLETED PUBLIC EXAMPLE|已完成的公开示例");
      eyebrow.textContent = t("COMPLETED PUBLIC EXAMPLE", "已完成的公开示例");
    }
    var title = $("#result-title");
    if (title) {
      title.setAttribute("data-i18n", example.titleEn + "|" + example.titleZh);
      title.textContent = t(example.titleEn, example.titleZh);
    }
    var meta = $("#result-meta");
    if (meta) meta.textContent = t("Fixed snapshot · loading metadata…", "固定快照 · 正在读取元数据…");
    setStatusBadge("saved");
    var pwrap = $("#result-progress-wrap");
    if (pwrap) pwrap.hidden = true;
    var err = $("#result-error");
    if (err) { err.hidden = true; clear(err); }
    var summary = $("#result-summary");
    if (summary) clear(summary);
    var blocks = $("#result-blocks");
    if (blocks) clear(blocks);
    var dl = $("#result-downloads");
    if (dl) { dl.hidden = true; clear(dl); }
    var pageLink = $("#result-page-link");
    if (pageLink) {
      pageLink.hidden = false;
      pageLink.href = example.recordUrl;
      pageLink.setAttribute("data-i18n", "Open the public example record|打开公开示例说明");
      pageLink.textContent = t("Open the public example record", "打开公开示例说明");
    }
    var another = $("#run-another");
    if (another) {
      another.setAttribute("data-i18n", "Start a new analysis|开始新的分析");
      another.textContent = t("Start a new analysis", "开始新的分析");
    }
  }

  function renderPublicExampleMeta(payload, manifest) {
    var meta = $("#result-meta");
    if (!meta) return;
    var bits = [];
    if (payload.generated) bits.push(t("Snapshot: ", "快照：") + formatTime(payload.generated));
    if (payload.data_version) bits.push(t("Data version: ", "数据版本：") + payload.data_version);
    if (payload.engine_version) bits.push(t("Engine: ", "引擎：") + payload.engine_version);
    if (manifest && manifest.files) bits.push(t("Files: ", "文件数：") + Object.keys(manifest.files).length);
    bits.push(t("Read-only public example; no job was submitted.", "只读公开示例；未提交任何任务。"));
    meta.textContent = bits.join(" · ");
  }

  async function loadPublicExample(example) {
    showPublicExamplePanel(example);
    var gen = state.resultGeneration;
    function exampleCurrent() {
      return state.resultGeneration === gen && state.exampleId === example.id;
    }
    try {
      var responses = await Promise.all([
        fetch(example.base + "blocks.json", { cache: "no-store" }),
        fetch(example.base + "manifest.json", { cache: "no-store" })
      ]);
      if (!exampleCurrent()) return;
      if (!responses[0].ok) throw new Error("blocks.json: HTTP " + responses[0].status);
      if (!responses[1].ok) throw new Error("manifest.json: HTTP " + responses[1].status);
      var payload = await responses[0].json();
      var manifest = await responses[1].json();
      if (!exampleCurrent()) return;
      if (!payload || typeof payload !== "object" || !payload.blocks || typeof payload.blocks !== "object") {
        throw new Error(t("Invalid public example payload.", "公开示例数据格式无效。"));
      }
      payload.manifest = manifest;
      renderPublicExampleMeta(payload, manifest);
      renderResult(payload, null, example);
    } catch (err) {
      if (!exampleCurrent()) return;
      renderResultError(t("Could not load the public example: ", "无法加载公开示例：") + ((err && err.message) || err), null);
    }
  }

  function resetFromResult() {
    stopResultPolling();
    state.resultGeneration += 1;
    state.jobId = null;
    state.exampleId = null;
    state.resultStatus = "";
    clearActiveJob();
    hideResumeTask();
    restoreWorkbenchChrome();
    updateJobIdDisplay("");
    var panel = $("#result-panel");
    if (panel) panel.hidden = true;
    try {
      if (window.history && window.history.replaceState) {
        window.history.replaceState({}, "", window.location.pathname);
      }
    } catch (_) {}
    clearSubmitMessages();
    clear($("#result-error"));
    clear($("#result-summary"));
    clear($("#result-blocks"));
    clear($("#result-downloads"));
    var ta = $("#fasta-input");
    if (ta) {
      try { ta.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (_) {}
      ta.focus();
    }
  }

  /* ------------------------------------------------------------ boot */

  function showSchemaError(err) {
    var box = $("#schema-error");
    if (box) {
      box.hidden = false;
      var detail = h("div", { class: "wb-muted", text: String((err && err.message) || err || "") });
      box.appendChild(detail);
    }
    var list = $("#tool-list");
    if (list) clear(list);
    var label = $("#submit-label");
    if (label) label.textContent = t("Workbench unavailable", "工作台不可用");
    var btn = $("#submit-btn");
    if (btn) btn.disabled = true;
  }

  async function loadSchema() {
    try {
      var res = await fetch(SCHEMA_URL, { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      var data = await res.json();
      if (!data || !Array.isArray(data.tools) || !data.tools.length) {
        throw new Error("invalid analysis_tools.json");
      }
      state.schema = data;
      state.tools = data.tools.slice().sort(function (a, b) {
        return (Number(a.order) || 0) - (Number(b.order) || 0) || String(a.id).localeCompare(String(b.id));
      });
      renderToolList();
      var requested = "";
      try { requested = new URLSearchParams(window.location.search).get("tool") || ""; } catch (_) {}
      var preset = requested ? state.tools.filter(function (x) { return x.id === requested; })[0] : null;
      if (preset) {
        selectTool(preset.id, true);
      } else {
        state.selectedId = null;
        renderToolDescription(null);
        renderParams(null);
        updateProteinToggle(null);
        validateAndUpdate();
      }
    } catch (err) {
      showSchemaError(err);
    }
  }

  function bindEvents() {
    var ta = $("#fasta-input");
    if (ta) {
      ta.addEventListener("input", function () {
        state.touched = true;
        clearSubmitMessages();
        validateAndUpdate();
      });
    }
    var file = $("#fasta-file");
    if (file) file.addEventListener("change", handleFileChange);
    var loadBtn = $("#load-example");
    if (loadBtn) loadBtn.addEventListener("click", loadExample);
    var clearBtn = $("#clear-input");
    if (clearBtn) clearBtn.addEventListener("click", clearInput);
    var resetBtn = $("#reset-defaults");
    if (resetBtn) resetBtn.addEventListener("click", resetDefaults);
    var protein = $("#protein-toggle");
    if (protein) {
      protein.addEventListener("change", function () {
        state.proteinInput = !!protein.checked;
        state.touched = true;
        validateAndUpdate();
      });
    }
    var form = $("#wizard");
    if (form) form.addEventListener("submit", onSubmit);
    var another = $("#run-another");
    if (another) another.addEventListener("click", resetFromResult);
    var copyJob = $("#copy-jobid");
    if (copyJob) {
      copyJob.addEventListener("click", function () {
        var id = state.jobId || "";
        if (!id) return;
        copyText(id).then(function (ok) {
          copyJob.textContent = ok ? t("Copied", "已复制") : t("Copy failed", "复制失败");
          setTimeout(function () {
            copyJob.textContent = t("Copy ID", "复制 ID");
          }, 1400);
        });
      });
    }
    var resumeClose = $("#resume-task-close");
    if (resumeClose) {
      resumeClose.addEventListener("click", function () {
        clearActiveJob();
        hideResumeTask();
      });
    }
  }

  function boot() {
    bindEvents();
    document.addEventListener("pvdb:langchange", function () {
      if (!state.schema) return;
      renderToolList();
      if (state.selectedId) {
        selectTool(state.selectedId, true);
      } else {
        renderToolDescription(null);
        renderParams(null);
        updateProteinToggle(null);
        validateAndUpdate();
      }
      if (state.exampleId && PUBLIC_EXAMPLES[state.exampleId]) {
        loadPublicExample(PUBLIC_EXAMPLES[state.exampleId]);
      }
      updateSubmitButton();
    });
    loadSchema();
    var params = new URLSearchParams(window.location.search);
    var jobId = params.get("jobID") || params.get("jobid");
    var exampleKey = params.get("example") || "";
    var publicExample = exampleKey && PUBLIC_EXAMPLES[exampleKey] ? PUBLIC_EXAMPLES[exampleKey] : null;
    if (jobId && validJobId(jobId)) {
      startResultMode(jobId);
    } else if (publicExample) {
      loadPublicExample(publicExample);
    } else {
      var panel = $("#result-panel");
      if (panel) panel.hidden = true;
      var saved = loadActiveJob();
      if (saved && jobIsFresh(saved)) {
        var st = String(saved.status || "").toLowerCase();
        if (st === "queued" || st === "running" || st === "loading") {
          try {
            window.history.replaceState({}, "", "/analyze/?jobID=" + encodeURIComponent(saved.job_id));
          } catch (_) {}
          startResultMode(saved.job_id);
        } else {
          showResumeTask(saved);
        }
      }
    }
    renderStats(state.validation);
    updateSubmitButton();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.PVDBAnalyze = {
    state: state,
    parseFasta: parseFasta,
    copyText: copyText,
    getPath: getPath,
    startResultMode: startResultMode,
    loadPublicExample: loadPublicExample,
    resetFromResult: resetFromResult,
    collectParams: collectParams
  };
})();
