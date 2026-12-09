(() => {
  "use strict";

  const REFRESH_SECONDS = 20;
  const API_URL = "/api/gainers";
  const SKELETON_ROWS = 10;

  const $ = (id) => document.getElementById(id);

  const els = {
    marketPill: $("marketPill"),
    marketText: $("marketText"),
    statCount: $("statCount"),
    statCountSub: $("statCountSub"),
    statTop: $("statTop"),
    statTopSub: $("statTopSub"),
    statAvg: $("statAvg"),
    statUpdated: $("statUpdated"),
    statRefresh: $("statRefresh"),
    tableCard: $("tableCard"),
    tableBody: $("tableBody"),
    tableMeta: $("tableMeta"),
    search: $("search"),
    autoToggle: $("autoToggle"),
    refreshBtn: $("refreshBtn"),
    retryBtn: $("retryBtn"),
    errorBanner: $("errorBanner"),
    bannerTitle: $("bannerTitle"),
    errorText: $("errorText"),
    emptyState: $("emptyState"),
    footerCount: $("footerCount"),
  };

  const state = {
    rows: [],
    sortKey: "pct",
    sortDir: "desc",
    auto: true,
    loading: false,
    hasLoaded: false,
    nextRefreshAt: 0,
  };

  const numberFmt = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  const timeFmt = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });

  const fmtNum = (value) =>
    value === null || value === undefined || Number.isNaN(Number(value))
      ? "—"
      : numberFmt.format(Number(value));

  const fmtSigned = (value) => {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    const n = Number(value);
    return `${n > 0 ? "+" : ""}${numberFmt.format(n)}`;
  };

  const fmtPct = (value) => {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    const n = Number(value);
    return `${n > 0 ? "+" : ""}${numberFmt.format(n)}%`;
  };

  const fmtTime = (iso) => {
    if (!iso) return "—";
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? "—" : timeFmt.format(date);
  };

  const trendClass = (value) => {
    const n = Number(value);
    if (!Number.isFinite(n) || n === 0) return "";
    return n > 0 ? "pos" : "neg";
  };

  /* ------------------------------------------------------------- loading */

  function setLoading(isLoading) {
    els.tableCard.classList.toggle("is-loading", isLoading);
    els.tableCard.setAttribute("aria-busy", isLoading ? "true" : "false");
    els.refreshBtn.disabled = isLoading;
    els.refreshBtn.classList.toggle("is-loading", isLoading);
  }

  function renderSkeleton() {
    const fragment = document.createDocumentFragment();
    for (let i = 0; i < SKELETON_ROWS; i += 1) {
      const tr = document.createElement("tr");
      tr.className = "skeleton-row";
      const widths = ["tiny", "short", "", "", "short", "short", "short"];
      widths.forEach((size, index) => {
        const td = document.createElement("td");
        if (index === 4 || index === 5 || index === 6) td.className = "col-num";
        if (index === 3) td.className = "col-group";
        if (index === 0) td.className = "col-rank";
        const bar = document.createElement("span");
        bar.className = `shimmer ${size}`.trim();
        td.appendChild(bar);
        tr.appendChild(td);
      });
      fragment.appendChild(tr);
    }
    els.tableBody.replaceChildren(fragment);
    els.emptyState.hidden = true;
  }

  /* --------------------------------------------------------------- banner */

  function showBanner(kind, title, message) {
    els.errorBanner.hidden = false;
    els.errorBanner.classList.toggle("banner-warning", kind === "warning");
    els.bannerTitle.textContent = title;
    els.errorText.textContent = message || "";
  }

  function hideBanner() {
    els.errorBanner.hidden = true;
  }

  /* ------------------------------------------------------------ rendering */

  function visibleRows() {
    const query = els.search.value.trim().toLowerCase();
    let rows = state.rows;
    if (query) {
      rows = rows.filter((row) =>
        `${row.name || ""} ${row.symbol || ""} ${row.code || ""}`
          .toLowerCase()
          .includes(query)
      );
    }

    const dir = state.sortDir === "asc" ? 1 : -1;
    const key = state.sortKey;

    return rows.slice().sort((a, b) => {
      const av = key === "pct" ? a.pct_change : key === "ltp" ? a.ltp : a[key];
      const bv = key === "pct" ? b.pct_change : key === "ltp" ? b.ltp : b[key];

      if (av === null || av === undefined) return bv === null || bv === undefined ? 0 : 1;
      if (bv === null || bv === undefined) return -1;

      if (typeof av === "string" || typeof bv === "string") {
        return String(av).localeCompare(String(bv), "en", { numeric: true }) * dir;
      }
      return (Number(av) - Number(bv)) * dir;
    });
  }

  function updateSortHeaders() {
    document.querySelectorAll("th[data-sort]").forEach((th) => {
      const active = th.dataset.sort === state.sortKey;
      th.setAttribute(
        "aria-sort",
        active ? (state.sortDir === "asc" ? "ascending" : "descending") : "none"
      );
    });
  }

  function buildRow(row, rank) {
    const tr = document.createElement("tr");

    const rankCell = document.createElement("td");
    rankCell.className = "col-rank";
    rankCell.textContent = String(rank);
    tr.appendChild(rankCell);

    const codeCell = document.createElement("td");
    codeCell.className = "col-code";
    codeCell.textContent = row.code || "—";
    tr.appendChild(codeCell);

    const companyCell = document.createElement("td");
    const company = document.createElement("div");
    company.className = "company";

    const displayName = row.name || row.symbol || "Unknown company";
    if (row.url && /^https?:\/\//i.test(row.url)) {
      const link = document.createElement("a");
      link.className = "company-name";
      link.href = row.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = displayName;
      link.title = displayName;
      company.appendChild(link);
    } else {
      const name = document.createElement("span");
      name.className = "company-name";
      name.textContent = displayName;
      name.title = displayName;
      company.appendChild(name);
    }

    if (row.symbol && row.symbol !== displayName) {
      const symbol = document.createElement("span");
      symbol.className = "company-symbol";
      symbol.textContent = row.symbol;
      company.appendChild(symbol);
    }
    companyCell.appendChild(company);
    tr.appendChild(companyCell);

    const groupCell = document.createElement("td");
    groupCell.className = "col-group";
    if (row.group) {
      const badge = document.createElement("span");
      badge.className = "group-badge";
      badge.textContent = row.group;
      groupCell.appendChild(badge);
    }
    tr.appendChild(groupCell);

    const ltpCell = document.createElement("td");
    ltpCell.className = "col-num";
    const price = document.createElement("span");
    price.className = "price";
    price.textContent = fmtNum(row.ltp);
    ltpCell.appendChild(price);
    tr.appendChild(ltpCell);

    const changeCell = document.createElement("td");
    changeCell.className = "col-num col-change";
    const change = document.createElement("span");
    change.className = `change ${trendClass(row.change)}`.trim();
    change.textContent = fmtSigned(row.change);
    changeCell.appendChild(change);
    tr.appendChild(changeCell);

    const pctCell = document.createElement("td");
    pctCell.className = "col-num";
    const pct = document.createElement("span");
    pct.className = `pct ${trendClass(row.pct_change)}`.trim();
    pct.textContent = fmtPct(row.pct_change);
    pctCell.appendChild(pct);
    tr.appendChild(pctCell);

    return tr;
  }

  function renderRows() {
    const rows = visibleRows();
    const fragment = document.createDocumentFragment();
    rows.forEach((row, index) => fragment.appendChild(buildRow(row, index + 1)));
    els.tableBody.replaceChildren(fragment);

    if (rows.length === 0) {
      els.emptyState.hidden = false;
      els.emptyState.textContent = state.rows.length
        ? "No companies match your search."
        : "No live data yet. Use Refresh to try again.";
    } else {
      els.emptyState.hidden = true;
    }

    els.footerCount.textContent = state.rows.length
      ? `${rows.length} of ${state.rows.length} companies`
      : "No data";

    updateSortHeaders();
  }

  /* --------------------------------------------------------------- stats */

  function updateSummary(data) {
    const rows = state.rows;
    const count = rows.length;
    els.statCount.textContent = count ? String(count) : "—";
    els.statCountSub.textContent = data.cached
      ? `Cached ${Math.max(1, Math.round(data.age_seconds || 0))}s ago`
      : "Live from BSE";

    const withPct = rows.filter((row) => Number.isFinite(Number(row.pct_change)));
    const top = withPct.reduce(
      (best, row) => (best === null || Number(row.pct_change) > Number(best.pct_change) ? row : best),
      null
    );

    if (top) {
      els.statTop.textContent = fmtPct(top.pct_change);
      els.statTop.classList.add("is-gain");
      els.statTopSub.textContent = top.symbol
        ? `${top.symbol}${top.name && top.name !== top.symbol ? ` · ${top.name}` : ""}`
        : top.name || "Highest % change";
    } else {
      els.statTop.textContent = "—";
      els.statTop.classList.remove("is-gain");
      els.statTopSub.textContent = "Highest % change";
    }

    if (withPct.length) {
      const average =
        withPct.reduce((sum, row) => sum + Number(row.pct_change), 0) / withPct.length;
      els.statAvg.textContent = fmtPct(average);
      els.statAvg.classList.toggle("is-gain", average > 0);
    } else {
      els.statAvg.textContent = "—";
      els.statAvg.classList.remove("is-gain");
    }

    els.statUpdated.textContent = data.fetched_at
      ? `${fmtTime(data.fetched_at)} IST`
      : "—";
  }

  function updateMeta(data) {
    const bits = [];
    if (data.fetched_at) bits.push(`Updated ${fmtTime(data.fetched_at)} IST`);
    bits.push(`${state.rows.length} companies`);
    if (data.cached) {
      bits.push(`cached ${Math.max(1, Math.round(data.age_seconds || 0))}s ago`);
    }
    if (data.source === "api-fallback") bits.push("BSE JSON fallback");
    els.tableMeta.textContent = bits.join(" · ");
  }

  function updateMarket(data) {
    els.marketPill.classList.remove("pill-live", "pill-closed", "pill-error", "pill-muted");
    if (data.market_open) {
      els.marketPill.classList.add("pill-live");
      els.marketText.textContent = "Market open";
    } else {
      els.marketPill.classList.add("pill-closed");
      els.marketText.textContent = "Market closed";
    }
  }

  function updateCountdown() {
    if (!state.auto) {
      els.statRefresh.textContent = "Auto-refresh paused";
      return;
    }
    if (state.loading) {
      els.statRefresh.textContent = "Refreshing…";
      return;
    }
    if (!state.nextRefreshAt) {
      els.statRefresh.textContent = `Auto-refresh every ${REFRESH_SECONDS}s`;
      return;
    }

    const remaining = Math.max(
      0,
      Math.ceil((state.nextRefreshAt - Date.now()) / 1000)
    );
    els.statRefresh.textContent = `Auto-refresh in ${remaining}s`;

    if (remaining <= 0) {
      fetchData(false);
    }
  }

  /* -------------------------------------------------------------- fetching */

  function applyData(data) {
    state.rows = Array.isArray(data.rows) ? data.rows : [];
    state.hasLoaded = true;

    if (data.warning) {
      showBanner("warning", "Showing cached data.", data.warning);
    } else {
      hideBanner();
    }

    updateSummary(data);
    updateMeta(data);
    updateMarket(data);
    renderRows();
  }

  async function fetchData(force) {
    if (state.loading) return;

    state.loading = true;
    setLoading(true);
    if (!state.hasLoaded) renderSkeleton();

    try {
      const response = await fetch(force ? `${API_URL}?refresh=1` : API_URL, {
        cache: "no-store",
        headers: { Accept: "application/json" },
      });

      let data = null;
      try {
        data = await response.json();
      } catch {
        data = null;
      }

      if (!response.ok || !data || data.ok === false) {
        const message =
          (data && (data.error || data.detail)) ||
          `The server returned ${response.status}.`;
        throw new Error(message);
      }

      applyData(data);
    } catch (error) {
      showBanner(
        "error",
        "Couldn’t refresh live data.",
        error && error.message ? error.message : "Unexpected network error."
      );
      els.marketPill.classList.remove("pill-live", "pill-closed", "pill-muted");
      els.marketPill.classList.add("pill-error");
      els.marketText.textContent = "Connection issue";

      if (!state.hasLoaded) {
        state.hasLoaded = true;
        renderRows();
        els.statCountSub.textContent = "No data yet";
      }
    } finally {
      state.loading = false;
      setLoading(false);
      state.nextRefreshAt = Date.now() + REFRESH_SECONDS * 1000;
      updateCountdown();
    }
  }

  /* --------------------------------------------------------------- events */

  els.refreshBtn.addEventListener("click", () => fetchData(true));
  els.retryBtn.addEventListener("click", () => fetchData(true));

  els.autoToggle.addEventListener("change", () => {
    state.auto = els.autoToggle.checked;
    state.nextRefreshAt = state.auto
      ? Date.now() + REFRESH_SECONDS * 1000
      : 0;
    updateCountdown();
  });

  els.search.addEventListener("input", renderRows);

  document.querySelectorAll("th[data-sort]").forEach((th) => {
    th.tabIndex = 0;
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (state.sortKey === key) {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      } else {
        state.sortKey = key;
        state.sortDir = key === "name" || key === "code" ? "asc" : "desc";
      }
      renderRows();
    });
    th.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        th.click();
      }
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && document.activeElement !== els.search) {
      event.preventDefault();
      els.search.focus();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.auto && state.hasLoaded) {
      if (Date.now() >= state.nextRefreshAt) fetchData(false);
    }
  });

  setInterval(updateCountdown, 1000);

  /* ----------------------------------------------------------------- init */

  renderSkeleton();
  updateCountdown();
  fetchData(false);
})();
