const THEME_KEY = "relay62_theme";
const rootEl = document.documentElement;
const themeToggle = document.getElementById("themeToggle");
const themeLabel = document.getElementById("themeLabel");

let selectedShortCode = null;
let latestGeneratedUrl = "";
let editingOriginalCode = null;
let currentRange = "24h";
let includeBots = false;

function applyTheme(theme) {
  const normalized = theme === "light" ? "light" : "dark";
  rootEl.setAttribute("data-theme", normalized);
  localStorage.setItem(THEME_KEY, normalized);
  themeLabel.textContent = normalized === "dark" ? "Dark" : "Light";
}

applyTheme(localStorage.getItem(THEME_KEY) || "dark");

themeToggle.addEventListener("click", () => {
  const nextTheme = rootEl.getAttribute("data-theme") === "dark" ? "light" : "dark";
  applyTheme(nextTheme);
});

// Range & Bot Filter Controls
document.querySelectorAll(".range-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".range-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    currentRange = btn.dataset.range;
    const labels = {
      "24h": "Last 24 hours (Local Time)",
      "7d": "Last 7 days (Local Time)",
      "30d": "Last 30 days (Local Time)",
    };
    document.getElementById("trendWindowLabel").textContent = labels[currentRange] || "";
    if (selectedShortCode) loadAnalytics(selectedShortCode);
  });
});

document.getElementById("includeBotsCheck").addEventListener("change", (e) => {
  includeBots = e.target.checked;
  if (selectedShortCode) loadAnalytics(selectedShortCode);
});

// Create Short Link
const shortenForm = document.getElementById("shortenForm");
const longUrlInput = document.getElementById("longUrlInput");
const customAliasInput = document.getElementById("customAliasInput");
const expirySelect = document.getElementById("expirySelect");
const dedupeCheck = document.getElementById("dedupeCheck");
const resultBanner = document.getElementById("resultBanner");
const resultStatusBadge = document.getElementById("resultStatusBadge");
const errorBanner = document.getElementById("errorBanner");
const generatedShortUrl = document.getElementById("generatedShortUrl");
const rateQuotaText = document.getElementById("rateQuotaText");

shortenForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorBanner.classList.add("hidden");
  resultBanner.classList.add("hidden");

  const payload = {
    long_url: longUrlInput.value.trim(),
    custom_alias: customAliasInput.value.trim() || null,
    expires_in_minutes: expirySelect.value ? parseInt(expirySelect.value, 10) : null,
    deduplicate: dedupeCheck.checked,
  };

  try {
    const res = await fetch("/api/shorten", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const data = await res.json();
    if (!res.ok) {
      errorBanner.textContent = data.detail || "Failed to shorten URL.";
      errorBanner.classList.remove("hidden");
      return;
    }

    latestGeneratedUrl = data.short_url;
    generatedShortUrl.href = data.short_url;
    generatedShortUrl.textContent = data.short_url;
    resultStatusBadge.textContent = data.deduplicated ? "DEDUPLICATED" : "302 ACTIVE";
    resultBanner.classList.remove("hidden");
    rateQuotaText.textContent = `Rate Limit Remaining: ${data.rate_limit_remaining} req`;

    longUrlInput.value = "";
    customAliasInput.value = "";
    selectedShortCode = data.short_code;
    await fetchLinks();
    await loadAnalytics(data.short_code);
  } catch (err) {
    errorBanner.textContent = "Network error communicating with backend.";
    errorBanner.classList.remove("hidden");
  }
});

document.getElementById("copyBtn").addEventListener("click", async () => {
  if (!latestGeneratedUrl) return;
  await navigator.clipboard.writeText(latestGeneratedUrl);
  const btn = document.getElementById("copyBtn");
  btn.textContent = "Copied!";
  setTimeout(() => (btn.textContent = "Copy Link"), 1400);
});

document.getElementById("inspectNewBtn").addEventListener("click", () => {
  if (selectedShortCode) loadAnalytics(selectedShortCode);
});

// Edit Drawer Handlers
const editDrawer = document.getElementById("editDrawer");
const editLongUrl = document.getElementById("editLongUrl");
const editAlias = document.getElementById("editAlias");
const editExpiry = document.getElementById("editExpiry");
const editingCodeHint = document.getElementById("editingCodeHint");

function openEditDrawer(item) {
  editingOriginalCode = item.short_code;
  editLongUrl.value = item.long_url;
  editAlias.value = item.short_code;
  editExpiry.value = "";
  editingCodeHint.textContent = `Editing /${item.short_code}`;
  editDrawer.classList.remove("hidden");
  editLongUrl.focus();
}

document.getElementById("closeEditBtn").addEventListener("click", () => {
  editDrawer.classList.add("hidden");
  editingOriginalCode = null;
});

editDrawer.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!editingOriginalCode) return;
  errorBanner.classList.add("hidden");

  const payload = {
    long_url: editLongUrl.value.trim(),
    custom_alias: editAlias.value.trim(),
  };
  if (editExpiry.value !== "") {
    payload.expires_in_minutes = parseInt(editExpiry.value, 10);
  }

  const res = await fetch(`/api/links/${editingOriginalCode}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    errorBanner.textContent = data.detail || "Failed to update link.";
    errorBanner.classList.remove("hidden");
    return;
  }

  selectedShortCode = data.short_code;
  editDrawer.classList.add("hidden");
  editingOriginalCode = null;
  await fetchLinks();
  await loadAnalytics(data.short_code);
});

// Fetch Links & System Health
async function fetchLinks() {
  const res = await fetch("/api/links");
  if (!res.ok) return;
  const data = await res.json();

  document.getElementById("cacheHitLabel").textContent = `Cache Hit: ${data.cache_stats.hit_rate_pct}%`;
  document.getElementById("avgLatencyLabel").textContent = `Avg Redirect: ${data.cache_stats.avg_redirect_ms} ms`;
  document.getElementById("kpiCacheRate").textContent = `${data.cache_stats.hit_rate_pct}%`;
  document.getElementById("kpiHitsMisses").textContent = `${data.cache_stats.hits} / ${data.cache_stats.misses}`;
  document.getElementById("kpiAvgLatency").textContent = `${data.cache_stats.avg_redirect_ms} ms`;

  if (data.infra) {
    const cacheShort = data.infra.cache.includes("redis") ? "Redis" : "Memory";
    document.getElementById("infraLabel").textContent = `${data.infra.database} + ${cacheShort}`;
  }

  const container = document.getElementById("linksList");
  container.innerHTML = "";

  if (!data.links.length) {
    container.innerHTML = `<p class="muted-note">No links minted yet. Create your first short link above.</p>`;
    return;
  }

  data.links.forEach((item) => {
    const row = document.createElement("div");
    row.className = `link-row ${item.short_code === selectedShortCode ? "active-row" : ""}`;
    const fullShort = `${window.location.origin}/${item.short_code}`;

    row.innerHTML = `
      <div class="link-info">
        <div class="link-top">
          <a href="/${item.short_code}" target="_blank" rel="noopener noreferrer" class="code-anchor" data-code="${item.short_code}">/${item.short_code}</a>
          ${item.is_custom_alias ? '<span class="alias-pill">ALIAS</span>' : ""}
          ${item.is_expired ? '<span class="expired-badge">410 EXPIRED</span>' : ""}
        </div>
        <span class="long-url-truncate" title="${item.long_url}">${item.long_url}</span>
      </div>
      <div class="link-controls">
        <span class="click-counter">${item.human_clicks} human / ${item.click_count} total</span>
        <button type="button" class="btn-ghost inspect-btn" data-code="${item.short_code}">Stats</button>
        <button type="button" class="btn-ghost edit-btn">Edit</button>
        <button type="button" class="btn-ghost copy-row-btn" data-url="${fullShort}">Copy</button>
        <button type="button" class="btn-ghost btn-danger-ghost delete-btn" data-code="${item.short_code}">Del</button>
      </div>
    `;
    row.querySelector(".edit-btn").addEventListener("click", () => openEditDrawer(item));
    container.appendChild(row);
  });

  document.querySelectorAll(".inspect-btn").forEach((btn) => {
    btn.addEventListener("click", () => loadAnalytics(btn.dataset.code));
  });

  document.querySelectorAll(".copy-row-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await navigator.clipboard.writeText(btn.dataset.url);
      btn.textContent = "Copied";
      setTimeout(() => (btn.textContent = "Copy"), 1200);
    });
  });

  document.querySelectorAll(".delete-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const code = btn.dataset.code;
      await fetch(`/api/links/${code}`, { method: "DELETE" });
      if (selectedShortCode === code) selectedShortCode = null;
      await fetchLinks();
    });
  });

  document.querySelectorAll(".code-anchor").forEach((anchor) => {
    anchor.addEventListener("click", () => {
      const code = anchor.dataset.code;
      setTimeout(async () => {
        await fetchLinks();
        if (selectedShortCode === code) await loadAnalytics(code);
      }, 450);
    });
  });
}

function formatLocalBucketLabel(pt) {
  const d = pt.timestamp ? new Date(pt.timestamp) : null;
  if (!d || isNaN(d.getTime())) return pt.label;
  if (currentRange === "24h") {
    return d.toLocaleTimeString([], { hour: "numeric", hour12: true });
  }
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}

function renderTimeSeries(series) {
  const container = document.getElementById("timeSeriesChart");
  if (!series || !series.length) {
    container.innerHTML = `<p class="muted-note">No time-series data.</p>`;
    return;
  }
  const values = series.map((pt) => (includeBots ? pt.total : pt.human));
  const maxVal = Math.max(1, ...values);
  const step = currentRange === "24h" ? 4 : Math.ceil(series.length / 6);

  container.innerHTML = series
    .map((pt, idx) => {
      const val = includeBots ? pt.total : pt.human;
      const heightPct = val === 0 ? 4 : Math.max(10, Math.round((val / maxVal) * 82));
      const showTick = idx % step === 0 || idx === series.length - 1;
      const localLabel = formatLocalBucketLabel(pt);
      const tooltipTime = pt.timestamp ? new Date(pt.timestamp).toLocaleString() : pt.key;
      return `
        <div class="trend-col" title="${tooltipTime}: ${val} clicks">
          <div class="trend-bar" style="height: ${heightPct}%;"></div>
          <span class="trend-tick">${showTick ? localLabel : ""}</span>
        </div>
      `;
    })
    .join("");
}

function renderBars(containerId, mapObj) {
  const el = document.getElementById(containerId);
  const entries = Object.entries(mapObj || {});
  const total = entries.reduce((acc, [, v]) => acc + v, 0);

  if (!entries.length || total === 0) {
    el.innerHTML = `<p class="muted-note">No data yet.</p>`;
    return;
  }

  el.innerHTML = entries
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6)
    .map(([label, count]) => {
      const pct = Math.round((count / total) * 100);
      return `
        <div class="bar-item">
          <div class="bar-meta">
            <span>${label}</span>
            <span>${count} (${pct}%)</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width: ${pct}%"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

async function loadAnalytics(shortCode) {
  selectedShortCode = shortCode;
  const res = await fetch(
    `/api/analytics/${shortCode}?range_window=${currentRange}&include_bots=${includeBots}`
  );
  if (!res.ok) return;
  const data = await res.json();

  document.getElementById("inspectorCodePill").textContent = `/${data.short_code}`;
  document.getElementById("inspectorLongUrl").textContent = data.long_url;

  document.getElementById("kpiHumanClicks").textContent = data.metrics.human_clicks;
  document.getElementById("kpiUniqueVisitors").textContent = data.metrics.unique_visitors;
  document.getElementById("kpiBotClicks").textContent = data.metrics.bot_clicks;

  document.getElementById("kpiCacheRate").textContent = `${data.system_health.hit_rate_pct}%`;
  document.getElementById("kpiHitsMisses").textContent = `${data.system_health.hits} / ${data.system_health.misses}`;
  document.getElementById("kpiAvgLatency").textContent = `${data.system_health.avg_redirect_ms} ms`;

  renderTimeSeries(data.time_series);
  renderBars("deviceBreakdown", data.breakdown.devices);
  renderBars("osBreakdown", data.breakdown.os);
  renderBars("browserBreakdown", data.breakdown.browsers);
  renderBars("referrerBreakdown", data.breakdown.referrers);
  renderBars("countryBreakdown", data.breakdown.countries);

  const streamEl = document.getElementById("recentClicksList");
  if (!data.recent_clicks.length) {
    streamEl.innerHTML = `<p class="muted-note">Click /${data.short_code} to record a visit in the background.</p>`;
  } else {
    streamEl.innerHTML = data.recent_clicks
      .map((c) => {
        const timeStr = new Date(c.clicked_at).toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        });
        const botBadge = c.is_bot ? `<span class="bot-tag">BOT</span>` : "";
        return `
          <div class="stream-item">
            <span>${c.device} &bull; ${c.os} &bull; ${c.browser} &bull; ${c.referrer} (${c.country}) ${botBadge}</span>
            <span>${timeStr}</span>
          </div>
        `;
      })
      .join("");
  }

  document.querySelectorAll(".link-row").forEach((r) => {
    const code = r.querySelector(".code-anchor")?.dataset.code;
    r.classList.toggle("active-row", code === shortCode);
  });
}

document.getElementById("refreshLinksBtn").addEventListener("click", async () => {
  await fetchLinks();
  if (selectedShortCode) await loadAnalytics(selectedShortCode);
});

fetchLinks();
