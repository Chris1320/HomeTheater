(() => {
  "use strict";

  const state = {
    libraries: [],
    services: null,
    activeLibId: null,
    activeLibDetail: null,
    activeItemDetail: null,
    filter: "all",
    search: "",
    pendingPlanId: null,
    pendingPlan: null,
    pendingPlanRequest: null,
    nfoContext: { path: "", rootTag: "movie", itemId: null, unitId: null, mode: "structured" },
    tagsContext: { path: "" },
    renameContext: { itemId: null, unitId: null },
    scanningAll: false,
    busy: false,
  };

  const els = {
    toastStack: document.getElementById("toast-stack"),
    progressBanner: document.getElementById("progress-banner"),
    progressPhase: document.getElementById("progress-phase"),
    progressMessage: document.getElementById("progress-message"),
    progressCount: document.getElementById("progress-count"),
    progressTrack: document.getElementById("progress-track"),
    progressFill: document.getElementById("progress-fill"),
    serviceStatus: document.getElementById("service-status"),
    libraryList: document.getElementById("library-list"),
    libraryStats: document.getElementById("library-stats"),
    activeLibTitle: document.getElementById("active-library-title"),
    activeLibPath: document.getElementById("active-library-path"),
    btnRescanAll: document.getElementById("btn-rescan-all"),
    btnRescanLib: document.getElementById("btn-rescan-lib"),
    btnFixLib: document.getElementById("btn-fix-lib"),
    btnRefreshJf: document.getElementById("btn-refresh-jellyfin"),
    searchInput: document.getElementById("search-input"),
    itemList: document.getElementById("item-list"),
    itemCountBadge: document.getElementById("item-count-badge"),
    detailEmpty: document.getElementById("detail-empty"),
    detailContent: document.getElementById("detail-content"),
    confirmDialog: document.getElementById("confirm-dialog"),
    confirmScope: document.getElementById("confirm-scope"),
    confirmWarnings: document.getElementById("confirm-warnings"),
    confirmActions: document.getElementById("confirm-actions"),
    confirmToolbar: document.getElementById("confirm-toolbar"),
    confirmSelectAll: document.getElementById("confirm-select-all"),
    confirmSelectNone: document.getElementById("confirm-select-none"),
    confirmSelectedCount: document.getElementById("confirm-selected-count"),
    confirmRefreshJf: document.getElementById("confirm-refresh-jf"),
    confirmCloseX: document.getElementById("confirm-close-x"),
    confirmApplyBtn: document.getElementById("confirm-apply-btn"),
    nfoDialog: document.getElementById("nfo-dialog"),
    nfoPathLabel: document.getElementById("nfo-path-label"),
    nfoStructuredPanel: document.getElementById("nfo-structured-panel"),
    nfoRawPanel: document.getElementById("nfo-raw-panel"),
    nfoRawTextarea: document.getElementById("nfo-raw-textarea"),
    nfoDiffPreview: document.getElementById("nfo-diff-preview"),
    nfoCloseX: document.getElementById("nfo-close-x"),
    nfoCancelBtn: document.getElementById("nfo-cancel-btn"),
    nfoPreviewBtn: document.getElementById("nfo-preview-btn"),
    nfoSaveBtn: document.getElementById("nfo-save-btn"),
    nfoPopulateBtn: document.getElementById("btn-nfo-populate"),
    renameDialog: document.getElementById("rename-dialog"),
    renameDirInput: document.getElementById("rename-dir-input"),
    renameStemInput: document.getElementById("rename-stem-input"),
    renameCloseX: document.getElementById("rename-close-x"),
    renameCancelBtn: document.getElementById("rename-cancel-btn"),
    renamePreviewBtn: document.getElementById("rename-preview-btn"),
    tagsDialog: document.getElementById("tags-dialog"),
    tagsPathLabel: document.getElementById("tags-path-label"),
    tagsCloseX: document.getElementById("tags-close-x"),
    tagsCancelBtn: document.getElementById("tags-cancel-btn"),
    tagsSaveBtn: document.getElementById("tags-save-btn"),
  };

  function refreshIcons() {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      window.lucide.createIcons();
    }
  }

  function makeIcon(name, cls = "w-3.5 h-3.5") {
    const i = document.createElement("i");
    i.setAttribute("data-lucide", name);
    i.setAttribute("aria-hidden", "true");
    i.className = `${cls} shrink-0`;
    return i;
  }

  function libraryIconName(mediaType) {
    if (mediaType === "radarr") return "film";
    if (mediaType === "sonarr") return "tv";
    if (mediaType === "music") return "disc-3";
    if (mediaType === "music-videos") return "music-2";
    if (mediaType === "youtube") return "youtube";
    return "folder";
  }

  function setupLightDismissFallback() {
    if ("closedBy" in HTMLDialogElement.prototype) return;
    const isOutside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = isOutside(e, dialog);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && isOutside(e, dialog)) dialog.close();
      });
    }
  }

  function showNotice(message, kind = "info") {
    const toast = document.createElement("div");
    const theme =
      kind === "error"
        ? "bg-red-950/95 border-red-500/40 text-red-100"
        : kind === "ok"
        ? "bg-emerald-950/95 border-emerald-500/40 text-emerald-100"
        : "bg-slate-900/95 border-sky-500/40 text-sky-100";
    toast.className = `pointer-events-auto rounded-xl border shadow-2xl px-3.5 py-2.5 text-xs flex items-start gap-2.5 ${theme}`;

    const iconName =
      kind === "error" ? "alert-circle" : kind === "ok" ? "check-circle-2" : "info";
    toast.appendChild(makeIcon(iconName, "w-4 h-4 mt-0.5"));

    const text = document.createElement("span");
    text.className = "flex-1 leading-relaxed break-words";
    text.textContent = message;
    toast.appendChild(text);

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "opacity-70 hover:opacity-100 shrink-0";
    closeBtn.setAttribute("aria-label", "Dismiss notification");
    closeBtn.appendChild(makeIcon("x", "w-3.5 h-3.5"));
    closeBtn.addEventListener("click", () => toast.remove());
    toast.appendChild(closeBtn);

    els.toastStack.appendChild(toast);
    refreshIcons();

    if (kind !== "error") {
      window.setTimeout(() => toast.remove(), 5000);
    }
  }

  function clearNotice() {
    els.toastStack.replaceChildren();
  }

  function showProgress(evt) {
    const phase = String((evt && evt.phase) || "scan").toUpperCase();
    const message = (evt && evt.message) || "Working...";
    const current = Number((evt && evt.current) || 0);
    const total = Number((evt && evt.total) || 0);

    els.progressBanner.hidden = false;
    els.progressPhase.textContent = phase;
    els.progressMessage.textContent = message;

    if (total > 0) {
      const clamped = Math.max(0, Math.min(current, total));
      const pct = Math.min(100, Math.round((clamped / total) * 100));
      els.progressCount.textContent = `${clamped} / ${total} (${pct}%)`;
      els.progressFill.classList.remove("progress-indeterminate");
      els.progressFill.style.width = `${pct}%`;
      els.progressTrack.setAttribute("aria-valuenow", String(pct));
    } else {
      els.progressCount.textContent = "Working...";
      els.progressFill.classList.add("progress-indeterminate");
      els.progressTrack.removeAttribute("aria-valuenow");
    }
  }

  function hideProgress() {
    els.progressBanner.hidden = true;
    els.progressFill.classList.remove("progress-indeterminate");
    els.progressFill.style.width = "0%";
    els.progressCount.textContent = "";
    els.progressTrack.setAttribute("aria-valuenow", "0");
  }

  function updateActionButtons() {
    els.btnRescanAll.disabled = state.busy || state.scanningAll;
    els.btnRescanLib.disabled = state.busy || state.scanningAll || !state.activeLibId;
    els.btnFixLib.disabled = state.busy || !state.activeLibId;
  }

  function setBusy(isBusy) {
    state.busy = isBusy;
    updateActionButtons();
  }

  async function streamPost(url, payload, onProgress, onEvent = null) {
    const res = await fetch(url, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    });
    if (!res.ok) {
      let message = `HTTP ${res.status}`;
      try {
        const errData = await res.json();
        if (errData && errData.error) message = errData.error;
      } catch {
        // Fallback to HTTP status message.
      }
      throw new Error(message);
    }
    if (!res.body) {
      throw new Error("Streaming response body is unavailable.");
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let donePayload = null;
    let streamError = null;

    const processBlock = (block) => {
      if (!block.trim()) return;
      let eventName = "message";
      const dataLines = [];
      for (const rawLine of block.split(/\r?\n/)) {
        if (rawLine.startsWith(":")) continue;
        if (rawLine.startsWith("event:")) {
          eventName = rawLine.slice(6).trim();
        } else if (rawLine.startsWith("data:")) {
          dataLines.push(rawLine.slice(5).trim());
        }
      }
      if (dataLines.length === 0) return;
      const data = JSON.parse(dataLines.join("\n"));
      if (eventName === "progress") {
        if (onProgress) onProgress(data);
      } else if (eventName === "done") {
        donePayload = data;
      } else if (eventName === "error") {
        streamError = new Error(data.error || "Stream failed.");
      } else if (onEvent) {
        onEvent(eventName, data);
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (value) {
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split(/\r?\n\r?\n/);
        buffer = parts.pop() || "";
        for (const part of parts) processBlock(part);
      }
      if (done) break;
    }
    buffer += decoder.decode();
    if (buffer.trim()) processBlock(buffer);
    if (streamError) throw streamError;
    if (donePayload === null) throw new Error("Stream ended without a final result.");
    return donePayload;
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function makePill(text, variant = "neutral", iconName = null) {
    const styles = {
      ok: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
      warn: "bg-amber-500/15 text-amber-300 border-amber-500/30",
      err: "bg-red-500/15 text-red-300 border-red-500/30",
      info: "bg-sky-500/15 text-sky-300 border-sky-500/30",
      indigo: "bg-indigo-500/15 text-indigo-300 border-indigo-400/30",
      neutral: "bg-slate-800/80 text-slate-300 border-slate-700/80",
    };
    const span = document.createElement("span");
    span.className = `inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${styles[variant] || styles.neutral}`;
    if (iconName) span.appendChild(makeIcon(iconName, "w-3 h-3"));
    span.appendChild(document.createTextNode(text));
    return span;
  }

  function normalizeSlashes(p) {
    return String(p || "").replaceAll("\\", "/");
  }

  function toRelativeDisplayPath(rawPath) {
    const normalized = normalizeSlashes(rawPath);
    const libPath = state.activeLibDetail && state.activeLibDetail.path;
    if (!libPath) return normalized;
    const libRoot = normalizeSlashes(libPath).replace(/\/+$/, "");
    if (!libRoot) return normalized;
    const prefix = `${libRoot}/`;
    const isWindowsDrive = /^[a-z]:\//i.test(libRoot);
    const matches = isWindowsDrive
      ? normalized.toLowerCase().startsWith(prefix.toLowerCase())
      : normalized.startsWith(prefix);
    return matches ? normalized.slice(prefix.length) : normalized;
  }

  function splitParentAndName(p) {
    const normalized = normalizeSlashes(p).replace(/\/+$/, "");
    const idx = normalized.lastIndexOf("/");
    if (idx === -1) return { parent: "", name: normalized };
    return { parent: normalized.slice(0, idx), name: normalized.slice(idx + 1) };
  }

  function resolveSyncPaths(action) {
    const oldPath = normalizeSlashes(action.src || "");
    const dst = normalizeSlashes(action.dst || "");
    if (!dst.includes("/") && oldPath.includes("/")) {
      const { parent } = splitParentAndName(oldPath);
      return { oldPath, newPath: `${parent}/${dst}` };
    }
    return { oldPath, newPath: dst };
  }

  function describeAction(action) {
    const type = action.action_type;
    if (type === "move_file") {
      const srcParts = splitParentAndName(action.src || "");
      const dstParts = splitParentAndName(action.dst || "");
      if (srcParts.parent === dstParts.parent) {
        if (action.fix_kind === "rename_thumb") {
          return { label: "Rename thumbnail", badge: "RENAME", variant: "info", icon: "image" };
        }
        return { label: "Rename file", badge: "RENAME", variant: "info", icon: "file-pen-line" };
      }
      if (srcParts.name === dstParts.name) {
        return { label: "Move file", badge: "MOVE", variant: "info", icon: "folder-input" };
      }
      return { label: "Move & rename file", badge: "MOVE", variant: "info", icon: "folder-input" };
    }
    if (type === "rename_dir") {
      const srcParts = splitParentAndName(action.src || "");
      const dstParts = splitParentAndName(action.dst || "");
      if (srcParts.parent === dstParts.parent) {
        return { label: "Rename folder", badge: "FOLDER", variant: "indigo", icon: "folder-pen" };
      }
      return { label: "Move folder", badge: "FOLDER", variant: "indigo", icon: "folder-input" };
    }
    if (type === "delete_file") {
      return { label: "Delete file", badge: "DELETE", variant: "err", icon: "trash-2" };
    }
    if (type === "write_audio_tags") {
      return { label: "Update audio tags", badge: "TAGS", variant: "ok", icon: "tag" };
    }
    if (type === "write_nfo") {
      const preview = action.xml_preview || "";
      const isNew = preview.includes("--- /dev/null") || !/^-(?!--)/m.test(preview);
      return { label: isNew ? "Create NFO" : "Update NFO", badge: "NFO", variant: "ok", icon: "file-code-2" };
    }
    if (type === "sync_sonarr_path") {
      const label = action.remote_id != null ? `Sync Sonarr path (#${action.remote_id})` : "Sync Sonarr path";
      return { label, badge: "SONARR", variant: "indigo", icon: "refresh-cw" };
    }
    if (type === "sync_radarr_path") {
      const label = action.remote_id != null ? `Sync Radarr path (#${action.remote_id})` : "Sync Radarr path";
      return { label, badge: "RADARR", variant: "indigo", icon: "refresh-cw" };
    }
    if (type === "refresh_jellyfin") {
      return { label: "Refresh Jellyfin", badge: "JELLYFIN", variant: "indigo", icon: "sparkles" };
    }
    return {
      label: action.description || type,
      badge: String(type || "ACTION").toUpperCase(),
      variant: "neutral",
      icon: "wrench",
    };
  }

  function pushSegment(list, type, text) {
    if (!text) return;
    if (list.length > 0 && list[list.length - 1].type === type) {
      list[list.length - 1].text += text;
    } else {
      list.push({ type, text });
    }
  }

  function computeCharDiff(oldStr, newStr) {
    const oldChars = Array.from(oldStr || "");
    const newChars = Array.from(newStr || "");
    const oldLen = oldChars.length;
    const newLen = newChars.length;
    const minLen = Math.min(oldLen, newLen);

    let prefixLen = 0;
    while (prefixLen < minLen && oldChars[prefixLen] === newChars[prefixLen]) {
      prefixLen += 1;
    }

    let suffixLen = 0;
    while (
      suffixLen < minLen - prefixLen &&
      oldChars[oldLen - 1 - suffixLen] === newChars[newLen - 1 - suffixLen]
    ) {
      suffixLen += 1;
    }

    const prefix = prefixLen > 0 ? oldChars.slice(0, prefixLen).join("") : "";
    const suffix = suffixLen > 0 ? oldChars.slice(oldLen - suffixLen).join("") : "";
    const a = oldChars.slice(prefixLen, oldLen - suffixLen);
    const b = newChars.slice(prefixLen, newLen - suffixLen);
    const m = a.length;
    const n = b.length;

    const oldSegs = [];
    const newSegs = [];
    pushSegment(oldSegs, "eq", prefix);
    pushSegment(newSegs, "eq", prefix);

    if (m === 0 && n > 0) {
      pushSegment(newSegs, "add", b.join(""));
    } else if (n === 0 && m > 0) {
      pushSegment(oldSegs, "del", a.join(""));
    } else if (m > 0 && n > 0) {
      if (m * n <= 60000) {
        const stride = n + 1;
        const dp = new Int32Array((m + 1) * stride);
        for (let i = m - 1; i >= 0; i -= 1) {
          for (let j = n - 1; j >= 0; j -= 1) {
            if (a[i] === b[j]) {
              dp[i * stride + j] = dp[(i + 1) * stride + (j + 1)] + 1;
            } else {
              const down = dp[(i + 1) * stride + j];
              const right = dp[i * stride + (j + 1)];
              dp[i * stride + j] = down >= right ? down : right;
            }
          }
        }
        let i = 0;
        let j = 0;
        while (i < m && j < n) {
          if (a[i] === b[j]) {
            pushSegment(oldSegs, "eq", a[i]);
            pushSegment(newSegs, "eq", b[j]);
            i += 1;
            j += 1;
          } else if (dp[(i + 1) * stride + j] >= dp[i * stride + (j + 1)]) {
            pushSegment(oldSegs, "del", a[i]);
            i += 1;
          } else {
            pushSegment(newSegs, "add", b[j]);
            j += 1;
          }
        }
        while (i < m) {
          pushSegment(oldSegs, "del", a[i]);
          i += 1;
        }
        while (j < n) {
          pushSegment(newSegs, "add", b[j]);
          j += 1;
        }
      } else {
        pushSegment(oldSegs, "del", a.join(""));
        pushSegment(newSegs, "add", b.join(""));
      }
    }

    pushSegment(oldSegs, "eq", suffix);
    pushSegment(newSegs, "eq", suffix);
    return { oldSegs, newSegs };
  }

  function appendDiffSegments(parentEl, segments) {
    for (const seg of segments) {
      if (seg.type === "eq") {
        parentEl.appendChild(document.createTextNode(seg.text));
      } else {
        const span = document.createElement("span");
        span.className = seg.type === "del" ? "diff-char-del" : "diff-char-add";
        span.textContent = seg.text;
        parentEl.appendChild(span);
      }
    }
  }

  function renderPathDiff(oldText, newText) {
    const container = document.createElement("div");
    container.className = "git-diff";

    const makeRow = (kind, sign, segments) => {
      const row = document.createElement("div");
      row.className = `git-diff-row ${kind}`;
      const gutter = document.createElement("span");
      gutter.className = "git-diff-gutter";
      gutter.setAttribute("aria-hidden", "true");
      gutter.textContent = sign;
      const code = document.createElement("div");
      code.className = "git-diff-code";
      appendDiffSegments(code, segments);
      row.append(gutter, code);
      return row;
    };

    if (oldText && newText) {
      const { oldSegs, newSegs } = computeCharDiff(oldText, newText);
      container.append(
        makeRow("is-del", "-", oldSegs),
        makeRow("is-add", "+", newSegs)
      );
    } else if (oldText) {
      container.appendChild(makeRow("is-del", "-", [{ type: "del", text: oldText }]));
    } else if (newText) {
      container.appendChild(makeRow("is-add", "+", [{ type: "add", text: newText }]));
    }
    return container;
  }

  function renderDiffLines(preEl, diffText) {
    const code = preEl.querySelector("code");
    code.replaceChildren();
    const text = diffText || "(no changes)";
    const lines = text.split("\n");
    const isDelLine = (l) => l.startsWith("-") && !l.startsWith("---");
    const isAddLine = (l) => l.startsWith("+") && !l.startsWith("+++");

    let i = 0;
    while (i < lines.length) {
      if (isDelLine(lines[i])) {
        let delEnd = i;
        while (delEnd < lines.length && isDelLine(lines[delEnd])) delEnd += 1;
        let addEnd = delEnd;
        while (addEnd < lines.length && isAddLine(lines[addEnd])) addEnd += 1;

        const delCount = delEnd - i;
        const addCount = addEnd - delEnd;
        if (addCount === delCount && addCount > 0) {
          const pairs = [];
          for (let j = 0; j < delCount; j += 1) {
            pairs.push(computeCharDiff(lines[i + j].slice(1), lines[delEnd + j].slice(1)));
          }
          for (let j = 0; j < delCount; j += 1) {
            const span = document.createElement("span");
            span.className = "diff-line diff-del";
            span.appendChild(document.createTextNode("-"));
            appendDiffSegments(span, pairs[j].oldSegs);
            code.appendChild(span);
          }
          for (let j = 0; j < addCount; j += 1) {
            const span = document.createElement("span");
            span.className = "diff-line diff-add";
            span.appendChild(document.createTextNode("+"));
            appendDiffSegments(span, pairs[j].newSegs);
            code.appendChild(span);
          }
          i = addEnd;
          continue;
        }
      }

      const line = lines[i];
      const span = document.createElement("span");
      let cls = "diff-line text-slate-300";
      if (isAddLine(line)) cls = "diff-line diff-add";
      else if (isDelLine(line)) cls = "diff-line diff-del";
      else if (line.startsWith("@@") || line.startsWith("+++") || line.startsWith("---")) {
        cls = "diff-line diff-hunk";
      }
      span.className = cls;
      span.textContent = line || " ";
      code.appendChild(span);
      i += 1;
    }
  }

  function renderServices() {
    els.serviceStatus.replaceChildren();
    if (!state.services) return;
    for (const name of ["sonarr", "radarr", "jellyfin"]) {
      const info = state.services[name];
      const label = name.charAt(0).toUpperCase() + name.slice(1);
      const ok = Boolean(info && info.configured);
      els.serviceStatus.appendChild(
        makePill(
          ok ? `${label}: Connected` : `${label}: Offline`,
          ok ? "ok" : "warn",
          ok ? "check-circle-2" : "alert-triangle"
        )
      );
    }
    els.btnRefreshJf.disabled = !(state.services.jellyfin && state.services.jellyfin.configured);
    refreshIcons();
  }

  function renderLibraries() {
    els.libraryList.replaceChildren();
    for (const lib of state.libraries) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      const active = lib.id === state.activeLibId;
      const isScanned = Boolean(lib.scanned_at);
      const isDisabled = !isScanned && state.scanningAll;
      btn.type = "button";
      btn.disabled = isDisabled;
      btn.className =
        "w-full text-left rounded-xl p-2.5 border transition flex flex-col gap-2 " +
        (active
          ? "bg-indigo-500/15 border-indigo-400/50 text-white shadow-inner"
          : isDisabled
          ? "bg-transparent border-transparent text-slate-400 opacity-60 cursor-wait"
          : "bg-transparent border-transparent hover:bg-slate-800/70 text-slate-200");
      btn.addEventListener("click", () => selectLibrary(lib.id));

      const top = document.createElement("div");
      top.className = "flex items-center justify-between gap-2";
      const left = document.createElement("div");
      left.className = "flex items-center gap-2 min-w-0";
      left.appendChild(
        makeIcon(libraryIconName(lib.media_type), active ? "w-4 h-4 text-indigo-300" : "w-4 h-4 text-slate-400")
      );
      const name = document.createElement("span");
      name.className = "text-sm font-semibold truncate";
      name.textContent = lib.name;
      left.appendChild(name);
      top.append(left, makePill(lib.media_type, "neutral"));

      const counts = document.createElement("div");
      counts.className = "flex flex-wrap gap-1.5 pl-6";
      if (!isScanned) {
        counts.appendChild(
          makePill(
            state.scanningAll ? "Scanning..." : "Not scanned",
            state.scanningAll ? "info" : "neutral",
            state.scanningAll ? "loader-2" : "clock"
          )
        );
      } else {
        if (lib.error_count > 0) counts.appendChild(makePill(`${lib.error_count} err`, "err"));
        if (lib.warning_count > 0) counts.appendChild(makePill(`${lib.warning_count} warn`, "warn"));
        counts.appendChild(makePill(`${lib.healthy_count}/${lib.item_count} ok`, "ok"));
      }

      btn.append(top, counts);
      li.appendChild(btn);
      els.libraryList.appendChild(li);
    }
    refreshIcons();
  }

  function renderLibraryStats(detail) {
    els.libraryStats.replaceChildren();
    if (!detail) return;
    const total = detail.item_count || 0;
    const pct = total > 0 ? Math.round((detail.healthy_count / total) * 100) : 100;

    const cards = [
      { label: "Total items", value: String(total), tone: "text-white", icon: "layers" },
      { label: "Errors", value: String(detail.error_count), tone: detail.error_count > 0 ? "text-red-300" : "text-slate-300", icon: "alert-circle" },
      { label: "Warnings", value: String(detail.warning_count), tone: detail.warning_count > 0 ? "text-amber-300" : "text-slate-300", icon: "alert-triangle" },
      { label: "Healthy", value: `${pct}%`, tone: pct === 100 ? "text-emerald-300" : "text-indigo-300", icon: "check-circle-2", bar: pct },
    ];

    for (const c of cards) {
      const box = document.createElement("div");
      box.className = "rounded-xl bg-slate-950/65 border border-slate-800/80 px-3 py-2.5 flex flex-col gap-1";
      const labelRow = document.createElement("div");
      labelRow.className = "flex items-center justify-between text-[11px] font-medium text-slate-400";
      const lbl = document.createElement("span");
      lbl.textContent = c.label;
      labelRow.append(lbl, makeIcon(c.icon, "w-3.5 h-3.5 text-slate-500"));

      const val = document.createElement("div");
      val.className = `text-lg font-bold tabular-nums leading-tight ${c.tone}`;
      val.textContent = c.value;
      box.append(labelRow, val);

      if (typeof c.bar === "number") {
        const track = document.createElement("div");
        track.className = "h-1.5 rounded-full bg-slate-800 overflow-hidden mt-0.5";
        const fill = document.createElement("div");
        fill.className = c.bar === 100 ? "h-full bg-emerald-500 rounded-full" : "h-full bg-indigo-500 rounded-full";
        fill.style.width = `${c.bar}%`;
        track.appendChild(fill);
        box.appendChild(track);
      }
      els.libraryStats.appendChild(box);
    }
    refreshIcons();
  }

  function renderItems() {
    els.itemList.replaceChildren();
    if (!state.activeLibDetail) {
      els.itemCountBadge.textContent = "";
      return;
    }
    const q = state.search.trim().toLowerCase();
    const filtered = state.activeLibDetail.items.filter((item) => {
      if (state.filter === "errors" && item.error_count === 0) return false;
      if (state.filter === "warnings" && item.warning_count === 0) return false;
      if (state.filter === "healthy" && !item.healthy) return false;
      if (q) {
        const hay = `${item.title} ${item.folder_name} ${item.imdb_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    els.itemCountBadge.textContent = `${filtered.length} / ${state.activeLibDetail.items.length}`;

    if (filtered.length === 0) {
      const li = document.createElement("li");
      li.className = "py-8 text-center text-xs text-slate-500";
      li.textContent = "No matching items.";
      els.itemList.appendChild(li);
      return;
    }

    for (const item of filtered) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      const isSelected = state.activeItemDetail && state.activeItemDetail.id === item.id;
      btn.type = "button";
      btn.className =
        "w-full text-left rounded-xl p-2 border transition flex items-center gap-2.5 " +
        (isSelected
          ? "bg-indigo-500/15 border-indigo-400/50 text-white"
          : "bg-slate-950/35 border-transparent hover:bg-slate-800/75 text-slate-200");
      btn.addEventListener("click", () => selectItem(item.id));

      if (item.poster) {
        const img = document.createElement("img");
        img.src = `/api/artwork?path=${encodeURIComponent(item.poster)}`;
        img.alt = "";
        img.loading = "lazy";
        img.width = 40;
        img.height = 56;
        img.className = "w-10 h-14 rounded-lg object-cover border border-slate-700/70 bg-slate-950 shrink-0";
        btn.appendChild(img);
      } else {
        const fallback = document.createElement("div");
        fallback.className = "w-10 h-14 rounded-lg bg-slate-800/80 border border-slate-700/60 text-slate-500 grid place-items-center shrink-0";
        fallback.appendChild(makeIcon(libraryIconName(item.media_type), "w-4 h-4"));
        btn.appendChild(fallback);
      }

      const body = document.createElement("div");
      body.className = "min-w-0 flex-1 space-y-1";
      const top = document.createElement("div");
      top.className = "flex items-center justify-between gap-2";
      const title = document.createElement("strong");
      title.className = "text-xs font-semibold truncate text-slate-100";
      title.textContent = item.title;
      const badge = makePill(
        item.error_count > 0
          ? `${item.error_count} err`
          : item.warning_count > 0
          ? `${item.warning_count} warn`
          : "OK",
        item.error_count > 0 ? "err" : item.warning_count > 0 ? "warn" : "ok"
      );
      top.append(title, badge);

      const meta = document.createElement("div");
      meta.className = "font-mono text-[11px] text-slate-500 truncate";
      meta.textContent = item.folder_name;

      body.append(top, meta);
      btn.appendChild(body);
      li.appendChild(btn);
      els.itemList.appendChild(li);
    }
    refreshIcons();
  }

  function renderIssueList(issues, ctx = null) {
    const ul = document.createElement("ul");
    ul.className = "space-y-1.5";
    for (const issue of issues) {
      const li = document.createElement("li");
      li.className = "rounded-xl border border-slate-800/90 bg-slate-950/60 px-3 py-2 flex items-center justify-between gap-3";

      const body = document.createElement("div");
      body.className = "flex flex-wrap items-center gap-2 min-w-0 flex-1";
      const variant = issue.severity === "error" ? "err" : issue.severity === "warning" ? "warn" : "info";
      const iconName =
        issue.severity === "error" ? "alert-circle" : issue.severity === "warning" ? "alert-triangle" : "info";
      body.appendChild(makePill(issue.severity.toUpperCase(), variant, iconName));
      if (issue.fixable) body.appendChild(makePill("Fixable", "ok", "wrench"));

      const msg = document.createElement("span");
      msg.className = "text-xs text-slate-200 leading-relaxed break-words";
      msg.textContent = issue.message;
      body.appendChild(msg);
      li.appendChild(body);

      if (issue.fixable && issue.fix_kind && ctx && ctx.itemId) {
        const fixOneBtn = document.createElement("button");
        fixOneBtn.type = "button";
        fixOneBtn.className = "inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-xs font-semibold text-emerald-200 shrink-0 transition";
        fixOneBtn.append(makeIcon("wand-2", "w-3 h-3"), document.createTextNode("Fix"));
        fixOneBtn.addEventListener("click", () =>
          openAutofixPlan(ctx.itemId, ctx.unitId || null, issue.fix_kind, ctx.seasonName || null)
        );
        li.appendChild(fixOneBtn);
      }
      ul.appendChild(li);
    }
    return ul;
  }

  function renderUnitCard(item, unit) {
    const card = document.createElement("div");
    card.className = "pt-3 mt-3 border-t border-slate-800/80 space-y-2.5";

    const head = document.createElement("div");
    head.className = "flex flex-wrap items-center justify-between gap-2";
    const label = document.createElement("strong");
    label.className = "text-sm font-semibold text-slate-100";
    const epTag =
      unit.season !== null && unit.episode !== null
        ? `S${String(unit.season).padStart(2, "0")}E${String(unit.episode).padStart(2, "0")} - `
        : "";
    label.textContent = `${epTag}${unit.title}`;
    head.appendChild(label);

    const summary = unit.media_summary || {};
    const codecText = [summary.quality, summary.video_codec, summary.audio_codec, summary.audio_channels]
      .filter(Boolean)
      .join(" / ");
    if (codecText) head.appendChild(makePill(codecText, "info"));
    card.appendChild(head);

    if (unit.video_path) {
      const p = document.createElement("div");
      p.className = "font-mono text-[11px] text-slate-500 break-all";
      p.textContent = unit.video_path;
      card.appendChild(p);
    }

    if (unit.issues && unit.issues.length > 0) {
      card.appendChild(
        renderIssueList(unit.issues, { itemId: item.id, seasonName: null, unitId: unit.id })
      );
    }

    const actions = document.createElement("div");
    actions.className = "flex flex-wrap gap-2";

    const fixBtn = document.createElement("button");
    fixBtn.type = "button";
    fixBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-xs font-semibold text-emerald-200 transition";
    fixBtn.append(makeIcon("wand-2", "w-3.5 h-3.5"), document.createTextNode("Preview autofix"));
    fixBtn.addEventListener("click", () => openAutofixPlan(item.id, unit.id));
    actions.appendChild(fixBtn);

    if (unit.video_path) {
      const renBtn = document.createElement("button");
      renBtn.type = "button";
      renBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 transition";
      renBtn.append(makeIcon("pencil", "w-3.5 h-3.5"), document.createTextNode("Rename"));
      renBtn.addEventListener("click", () => openRenameDialog(item, unit));
      actions.appendChild(renBtn);
    }

    const reloadUnitBtn = document.createElement("button");
    reloadUnitBtn.type = "button";
    reloadUnitBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 transition";
    reloadUnitBtn.append(makeIcon("rotate-cw", "w-3.5 h-3.5"), document.createTextNode("Reload"));
    reloadUnitBtn.addEventListener("click", () =>
      reloadItem(item.id, { label: unit.title, refreshRemote: false })
    );
    actions.appendChild(reloadUnitBtn);

    if (item.media_type === "music") {
      const tagsBtn = document.createElement("button");
      tagsBtn.type = "button";
      tagsBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-indigo-200 transition";
      tagsBtn.append(makeIcon("tag", "w-3.5 h-3.5"), document.createTextNode("Edit tags"));
      tagsBtn.addEventListener("click", () => openTagsDialog(unit.video_path));
      actions.appendChild(tagsBtn);
    } else {
      const nfoBtn = document.createElement("button");
      nfoBtn.type = "button";
      nfoBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-indigo-200 transition";
      nfoBtn.append(
        makeIcon("file-code-2", "w-3.5 h-3.5"),
        document.createTextNode(unit.nfo_path ? "Edit NFO" : "Create NFO")
      );
      nfoBtn.addEventListener("click", () =>
        openNfoDialog(
          unit.nfo_path || (unit.video_path ? unit.video_path.replace(/\.[^.]+$/, ".nfo") : ""),
          item.media_type === "radarr" ? "movie" : item.media_type === "music-videos" ? "musicvideo" : "episodedetails",
          item.id,
          unit.id
        )
      );
      actions.appendChild(nfoBtn);
    }
    card.appendChild(actions);

    if (unit.sidecars && unit.sidecars.length > 0) {
      const det = document.createElement("details");
      det.className = "rounded-lg border border-slate-800/80 bg-slate-950/50 px-3 py-1.5";
      const sum = document.createElement("summary");
      sum.className = "text-[11px] font-semibold text-slate-400 cursor-pointer select-none";
      sum.textContent = `Sidecars (${unit.sidecars.length})`;
      det.appendChild(sum);
      const list = document.createElement("ul");
      list.className = "mt-1.5 space-y-0.5 font-mono text-[11px] text-slate-500";
      for (const sc of unit.sidecars) {
        const li = document.createElement("li");
        li.textContent = `[${sc.kind}] ${sc.rel_path}`;
        list.appendChild(li);
      }
      det.appendChild(list);
      card.appendChild(det);
    }
    return card;
  }

  function renderDetail() {
    const item = state.activeItemDetail;
    if (!item) {
      els.detailEmpty.hidden = false;
      els.detailContent.hidden = true;
      return;
    }
    els.detailEmpty.hidden = true;
    els.detailContent.hidden = false;
    els.detailContent.replaceChildren();

    // Hero card
    const hero = document.createElement("div");
    hero.className = "flex flex-col sm:flex-row sm:items-start justify-between gap-4 pb-4 border-b border-slate-800/80";

    const heroLeft = document.createElement("div");
    heroLeft.className = "flex items-start gap-4 min-w-0";

    const posterSrc = (item.artwork && (item.artwork.folder || item.artwork.poster)) || "";
    if (posterSrc) {
      const img = document.createElement("img");
      img.src = `/api/artwork?path=${encodeURIComponent(posterSrc)}`;
      img.alt = `${item.title} poster`;
      img.loading = "lazy";
      img.width = 76;
      img.height = 112;
      img.className = "w-[76px] h-[112px] rounded-xl object-cover border border-slate-700/80 shadow-lg shrink-0 bg-slate-950";
      heroLeft.appendChild(img);
    }

    const titleWrap = document.createElement("div");
    titleWrap.className = "min-w-0 space-y-1.5";
    const h3 = document.createElement("h3");
    h3.id = "detail-heading";
    h3.className = "text-xl font-bold text-white tracking-tight";
    h3.textContent = item.year ? `${item.title} (${item.year})` : item.title;

    const badges = document.createElement("div");
    badges.className = "flex flex-wrap gap-1.5";
    badges.appendChild(makePill(item.sub_type || item.media_type, "indigo"));
    if (item.imdb_id) badges.appendChild(makePill(item.imdb_id, "neutral"));
    if (item.error_count > 0) badges.appendChild(makePill(`${item.error_count} error(s)`, "err", "alert-circle"));
    if (item.warning_count > 0) badges.appendChild(makePill(`${item.warning_count} warning(s)`, "warn", "alert-triangle"));
    if (item.healthy) badges.appendChild(makePill("Healthy", "ok", "check-circle-2"));

    const pathRow = document.createElement("div");
    pathRow.className = "flex flex-wrap items-center gap-2";
    const pathEl = document.createElement("span");
    pathEl.className = "font-mono text-xs text-slate-400 break-all";
    pathEl.textContent = item.dir_path;
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] font-medium text-slate-300 transition shrink-0";
    copyBtn.append(makeIcon("copy", "w-3 h-3"), document.createTextNode("Copy"));
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(item.dir_path);
        showNotice("Copied path to clipboard.", "ok");
      } catch {
        showNotice("Clipboard access denied.", "error");
      }
    });
    pathRow.append(pathEl, copyBtn);

    titleWrap.append(h3, badges, pathRow);
    heroLeft.appendChild(titleWrap);

    const btnWrap = document.createElement("div");
    btnWrap.className = "flex flex-wrap items-center gap-2 shrink-0";
    const reloadBtn = document.createElement("button");
    reloadBtn.type = "button";
    reloadBtn.className = "inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 transition";
    reloadBtn.append(makeIcon("rotate-cw", "w-3.5 h-3.5"), document.createTextNode("Reload"));
    reloadBtn.addEventListener("click", () =>
      reloadItem(item.id, { label: item.title, refreshRemote: true })
    );
    btnWrap.appendChild(reloadBtn);

    const fixBtn = document.createElement("button");
    fixBtn.type = "button";
    fixBtn.className = "inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white shadow-lg shadow-emerald-950/40 transition";
    fixBtn.append(makeIcon("wand-2", "w-3.5 h-3.5"), document.createTextNode("Preview item autofix"));
    fixBtn.addEventListener("click", () => openAutofixPlan(item.id, null));
    btnWrap.appendChild(fixBtn);

    if (item.media_type !== "music-videos") {
      const nfoName =
        item.media_type === "radarr"
          ? "movie.nfo"
          : item.media_type === "music"
          ? "artist.nfo"
          : "tvshow.nfo";
      const rootTag =
        item.media_type === "radarr"
          ? "movie"
          : item.media_type === "music"
          ? "artist"
          : "tvshow";
      const nfoBtn = document.createElement("button");
      nfoBtn.type = "button";
      nfoBtn.className = "inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-indigo-200 transition";
      nfoBtn.append(
        makeIcon("file-code-2", "w-3.5 h-3.5"),
        document.createTextNode(item.nfo_path ? `Edit ${nfoName}` : `Create ${nfoName}`)
      );
      nfoBtn.addEventListener("click", () =>
        openNfoDialog(
          item.nfo_path || `${item.dir_path}/${nfoName}`,
          rootTag,
          item.id,
          null
        )
      );
      btnWrap.appendChild(nfoBtn);
    }

    hero.append(heroLeft, btnWrap);
    els.detailContent.appendChild(hero);

    // Artwork gallery
    const artKeys = Object.keys(item.artwork || {});
    if (artKeys.length > 0) {
      const artSection = document.createElement("div");
      artSection.className = "space-y-2";
      const artTitle = document.createElement("h4");
      artTitle.className = "text-xs font-semibold uppercase tracking-wider text-slate-400";
      artTitle.textContent = "Artwork";
      const strip = document.createElement("div");
      strip.className = "flex gap-3 overflow-x-auto pb-1";
      for (const key of artKeys) {
        const fig = document.createElement("figure");
        fig.className = "m-0 shrink-0 rounded-xl border border-slate-800 bg-slate-950/70 p-2 text-center";
        const isLogo = key.toLowerCase() === "logo";
        const img = document.createElement("img");
        img.src = `/api/artwork?path=${encodeURIComponent(item.artwork[key])}`;
        img.alt = `${item.title} ${key}`;
        img.loading = "lazy";
        img.width = isLogo ? 140 : 120;
        img.height = 84;
        img.className =
          "block w-[132px] h-[84px] rounded-lg " +
          (isLogo ? "object-contain p-2 art-matte" : "object-cover bg-slate-900");
        const cap = document.createElement("figcaption");
        cap.className = "mt-1.5 text-[11px] font-medium text-slate-400 capitalize";
        cap.textContent = key;
        fig.append(img, cap);
        strip.appendChild(fig);
      }
      artSection.append(artTitle, strip);
      els.detailContent.appendChild(artSection);
    }

    if (item.issues && item.issues.length > 0) {
      const sec = document.createElement("div");
      sec.className = "space-y-2";
      const h4 = document.createElement("h4");
      h4.className = "text-xs font-semibold uppercase tracking-wider text-slate-400";
      h4.textContent = "Collection issues";
      sec.append(h4, renderIssueList(item.issues, { itemId: item.id, seasonName: null, unitId: null }));
      els.detailContent.appendChild(sec);
    }

    if (item.seasons && item.seasons.length > 0) {
      const seasonStack = document.createElement("div");
      seasonStack.className = "space-y-3";
      for (const season of item.seasons) {
        const det = document.createElement("details");
        det.className = "season-block rounded-2xl border border-slate-800 bg-slate-950/50 px-4 py-3";
        det.open = season.units.length <= 12;

        const sum = document.createElement("summary");
        sum.className = "flex items-center justify-between gap-2 cursor-pointer select-none";
        const sumLeft = document.createElement("div");
        sumLeft.className = "flex items-center gap-2";
        sumLeft.appendChild(makeIcon("chevron-right", "chevron-icon w-4 h-4 text-slate-400"));
        if (season.poster_path) {
          const thumb = document.createElement("img");
          thumb.src = `/api/artwork?path=${encodeURIComponent(season.poster_path)}`;
          thumb.alt = "";
          thumb.loading = "lazy";
          if (item.media_type === "music") {
            thumb.width = 32;
            thumb.height = 32;
            thumb.className = "w-8 h-8 rounded-md object-cover border border-slate-700/70 bg-slate-950 shrink-0";
          } else {
            thumb.width = 28;
            thumb.height = 40;
            thumb.className = "w-7 h-10 rounded-md object-cover border border-slate-700/70 bg-slate-950 shrink-0";
          }
          sumLeft.appendChild(thumb);
        }
        const unitLabel = item.media_type === "music" ? "track(s)" : "episode(s)";
        const sumText = document.createElement("span");
        sumText.className = "text-sm font-semibold text-white";
        sumText.textContent = `${season.name}`;
        sumLeft.append(sumText, makePill(`${season.units.length} ${unitLabel}`, "neutral"));
        sum.appendChild(sumLeft);
        det.appendChild(sum);

        if (season.name !== "(root)") {
          const isMusic = item.media_type === "music";
          const nfoFile = isMusic ? "album.nfo" : "season.nfo";
          const rootTag = isMusic ? "album" : "season";
          const seasonActions = document.createElement("div");
          seasonActions.className = "flex flex-wrap gap-2 mt-3";
          const seasonNfoBtn = document.createElement("button");
          seasonNfoBtn.type = "button";
          seasonNfoBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-indigo-200 transition";
          seasonNfoBtn.append(
            makeIcon("file-code-2", "w-3.5 h-3.5"),
            document.createTextNode(season.nfo_path ? `Edit ${nfoFile}` : `Create ${nfoFile}`)
          );
          seasonNfoBtn.addEventListener("click", () =>
            openNfoDialog(
              season.nfo_path || `${season.dir_path}/${nfoFile}`,
              rootTag,
              item.id,
              null
            )
          );
          seasonActions.appendChild(seasonNfoBtn);
          const reloadSeasonBtn = document.createElement("button");
          reloadSeasonBtn.type = "button";
          reloadSeasonBtn.className = "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-slate-200 transition";
          reloadSeasonBtn.append(
            makeIcon("rotate-cw", "w-3.5 h-3.5"),
            document.createTextNode(isMusic ? "Reload album" : "Reload season")
          );
          reloadSeasonBtn.addEventListener("click", () =>
            reloadItem(item.id, { label: season.name, refreshRemote: false })
          );
          seasonActions.appendChild(reloadSeasonBtn);
          det.appendChild(seasonActions);
        }

        if (season.issues && season.issues.length > 0) {
          const issueWrap = document.createElement("div");
          issueWrap.className = "mt-3";
          issueWrap.appendChild(
            renderIssueList(season.issues, {
              itemId: item.id,
              seasonName: season.name,
              unitId: null,
            })
          );
          det.appendChild(issueWrap);
        }

        for (const unit of season.units) {
          det.appendChild(renderUnitCard(item, unit));
        }
        seasonStack.appendChild(det);
      }
      els.detailContent.appendChild(seasonStack);
    } else if (item.units && item.units.length > 0) {
      const wrap = document.createElement("div");
      wrap.className = "rounded-2xl border border-slate-800 bg-slate-950/50 px-4 py-3";
      const h4 = document.createElement("h4");
      h4.className = "text-xs font-semibold uppercase tracking-wider text-slate-400";
      h4.textContent = item.media_type === "music-videos" ? "Music videos" : "Media files";
      wrap.appendChild(h4);
      for (const unit of item.units) {
        wrap.appendChild(renderUnitCard(item, unit));
      }
      els.detailContent.appendChild(wrap);
    }
    refreshIcons();
  }

  function handleLibraryDoneEvent(data) {
    if (data && data.services) {
      state.services = data.services;
      renderServices();
    }
    if (data && data.libraries) {
      state.libraries = data.libraries;
      renderLibraries();
    }
    if (!state.activeLibId && data && data.library && data.library.id) {
      selectLibrary(data.library.id).catch((err) => showNotice(err.message, "error"));
      return;
    }
    if (state.activeLibId && data && data.library && data.library.id === state.activeLibId) {
      const prevItem = state.activeItemDetail;
      api(`/api/libraries/${encodeURIComponent(state.activeLibId)}`)
        .then((detail) => {
          if (state.activeLibId !== detail.id) return;
          state.activeLibDetail = detail;
          els.activeLibTitle.textContent = detail.name;
          els.activeLibPath.textContent = detail.path;
          updateActionButtons();
          renderLibraryStats(detail);
          renderItems();
          const matchedId = findMatchingItemId(detail, prevItem);
          if (matchedId && state.activeItemDetail && state.activeItemDetail.id === prevItem.id) {
            return selectItem(matchedId);
          }
          return undefined;
        })
        .catch((err) => showNotice(err.message, "error"));
    }
  }

  async function reloadItem(itemId, { label = "item", refreshRemote = false } = {}) {
    if (!state.activeLibId || !itemId) return;
    const prevItem = state.activeItemDetail;
    try {
      const res = await api("/api/rescan/item", {
        method: "POST",
        body: JSON.stringify({
          library_id: state.activeLibId,
          item_id: itemId,
          refresh_remote: refreshRemote,
        }),
      });
      await applyRefreshedState(res, prevItem);
      showNotice(`Reloaded ${label}.`, "ok");
    } catch (err) {
      showNotice(err.message, "error");
    }
  }

  async function loadState() {
    const isInitial = !state.activeLibId;
    const data = await api(isInitial ? "/api/state?lazy=1" : "/api/state");
    state.services = data.services;
    state.libraries = data.libraries;
    renderServices();
    renderLibraries();
    if (isInitial && data.needs_scan) {
      state.scanningAll = true;
      updateActionButtons();
      renderLibraries();
      showProgress({ phase: "scan", message: "Starting initial library scan...", current: 0, total: 0 });
      try {
        const res = await streamPost(
          "/api/rescan/stream",
          { only_unscanned: true },
          showProgress,
          (eventName, eventData) => {
            if (eventName === "library_done") handleLibraryDoneEvent(eventData);
          }
        );
        if (res.services) {
          state.services = res.services;
          renderServices();
        }
        if (res.libraries) {
          state.libraries = res.libraries;
          renderLibraries();
        }
      } finally {
        state.scanningAll = false;
        hideProgress();
        updateActionButtons();
        renderLibraries();
      }
    }
    if (!state.activeLibId && state.libraries.length > 0) {
      await selectLibrary(state.libraries[0].id);
    }
  }

  async function selectLibrary(libId) {
    state.activeLibId = libId;
    state.activeItemDetail = null;
    updateActionButtons();
    const detail = await api(`/api/libraries/${encodeURIComponent(libId)}`);
    state.activeLibDetail = detail;
    els.activeLibTitle.textContent = detail.name;
    els.activeLibPath.textContent = detail.path;
    updateActionButtons();
    renderLibraries();
    renderLibraryStats(detail);
    renderItems();
    renderDetail();
  }

  function findMatchingItemId(libDetail, prevItem) {
    if (!libDetail || !prevItem || !Array.isArray(libDetail.items)) return null;
    const items = libDetail.items;
    const byId = items.find((it) => it.id === prevItem.id);
    if (byId) return byId.id;
    if (prevItem.expected_folder_name) {
      const byExpected = items.find((it) => it.folder_name === prevItem.expected_folder_name);
      if (byExpected) return byExpected.id;
    }
    if (prevItem.remote_id != null) {
      const byRemote = items.find((it) => it.remote_id === prevItem.remote_id);
      if (byRemote) return byRemote.id;
    }
    if (prevItem.imdb_id) {
      const byImdb = items.find((it) => it.imdb_id === prevItem.imdb_id);
      if (byImdb) return byImdb.id;
    }
    const byTitleYear = items.find(
      (it) => it.title === prevItem.title && it.year === prevItem.year
    );
    return byTitleYear ? byTitleYear.id : null;
  }

  async function applyRefreshedState(payload, prevItem = null) {
    if (payload && payload.services) {
      state.services = payload.services;
      renderServices();
    }
    if (payload && payload.libraries) {
      state.libraries = payload.libraries;
      renderLibraries();
    }
    if (payload && payload.library && payload.library.id === state.activeLibId) {
      state.activeLibDetail = payload.library;
      els.activeLibTitle.textContent = payload.library.name;
      els.activeLibPath.textContent = payload.library.path;
      els.btnRescanLib.disabled = false;
      els.btnFixLib.disabled = false;
      renderLibraryStats(payload.library);
      renderItems();
    } else if (state.activeLibId) {
      const detail = await api(`/api/libraries/${encodeURIComponent(state.activeLibId)}`);
      state.activeLibDetail = detail;
      els.activeLibTitle.textContent = detail.name;
      els.activeLibPath.textContent = detail.path;
      els.btnRescanLib.disabled = false;
      els.btnFixLib.disabled = false;
      renderLibraries();
      renderLibraryStats(detail);
      renderItems();
    }

    if (payload && payload.item && payload.library && payload.library.id === state.activeLibId) {
      state.activeItemDetail = payload.item;
      renderItems();
      renderDetail();
      return payload.item.id;
    }

    const matchedId = findMatchingItemId(state.activeLibDetail, prevItem);
    if (matchedId) {
      await selectItem(matchedId);
      return matchedId;
    }
    state.activeItemDetail = null;
    renderItems();
    renderDetail();
    return null;
  }

  async function selectItem(itemId) {
    const detail = await api(
      `/api/items/${encodeURIComponent(state.activeLibId)}/${encodeURIComponent(itemId)}`
    );
    state.activeItemDetail = detail;
    renderItems();
    renderDetail();
  }

  function getSelectedActionIndices() {
    const indices = [];
    for (const cb of els.confirmActions.querySelectorAll("input.action-checkbox")) {
      if (cb.checked) indices.push(Number(cb.dataset.index));
    }
    return indices;
  }

  function updateConfirmSelectionUI() {
    const total = state.pendingPlan ? state.pendingPlan.actions.length : 0;
    const selected = getSelectedActionIndices().length;
    els.confirmSelectedCount.textContent = `${selected} of ${total} selected`;
    els.confirmApplyBtn.disabled = selected === 0;
    els.confirmApplyBtn.textContent =
      selected === total ? `Apply all (${selected})` : `Apply selected (${selected})`;
  }

  async function openAutofixPlan(itemId, unitId, fixKind = null, seasonName = null) {
    clearNotice();
    const payload = {
      library_id: state.activeLibId,
      item_id: itemId,
      unit_id: unitId,
      fix_kind: fixKind,
      season_name: seasonName,
    };
    try {
      const plan = await api("/api/plan/autofix", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.pendingPlanRequest = { mode: "autofix", payload };
      showPlanDialog(plan);
    } catch (err) {
      showNotice(err.message, "error");
    }
  }

  async function applySingleAction(index) {
    if (!state.pendingPlanId) return;
    const planId = state.pendingPlanId;
    const req = state.pendingPlanRequest;
    const prevItem = state.activeItemDetail;
    const buttons = Array.from(els.confirmActions.querySelectorAll("button"));
    for (const btn of buttons) btn.disabled = true;
    els.confirmApplyBtn.disabled = true;
    setBusy(true);
    showProgress({ phase: "apply", message: "Applying selected action...", current: 0, total: 1 });
    try {
      const res = await streamPost(
        "/api/plan/apply/stream",
        {
          plan_id: planId,
          action_indices: [index],
          refresh_jellyfin: els.confirmRefreshJf.checked,
        },
        showProgress
      );
      const matchedId = await applyRefreshedState(res, prevItem);
      const msg = `Applied ${res.applied} action(s).`
        + (res.arr_synced.length ? ` Synced: ${res.arr_synced.join(", ")}.` : "")
        + (res.jellyfin_refreshed ? " Jellyfin refreshed." : "")
        + (res.errors.length ? ` Errors: ${res.errors.join("; ")}` : "");
      showNotice(msg, res.errors.length ? "error" : "ok");

      if (req && req.mode === "autofix") {
        if (req.payload.item_id) {
          if (!matchedId) {
            state.pendingPlanId = null;
            state.pendingPlan = null;
            els.confirmDialog.close("cancel");
            return;
          }
          req.payload.item_id = matchedId;
        }
        const nextPlan = await api("/api/plan/autofix", {
          method: "POST",
          body: JSON.stringify(req.payload),
        });
        if (nextPlan.actions.length === 0) {
          state.pendingPlanId = null;
          state.pendingPlan = null;
          els.confirmDialog.close("cancel");
        } else {
          showPlanDialog(nextPlan);
        }
      } else {
        state.pendingPlanId = null;
        state.pendingPlan = null;
        els.confirmDialog.close("cancel");
      }
    } catch (err) {
      showNotice(err.message, "error");
    } finally {
      hideProgress();
      setBusy(false);
      for (const btn of buttons) btn.disabled = false;
      updateConfirmSelectionUI();
    }
  }

  function showPlanDialog(plan) {
    state.pendingPlanId = plan.plan_id;
    state.pendingPlan = plan;
    els.confirmScope.textContent = `Scope: ${plan.scope} (${plan.actions.length} action(s))`;
    els.confirmActions.replaceChildren();
    if (plan.warnings && plan.warnings.length > 0) {
      els.confirmWarnings.hidden = false;
      els.confirmWarnings.textContent = plan.warnings.join(" | ");
    } else {
      els.confirmWarnings.hidden = true;
    }

    if (plan.actions.length === 0) {
      els.confirmToolbar.hidden = true;
      const li = document.createElement("li");
      li.className = "py-6 text-center text-sm text-slate-400 rounded-xl border border-dashed border-slate-800";
      li.textContent = "No fixable actions needed for this selection.";
      els.confirmActions.appendChild(li);
      els.confirmApplyBtn.disabled = true;
      els.confirmApplyBtn.textContent = "Confirm and apply";
    } else {
      els.confirmToolbar.hidden = false;
      plan.actions.forEach((action, idx) => {
        const meta = describeAction(action);
        const li = document.createElement("li");
        li.className = "rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2";

        const head = document.createElement("div");
        head.className = "flex items-center justify-between gap-2";

        const checkLabel = document.createElement("label");
        checkLabel.className = "inline-flex items-center gap-2 cursor-pointer select-none min-w-0";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "action-checkbox h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-indigo-500 shrink-0";
        cb.dataset.index = String(idx);
        cb.checked = true;
        cb.addEventListener("change", updateConfirmSelectionUI);

        const titleSpan = document.createElement("span");
        titleSpan.className = "text-xs font-semibold text-slate-100 truncate";
        titleSpan.textContent = meta.label;
        checkLabel.append(cb, makePill(meta.badge, meta.variant, meta.icon), titleSpan);

        const applyOneBtn = document.createElement("button");
        applyOneBtn.type = "button";
        applyOneBtn.className = "inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-xs font-semibold text-emerald-200 transition shrink-0";
        applyOneBtn.append(makeIcon("check", "w-3 h-3"), document.createTextNode("Apply this"));
        applyOneBtn.addEventListener("click", () => applySingleAction(idx));

        head.append(checkLabel, applyOneBtn);
        li.appendChild(head);

        if (action.action_type === "write_nfo" || action.action_type === "write_audio_tags") {
          const box = document.createElement("div");
          box.className = "git-diff";
          const targetPath = action.dst || action.src;
          if (targetPath) {
            const header = document.createElement("div");
            header.className = "git-diff-header";
            header.textContent = toRelativeDisplayPath(targetPath);
            box.appendChild(header);
          }
          if (action.xml_preview) {
            const pre = document.createElement("pre");
            pre.className = "p-2.5 font-mono text-[11px] overflow-auto max-h-48";
            pre.appendChild(document.createElement("code"));
            renderDiffLines(pre, action.xml_preview);
            box.appendChild(pre);
          }
          li.appendChild(box);
        } else if (
          action.action_type === "sync_sonarr_path" ||
          action.action_type === "sync_radarr_path"
        ) {
          const { oldPath, newPath } = resolveSyncPaths(action);
          li.appendChild(renderPathDiff(oldPath, newPath));
        } else if (action.src || action.dst) {
          const oldRel = action.src ? toRelativeDisplayPath(action.src) : "";
          const newRel = action.dst ? toRelativeDisplayPath(action.dst) : "";
          li.appendChild(renderPathDiff(oldRel, newRel));
        } else if (action.description) {
          const fallback = document.createElement("div");
          fallback.className = "text-xs text-slate-400";
          fallback.textContent = action.description;
          li.appendChild(fallback);
        }
        els.confirmActions.appendChild(li);
      });
      updateConfirmSelectionUI();
    }
    els.confirmRefreshJf.checked = Boolean(
      state.services && state.services.jellyfin && state.services.jellyfin.configured
    );
    refreshIcons();
    if (!els.confirmDialog.open) {
      els.confirmDialog.showModal();
    }
  }

  async function openTagsDialog(path) {
    if (!path) return;
    state.tagsContext = { path };
    els.tagsPathLabel.textContent = path;
    try {
      const meta = await api(`/api/tags?path=${encodeURIComponent(path)}`);
      document.getElementById("tags-field-title").value = meta.title || "";
      document.getElementById("tags-field-date").value = meta.date || "";
      document.getElementById("tags-field-artists").value = (meta.artists || []).join("; ");
      document.getElementById("tags-field-albumartists").value = (meta.albumartists || []).join("; ");
      document.getElementById("tags-field-album").value = meta.album || "";
      document.getElementById("tags-field-track-num").value = meta.track_number ?? "";
      document.getElementById("tags-field-track-total").value = meta.track_total ?? "";
      document.getElementById("tags-field-disc-num").value = meta.disc_number ?? "";
      document.getElementById("tags-field-disc-total").value = meta.disc_total ?? "";
      document.getElementById("tags-field-genres").value = (meta.genres || []).join(", ");
      document.getElementById("tags-field-sync-nfo").checked = true;
      els.tagsDialog.showModal();
    } catch (err) {
      showNotice(err.message, "error");
    }
  }

  function openRenameDialog(item, unit) {
    state.renameContext = { itemId: item.id, unitId: unit.id };
    const parts = unit.rel_dir.split("/");
    els.renameDirInput.value = parts[parts.length - 1] || "";
    const file = unit.video_path.split(/[/\\]/).pop() || "";
    els.renameStemInput.value = file.replace(/\.[^.]+$/, "");
    els.renameDialog.showModal();
  }

  async function openNfoDialog(path, rootTag, itemId, unitId) {
    state.nfoContext = { path, rootTag, itemId, unitId, mode: "structured" };
    els.nfoPathLabel.textContent = path;
    els.nfoDiffPreview.hidden = true;
    setNfoTab("structured");
    resetNfoFields();

    try {
      const meta = await api(`/api/nfo?path=${encodeURIComponent(path)}`);
      applyNfoMetaToFields(meta);
      els.nfoRawTextarea.value = meta.raw_xml || "";
    } catch {
      els.nfoRawTextarea.value = "";
    }
    els.nfoDialog.showModal();
  }

  function resetNfoFields() {
    for (const id of [
      "nfo-field-title",
      "nfo-field-sort-title",
      "nfo-field-year",
      "nfo-field-aired",
      "nfo-field-season",
      "nfo-field-episode",
      "nfo-field-imdb",
      "nfo-field-tmdb",
      "nfo-field-tvdb",
      "nfo-field-youtube",
      "nfo-field-studio",
      "nfo-field-genres",
      "nfo-field-tags",
      "nfo-field-plot",
    ]) {
      document.getElementById(id).value = "";
    }
    document.getElementById("nfo-field-lockdata").checked = false;
  }

  function applyNfoMetaToFields(meta) {
    state.nfoContext.rootTag = meta.root_tag || state.nfoContext.rootTag;
    document.getElementById("nfo-field-title").value = meta.title || "";
    document.getElementById("nfo-field-sort-title").value = meta.sort_title || "";
    document.getElementById("nfo-field-year").value = meta.year || "";
    document.getElementById("nfo-field-aired").value = meta.aired || "";
    document.getElementById("nfo-field-season").value = meta.season || "";
    document.getElementById("nfo-field-episode").value = meta.episode || "";
    document.getElementById("nfo-field-imdb").value = meta.imdb_id || "";
    document.getElementById("nfo-field-tmdb").value = meta.tmdb_id || "";
    document.getElementById("nfo-field-tvdb").value = meta.tvdb_id || "";
    document.getElementById("nfo-field-youtube").value = meta.youtube_id || "";
    document.getElementById("nfo-field-studio").value = meta.studio || "";
    document.getElementById("nfo-field-genres").value = (meta.genres || []).join(", ");
    document.getElementById("nfo-field-tags").value = (meta.tags || []).join(", ");
    document.getElementById("nfo-field-plot").value = meta.plot || "";
    document.getElementById("nfo-field-lockdata").checked = Boolean(meta.lockdata);
  }

  function readNfoPayload() {
    if (state.nfoContext.mode === "raw") {
      return { path: state.nfoContext.path, raw_xml: els.nfoRawTextarea.value };
    }
    return {
      path: state.nfoContext.path,
      fields: {
        root_tag: state.nfoContext.rootTag,
        title: document.getElementById("nfo-field-title").value,
        sort_title: document.getElementById("nfo-field-sort-title").value,
        year: document.getElementById("nfo-field-year").value,
        aired: document.getElementById("nfo-field-aired").value,
        season: document.getElementById("nfo-field-season").value,
        episode: document.getElementById("nfo-field-episode").value,
        imdb_id: document.getElementById("nfo-field-imdb").value,
        tmdb_id: document.getElementById("nfo-field-tmdb").value,
        tvdb_id: document.getElementById("nfo-field-tvdb").value,
        youtube_id: document.getElementById("nfo-field-youtube").value,
        studio: document.getElementById("nfo-field-studio").value,
        genres: document.getElementById("nfo-field-genres").value,
        tags: document.getElementById("nfo-field-tags").value,
        plot: document.getElementById("nfo-field-plot").value,
        lockdata: document.getElementById("nfo-field-lockdata").checked,
      },
    };
  }

  function setNfoTab(mode) {
    state.nfoContext.mode = mode;
    els.nfoStructuredPanel.hidden = mode !== "structured";
    els.nfoRawPanel.hidden = mode !== "raw";
    for (const btn of document.querySelectorAll(".tab-btn")) {
      const active = btn.dataset.tab === mode;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    }
  }

  function bindEvents() {
    els.btnRescanAll.addEventListener("click", async () => {
      const prevItem = state.activeItemDetail;
      state.scanningAll = true;
      updateActionButtons();
      renderLibraries();
      showProgress({ phase: "scan", message: "Rescanning all libraries...", current: 0, total: 0 });
      try {
        const res = await streamPost(
          "/api/rescan/stream",
          {},
          showProgress,
          (eventName, eventData) => {
            if (eventName === "library_done") handleLibraryDoneEvent(eventData);
          }
        );
        await applyRefreshedState(res, prevItem);
        showNotice("Rescanned all libraries.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
      } finally {
        state.scanningAll = false;
        hideProgress();
        updateActionButtons();
        renderLibraries();
      }
    });

    els.btnRescanLib.addEventListener("click", async () => {
      if (!state.activeLibId) return;
      const prevItem = state.activeItemDetail;
      setBusy(true);
      showProgress({ phase: "scan", message: "Rescanning library...", current: 0, total: 0 });
      try {
        const res = await streamPost(
          "/api/rescan/stream",
          { library_id: state.activeLibId },
          showProgress
        );
        await applyRefreshedState(res, prevItem);
        showNotice("Rescanned library.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
      } finally {
        hideProgress();
        setBusy(false);
      }
    });

    els.btnFixLib.addEventListener("click", () => {
      if (state.activeLibId) openAutofixPlan(null, null);
    });

    els.btnRefreshJf.addEventListener("click", async () => {
      try {
        await api("/api/jellyfin/refresh", { method: "POST", body: "{}" });
        showNotice("Triggered Jellyfin library refresh.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
      }
    });

    els.searchInput.addEventListener("input", () => {
      state.search = els.searchInput.value;
      renderItems();
    });

    for (const chip of document.querySelectorAll(".chip")) {
      chip.addEventListener("click", () => {
        state.filter = chip.dataset.filter || "all";
        for (const c of document.querySelectorAll(".chip")) {
          c.classList.toggle("is-active", c === chip);
        }
        renderItems();
      });
    }

    els.confirmSelectAll.addEventListener("click", () => {
      for (const cb of els.confirmActions.querySelectorAll("input.action-checkbox")) {
        cb.checked = true;
      }
      updateConfirmSelectionUI();
    });
    els.confirmSelectNone.addEventListener("click", () => {
      for (const cb of els.confirmActions.querySelectorAll("input.action-checkbox")) {
        cb.checked = false;
      }
      updateConfirmSelectionUI();
    });

    els.confirmCloseX.addEventListener("click", () => els.confirmDialog.close("cancel"));
    els.confirmDialog.addEventListener("close", async () => {
      const choice = els.confirmDialog.returnValue;
      els.confirmDialog.returnValue = "";
      if (choice !== "confirm" || !state.pendingPlanId) return;
      const planId = state.pendingPlanId;
      const selectedIndices = getSelectedActionIndices();
      const prevItem = state.activeItemDetail;
      state.pendingPlanId = null;
      state.pendingPlan = null;
      showNotice(`Applying ${selectedIndices.length} action(s)...`, "info");
      setBusy(true);
      showProgress({
        phase: "apply",
        message: `Applying ${selectedIndices.length} action(s)...`,
        current: 0,
        total: selectedIndices.length,
      });
      try {
        const res = await streamPost(
          "/api/plan/apply/stream",
          {
            plan_id: planId,
            action_indices: selectedIndices,
            refresh_jellyfin: els.confirmRefreshJf.checked,
          },
          showProgress
        );
        await applyRefreshedState(res, prevItem);
        const msg = `Applied ${res.applied} action(s).`
          + (res.arr_synced.length ? ` Synced: ${res.arr_synced.join(", ")}.` : "")
          + (res.jellyfin_refreshed ? " Jellyfin refreshed." : "")
          + (res.errors.length ? ` Errors: ${res.errors.join("; ")}` : "");
        showNotice(msg, res.errors.length ? "error" : "ok");
      } catch (err) {
        showNotice(err.message, "error");
      } finally {
        hideProgress();
        setBusy(false);
      }
    });

    for (const btn of document.querySelectorAll(".tab-btn")) {
      btn.addEventListener("click", () => setNfoTab(btn.dataset.tab || "structured"));
    }
    els.nfoCloseX.addEventListener("click", () => els.nfoDialog.close());
    els.nfoCancelBtn.addEventListener("click", () => els.nfoDialog.close());
    els.nfoPopulateBtn.addEventListener("click", async () => {
      try {
        const res = await api("/api/nfo/populate", {
          method: "POST",
          body: JSON.stringify({
            library_id: state.activeLibId,
            item_id: state.nfoContext.itemId,
            unit_id: state.nfoContext.unitId,
          }),
        });
        state.nfoContext.path = res.path;
        els.nfoPathLabel.textContent = res.path;
        els.nfoRawTextarea.value = res.xml;
        setNfoTab("raw");
        els.nfoDiffPreview.hidden = false;
        renderDiffLines(els.nfoDiffPreview, res.diff);
      } catch (err) {
        showNotice(err.message, "error");
      }
    });
    els.nfoPreviewBtn.addEventListener("click", async () => {
      try {
        const res = await api("/api/nfo/preview", {
          method: "POST",
          body: JSON.stringify(readNfoPayload()),
        });
        els.nfoDiffPreview.hidden = false;
        renderDiffLines(els.nfoDiffPreview, res.diff);
      } catch (err) {
        showNotice(err.message, "error");
      }
    });
    els.nfoSaveBtn.addEventListener("click", async () => {
      const prevItem = state.activeItemDetail;
      try {
        const payload = readNfoPayload();
        const res = await api("/api/nfo/save", {
          method: "POST",
          body: JSON.stringify({
            ...payload,
            library_id: state.activeLibId,
            item_id: state.activeItemDetail ? state.activeItemDetail.id : null,
            refresh_jellyfin: Boolean(
              state.services && state.services.jellyfin && state.services.jellyfin.configured
            ),
          }),
        });
        els.nfoDialog.close();
        await applyRefreshedState(res, prevItem);
        showNotice("Saved NFO metadata.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
      }
    });

    els.tagsCloseX.addEventListener("click", () => els.tagsDialog.close());
    els.tagsCancelBtn.addEventListener("click", () => els.tagsDialog.close());
    els.tagsSaveBtn.addEventListener("click", async () => {
      const prevItem = state.activeItemDetail;
      try {
        const res = await api("/api/tags/save", {
          method: "POST",
          body: JSON.stringify({
            path: state.tagsContext.path,
            library_id: state.activeLibId,
            item_id: state.activeItemDetail ? state.activeItemDetail.id : null,
            sync_nfo: document.getElementById("tags-field-sync-nfo").checked,
            refresh_jellyfin: Boolean(
              state.services && state.services.jellyfin && state.services.jellyfin.configured
            ),
            fields: {
              title: document.getElementById("tags-field-title").value,
              date: document.getElementById("tags-field-date").value,
              artists: document.getElementById("tags-field-artists").value,
              albumartists: document.getElementById("tags-field-albumartists").value,
              album: document.getElementById("tags-field-album").value,
              track_number: document.getElementById("tags-field-track-num").value,
              track_total: document.getElementById("tags-field-track-total").value,
              disc_number: document.getElementById("tags-field-disc-num").value,
              disc_total: document.getElementById("tags-field-disc-total").value,
              genres: document.getElementById("tags-field-genres").value,
            },
          }),
        });
        els.tagsDialog.close();
        await applyRefreshedState(res, prevItem);
        showNotice("Saved audio tags.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
      }
    });

    els.renameCloseX.addEventListener("click", () => els.renameDialog.close());
    els.renameCancelBtn.addEventListener("click", () => els.renameDialog.close());
    els.renamePreviewBtn.addEventListener("click", async () => {
      try {
        const plan = await api("/api/plan/rename", {
          method: "POST",
          body: JSON.stringify({
            library_id: state.activeLibId,
            item_id: state.renameContext.itemId,
            unit_id: state.renameContext.unitId,
            new_dir_name: els.renameDirInput.value,
            new_stem: els.renameStemInput.value,
          }),
        });
        state.pendingPlanRequest = { mode: "rename", payload: null };
        els.renameDialog.close();
        showPlanDialog(plan);
      } catch (err) {
        showNotice(err.message, "error");
      }
    });
  }

  setupLightDismissFallback();
  bindEvents();
  refreshIcons();
  loadState().catch((err) => showNotice(err.message, "error"));
})();
