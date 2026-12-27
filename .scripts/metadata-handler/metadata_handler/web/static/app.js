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
    nfoContext: { path: "", rootTag: "movie", itemId: null, unitId: null, mode: "structured" },
    renameContext: { itemId: null, unitId: null },
  };

  const els = {
    serviceStatus: document.getElementById("service-status"),
    libraryList: document.getElementById("library-list"),
    activeLibTitle: document.getElementById("active-library-title"),
    activeLibPath: document.getElementById("active-library-path"),
    btnRescanAll: document.getElementById("btn-rescan-all"),
    btnRescanLib: document.getElementById("btn-rescan-lib"),
    btnFixLib: document.getElementById("btn-fix-lib"),
    btnRefreshJf: document.getElementById("btn-refresh-jellyfin"),
    searchInput: document.getElementById("search-input"),
    notice: document.getElementById("notice-banner"),
    itemList: document.getElementById("item-list"),
    detailEmpty: document.getElementById("detail-empty"),
    detailContent: document.getElementById("detail-content"),
    confirmDialog: document.getElementById("confirm-dialog"),
    confirmScope: document.getElementById("confirm-scope"),
    confirmWarnings: document.getElementById("confirm-warnings"),
    confirmActions: document.getElementById("confirm-actions"),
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
  };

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
    els.notice.hidden = false;
    els.notice.textContent = message;
    els.notice.className = "notice" + (kind === "error" ? " notice-error" : kind === "ok" ? " notice-ok" : "");
  }

  function clearNotice() {
    els.notice.hidden = true;
    els.notice.textContent = "";
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function makePill(text, cls) {
    const span = document.createElement("span");
    span.className = `pill ${cls}`;
    span.textContent = text;
    return span;
  }

  function renderServices() {
    els.serviceStatus.replaceChildren();
    if (!state.services) return;
    for (const name of ["sonarr", "radarr", "jellyfin"]) {
      const info = state.services[name];
      const label = name.charAt(0).toUpperCase() + name.slice(1);
      els.serviceStatus.appendChild(
        makePill(
          info && info.configured ? `${label}: Connected` : `${label}: Not configured`,
          info && info.configured ? "pill-ok" : "pill-warn"
        )
      );
    }
    els.btnRefreshJf.disabled = !(state.services.jellyfin && state.services.jellyfin.configured);
  }

  function renderLibraries() {
    els.libraryList.replaceChildren();
    for (const lib of state.libraries) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "library-btn" + (lib.id === state.activeLibId ? " is-active" : "");
      btn.addEventListener("click", () => selectLibrary(lib.id));

      const top = document.createElement("div");
      top.className = "row-between";
      const name = document.createElement("strong");
      name.textContent = lib.name;
      top.append(name, makePill(lib.media_type, "pill-info"));

      const counts = document.createElement("div");
      counts.className = "status-pills";
      if (lib.error_count > 0) counts.appendChild(makePill(`${lib.error_count} err`, "pill-err"));
      if (lib.warning_count > 0) counts.appendChild(makePill(`${lib.warning_count} warn`, "pill-warn"));
      counts.appendChild(makePill(`${lib.healthy_count}/${lib.item_count} ok`, "pill-ok"));

      btn.append(top, counts);
      li.appendChild(btn);
      els.libraryList.appendChild(li);
    }
  }

  function renderItems() {
    els.itemList.replaceChildren();
    if (!state.activeLibDetail) return;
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

    if (filtered.length === 0) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "No matching items.";
      els.itemList.appendChild(li);
      return;
    }

    for (const item of filtered) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      const isSelected = state.activeItemDetail && state.activeItemDetail.id === item.id;
      btn.className = "item-btn" + (isSelected ? " is-active" : "");
      btn.addEventListener("click", () => selectItem(item.id));

      const top = document.createElement("div");
      top.className = "row-between";
      const title = document.createElement("strong");
      title.textContent = item.title;
      const badge = makePill(
        item.error_count > 0
          ? `${item.error_count} err`
          : item.warning_count > 0
          ? `${item.warning_count} warn`
          : "OK",
        item.error_count > 0 ? "pill-err" : item.warning_count > 0 ? "pill-warn" : "pill-ok"
      );
      top.append(title, badge);

      const meta = document.createElement("span");
      meta.className = "muted mono";
      meta.textContent = item.folder_name;

      btn.append(top, meta);
      li.appendChild(btn);
      els.itemList.appendChild(li);
    }
  }

  function renderIssueList(issues) {
    const ul = document.createElement("ul");
    ul.className = "issue-list";
    for (const issue of issues) {
      const li = document.createElement("li");
      li.className = "issue-item";
      const cls = issue.severity === "error" ? "pill-err" : issue.severity === "warning" ? "pill-warn" : "pill-info";
      li.appendChild(makePill(issue.severity.toUpperCase(), cls));
      if (issue.fixable) {
        li.appendChild(document.createTextNode(" "));
        li.appendChild(makePill("Fixable", "pill-ok"));
      }
      const msg = document.createElement("span");
      msg.textContent = ` ${issue.message}`;
      li.appendChild(msg);
      ul.appendChild(li);
    }
    return ul;
  }

  function renderUnitCard(item, unit) {
    const card = document.createElement("div");
    card.className = "unit-card";

    const head = document.createElement("div");
    head.className = "row-between";
    const label = document.createElement("strong");
    const epTag = unit.season !== null && unit.episode !== null
      ? `S${String(unit.season).padStart(2, "0")}E${String(unit.episode).padStart(2, "0")} - `
      : "";
    label.textContent = `${epTag}${unit.title}`;
    head.appendChild(label);

    const summary = unit.media_summary || {};
    const codecText = [summary.quality, summary.video_codec, summary.audio_codec, summary.audio_channels]
      .filter(Boolean)
      .join(" / ");
    if (codecText) head.appendChild(makePill(codecText, "pill-info"));
    card.appendChild(head);

    if (unit.video_path) {
      const p = document.createElement("div");
      p.className = "muted mono";
      p.textContent = unit.video_path;
      card.appendChild(p);
    }

    if (unit.issues && unit.issues.length > 0) {
      card.appendChild(renderIssueList(unit.issues));
    }

    const actions = document.createElement("div");
    actions.className = "unit-actions";

    const fixBtn = document.createElement("button");
    fixBtn.type = "button";
    fixBtn.className = "btn btn-accent btn-sm";
    fixBtn.textContent = "Preview autofix";
    fixBtn.addEventListener("click", () => openAutofixPlan(item.id, unit.id));
    actions.appendChild(fixBtn);

    if (unit.video_path) {
      const renBtn = document.createElement("button");
      renBtn.type = "button";
      renBtn.className = "btn btn-secondary btn-sm";
      renBtn.textContent = "Rename";
      renBtn.addEventListener("click", () => openRenameDialog(item, unit));
      actions.appendChild(renBtn);
    }

    const nfoBtn = document.createElement("button");
    nfoBtn.type = "button";
    nfoBtn.className = "btn btn-secondary btn-sm";
    nfoBtn.textContent = unit.nfo_path ? "Edit NFO" : "Create NFO";
    nfoBtn.addEventListener("click", () =>
      openNfoDialog(
        unit.nfo_path || (unit.video_path ? unit.video_path.replace(/\.[^.]+$/, ".nfo") : ""),
        item.media_type === "radarr" ? "movie" : item.media_type === "music-videos" ? "musicvideo" : "episodedetails",
        item.id,
        unit.id
      )
    );
    actions.appendChild(nfoBtn);
    card.appendChild(actions);

    if (unit.sidecars && unit.sidecars.length > 0) {
      const det = document.createElement("details");
      const sum = document.createElement("summary");
      sum.textContent = `Sidecars (${unit.sidecars.length})`;
      det.appendChild(sum);
      const list = document.createElement("ul");
      list.className = "mono muted";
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

    const header = document.createElement("div");
    header.className = "row-between";
    const titleWrap = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.id = "detail-heading";
    h3.textContent = item.year ? `${item.title} (${item.year})` : item.title;
    const pathEl = document.createElement("p");
    pathEl.className = "muted mono";
    pathEl.textContent = item.dir_path;
    titleWrap.append(h3, pathEl);

    const btnWrap = document.createElement("div");
    btnWrap.className = "unit-actions";
    const fixBtn = document.createElement("button");
    fixBtn.type = "button";
    fixBtn.className = "btn btn-accent";
    fixBtn.textContent = "Preview item autofix";
    fixBtn.addEventListener("click", () => openAutofixPlan(item.id, null));
    btnWrap.appendChild(fixBtn);

    if (item.media_type !== "music-videos") {
      const nfoName = item.media_type === "radarr" ? "movie.nfo" : "tvshow.nfo";
      const nfoBtn = document.createElement("button");
      nfoBtn.type = "button";
      nfoBtn.className = "btn btn-secondary";
      nfoBtn.textContent = item.nfo_path ? `Edit ${nfoName}` : `Create ${nfoName}`;
      nfoBtn.addEventListener("click", () =>
        openNfoDialog(
          item.nfo_path || `${item.dir_path}/${nfoName}`,
          item.media_type === "radarr" ? "movie" : "tvshow",
          item.id,
          null
        )
      );
      btnWrap.appendChild(nfoBtn);
    }

    header.append(titleWrap, btnWrap);
    els.detailContent.appendChild(header);

    const artKeys = Object.keys(item.artwork || {});
    if (artKeys.length > 0) {
      const strip = document.createElement("div");
      strip.className = "artwork-strip";
      for (const key of artKeys) {
        const fig = document.createElement("figure");
        fig.className = "art-card";
        const img = document.createElement("img");
        img.src = `/api/artwork?path=${encodeURIComponent(item.artwork[key])}`;
        img.alt = `${item.title} ${key}`;
        img.loading = "lazy";
        img.width = 120;
        img.height = 90;
        const cap = document.createElement("figcaption");
        cap.textContent = key;
        fig.append(img, cap);
        strip.appendChild(fig);
      }
      els.detailContent.appendChild(strip);
    }

    if (item.issues && item.issues.length > 0) {
      const h4 = document.createElement("h4");
      h4.textContent = "Collection issues";
      els.detailContent.appendChild(h4);
      els.detailContent.appendChild(renderIssueList(item.issues));
    }

    if (item.seasons && item.seasons.length > 0) {
      for (const season of item.seasons) {
        const det = document.createElement("details");
        det.className = "season-block";
        det.open = season.units.length <= 12;
        const sum = document.createElement("summary");
        sum.textContent = `${season.name} (${season.units.length} episode(s))`;
        det.appendChild(sum);
        if (season.issues && season.issues.length > 0) {
          det.appendChild(renderIssueList(season.issues));
        }
        for (const unit of season.units) {
          det.appendChild(renderUnitCard(item, unit));
        }
        els.detailContent.appendChild(det);
      }
    } else if (item.units && item.units.length > 0) {
      const h4 = document.createElement("h4");
      h4.textContent = item.media_type === "music-videos" ? "Music videos" : "Media files";
      els.detailContent.appendChild(h4);
      for (const unit of item.units) {
        els.detailContent.appendChild(renderUnitCard(item, unit));
      }
    }
  }

  async function loadState() {
    const data = await api("/api/state");
    state.services = data.services;
    state.libraries = data.libraries;
    renderServices();
    renderLibraries();
    if (!state.activeLibId && state.libraries.length > 0) {
      await selectLibrary(state.libraries[0].id);
    }
  }

  async function selectLibrary(libId) {
    state.activeLibId = libId;
    state.activeItemDetail = null;
    const detail = await api(`/api/libraries/${encodeURIComponent(libId)}`);
    state.activeLibDetail = detail;
    els.activeLibTitle.textContent = detail.name;
    els.activeLibPath.textContent = detail.path;
    els.btnRescanLib.disabled = false;
    els.btnFixLib.disabled = false;
    renderLibraries();
    renderItems();
    renderDetail();
  }

  async function selectItem(itemId) {
    const detail = await api(
      `/api/items/${encodeURIComponent(state.activeLibId)}/${encodeURIComponent(itemId)}`
    );
    state.activeItemDetail = detail;
    renderItems();
    renderDetail();
  }

  async function openAutofixPlan(itemId, unitId) {
    clearNotice();
    try {
      const plan = await api("/api/plan/autofix", {
        method: "POST",
        body: JSON.stringify({
          library_id: state.activeLibId,
          item_id: itemId,
          unit_id: unitId,
        }),
      });
      showPlanDialog(plan);
    } catch (err) {
      showNotice(err.message, "error");
    }
  }

  function showPlanDialog(plan) {
    state.pendingPlanId = plan.plan_id;
    els.confirmScope.textContent = `Scope: ${plan.scope} (${plan.actions.length} action(s))`;
    els.confirmActions.replaceChildren();
    if (plan.warnings && plan.warnings.length > 0) {
      els.confirmWarnings.hidden = false;
      els.confirmWarnings.textContent = plan.warnings.join(" | ");
    } else {
      els.confirmWarnings.hidden = true;
    }

    if (plan.actions.length === 0) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "No fixable actions needed for this selection.";
      els.confirmActions.appendChild(li);
      els.confirmApplyBtn.disabled = true;
    } else {
      els.confirmApplyBtn.disabled = false;
      for (const action of plan.actions) {
        const li = document.createElement("li");
        li.className = "action-card";
        const type = document.createElement("div");
        type.className = "action-type";
        type.textContent = action.action_type;
        const desc = document.createElement("div");
        desc.textContent = action.description;
        li.append(type, desc);
        if (action.src) {
          const s = document.createElement("div");
          s.className = "mono muted";
          s.textContent = `From: ${action.src}`;
          li.appendChild(s);
        }
        if (action.dst) {
          const d = document.createElement("div");
          d.className = "mono";
          d.textContent = `To: ${action.dst}`;
          li.appendChild(d);
        }
        if (action.xml_preview) {
          const pre = document.createElement("pre");
          pre.className = "diff-box";
          const code = document.createElement("code");
          code.textContent = action.xml_preview;
          pre.appendChild(code);
          li.appendChild(pre);
        }
        els.confirmActions.appendChild(li);
      }
    }
    els.confirmRefreshJf.checked = Boolean(
      state.services && state.services.jellyfin && state.services.jellyfin.configured
    );
    els.confirmDialog.showModal();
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
      try {
        await api("/api/rescan", { method: "POST", body: "{}" });
        await loadState();
        if (state.activeLibId) await selectLibrary(state.activeLibId);
        showNotice("Rescanned all libraries.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
      }
    });

    els.btnRescanLib.addEventListener("click", async () => {
      if (!state.activeLibId) return;
      try {
        const res = await api("/api/rescan", {
          method: "POST",
          body: JSON.stringify({ library_id: state.activeLibId }),
        });
        state.libraries = res.libraries;
        await selectLibrary(state.activeLibId);
        showNotice("Rescanned library.", "ok");
      } catch (err) {
        showNotice(err.message, "error");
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

    els.confirmCloseX.addEventListener("click", () => els.confirmDialog.close("cancel"));
    els.confirmDialog.addEventListener("close", async () => {
      const choice = els.confirmDialog.returnValue;
      els.confirmDialog.returnValue = "";
      if (choice !== "confirm" || !state.pendingPlanId) return;
      const planId = state.pendingPlanId;
      state.pendingPlanId = null;
      try {
        const res = await api("/api/plan/apply", {
          method: "POST",
          body: JSON.stringify({
            plan_id: planId,
            refresh_jellyfin: els.confirmRefreshJf.checked,
          }),
        });
        await loadState();
        if (state.activeLibId) await selectLibrary(state.activeLibId);
        const msg = `Applied ${res.applied} action(s).`
          + (res.arr_synced.length ? ` Synced: ${res.arr_synced.join(", ")}.` : "")
          + (res.jellyfin_refreshed ? " Jellyfin refreshed." : "")
          + (res.errors.length ? ` Errors: ${res.errors.join("; ")}` : "");
        showNotice(msg, res.errors.length ? "error" : "ok");
      } catch (err) {
        showNotice(err.message, "error");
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
        els.nfoDiffPreview.querySelector("code").textContent = res.diff || "(no changes)";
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
        els.nfoDiffPreview.querySelector("code").textContent = res.diff || "(no changes)";
      } catch (err) {
        showNotice(err.message, "error");
      }
    });
    els.nfoSaveBtn.addEventListener("click", async () => {
      try {
        const payload = readNfoPayload();
        await api("/api/nfo/save", {
          method: "POST",
          body: JSON.stringify({
            ...payload,
            library_id: state.activeLibId,
            refresh_jellyfin: Boolean(
              state.services && state.services.jellyfin && state.services.jellyfin.configured
            ),
          }),
        });
        els.nfoDialog.close();
        if (state.activeLibId && state.activeItemDetail) {
          const itemId = state.activeItemDetail.id;
          await selectLibrary(state.activeLibId);
          await selectItem(itemId);
        }
        showNotice("Saved NFO metadata.", "ok");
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
        els.renameDialog.close();
        showPlanDialog(plan);
      } catch (err) {
        showNotice(err.message, "error");
      }
    });
  }

  setupLightDismissFallback();
  bindEvents();
  loadState().catch((err) => showNotice(err.message, "error"));
})();
