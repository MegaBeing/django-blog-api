/* Post admin: Markdown editor (EasyMDE) with server-rendered preview and an "Insert asset" picker. */
(function () {
  const cfg = JSON.parse(document.getElementById("post-editor-config").textContent);
  const body = document.getElementById("id_body");
  const format = document.getElementById("id_format");
  const website = document.getElementById("id_website");
  const legacy = document.querySelector("fieldset.legacy-html");
  if (!body || typeof EasyMDE === "undefined") return;

  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

  let previewTimer;
  function serverPreview(plain, preview) {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(async () => {
      try {
        const r = await fetch(cfg.previewUrl, {
          method: "POST", credentials: "same-origin",
          headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
          body: JSON.stringify({source: plain, format: "markdown", website: website && website.value}),
        });
        const d = await r.json();
        const warn = (d.warnings || []).map((w) => `<div class="post-preview-warning">${esc(w)}</div>`).join("");
        preview.innerHTML = warn + (d.html || "") + `<p style="color:#888;font-size:12px">≈ ${d.reading_minutes || 0} min read</p>`;
      } catch (e) {
        preview.innerHTML = `<div class="post-preview-warning">Preview failed: ${esc(e.message)}</div>`;
      }
    }, 300);
    return preview.innerHTML || "Rendering…";
  }

  const mde = new EasyMDE({
    element: body,
    spellChecker: false,
    autoDownloadFontAwesome: true,
    forceSync: true,
    minHeight: "420px",
    status: ["lines", "words"],
    placeholder: "Paste your AI-written post here (copy it as Markdown)…",
    previewRender: serverPreview,
    toolbar: [
      "heading-2", "heading-3", "bold", "italic", "|", "quote", "unordered-list", "ordered-list", "table", "|", "link",
      {name: "insert-asset", action: () => openPicker(), className: "fa fa-picture-o", title: "Insert asset (photo from this website)"},
      "|", "preview", "side-by-side", "fullscreen", "|", "guide",
    ],
  });

  // Show the Markdown editor or the legacy HTML editor depending on Format.
  function syncFormat() {
    const md = !format || format.value === "markdown";
    const row = body.closest(".form-row");
    if (row) row.style.display = md ? "" : "none";
    if (legacy) {
      legacy.style.display = md ? "none" : "";
      if (!md) legacy.classList.remove("collapsed");
      const details = legacy.querySelector("details");
      if (details && !md) details.open = true;
    }
    if (md) setTimeout(() => mde.codemirror.refresh(), 0);
  }
  if (format) format.addEventListener("change", syncFormat);
  syncFormat();

  // ---- Asset picker ---------------------------------------------------------------
  let state = {q: "", page: 1};
  function openPicker() {
    if (!website || !website.value) { alert("Choose the post's website first."); return; }
    const wrap = document.createElement("div");
    wrap.className = "asset-picker-backdrop";
    wrap.innerHTML = `
      <div class="asset-picker" role="dialog" aria-label="Insert asset">
        <header><strong>Insert asset</strong><input type="search" placeholder="Search by code, e.g. S-17" value="${esc(state.q)}"><button type="button" class="button" data-close>Close</button></header>
        <div class="grid"><p>Loading…</p></div>
        <footer><button type="button" class="button" data-prev>← Prev</button><span data-info></span><button type="button" class="button" data-next>Next →</button></footer>
      </div>`;
    document.body.appendChild(wrap);
    const grid = wrap.querySelector(".grid"), info = wrap.querySelector("[data-info]"), input = wrap.querySelector("input");
    let totalPages = 1, t;
    const close = () => { wrap.remove(); document.removeEventListener("keydown", onKey); };
    const onKey = (e) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", onKey);
    wrap.addEventListener("click", (e) => { if (e.target === wrap || e.target.hasAttribute("data-close")) close(); });

    async function load() {
      grid.innerHTML = "<p>Loading…</p>";
      const u = new URL(cfg.assetSearchUrl, location.origin);
      u.searchParams.set("website", website.value);
      u.searchParams.set("page", state.page);
      if (state.q) u.searchParams.set("q", state.q);
      const d = await (await fetch(u, {credentials: "same-origin"})).json();
      totalPages = d.total_pages || 1;
      info.textContent = `${d.count || 0} photos · page ${d.page || 1} of ${totalPages}`;
      grid.innerHTML = "";
      if (d.error) { grid.innerHTML = `<p>${esc(d.error)}</p>`; return; }
      if (!d.results.length) { grid.innerHTML = "<p>No photos match.</p>"; return; }
      for (const a of d.results) {
        const b = document.createElement("button");
        b.type = "button"; b.className = "tile";
        b.innerHTML = `<img src="${esc(a.url)}" alt="" loading="lazy"><span><b>${esc(a.code)}</b><br>${esc([a.category, a.type].filter(Boolean).join(" · "))}</span>`;
        b.addEventListener("click", () => {
          const alt = a.alt || [a.category, a.type, a.code].filter(Boolean).join(" ");
          const cm = mde.codemirror;
          cm.replaceSelection(`![${alt.replace(/[\[\]]/g, "")}](asset:${a.code})\n`);
          cm.focus();
          close();
        });
        grid.appendChild(b);
      }
    }
    input.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { state = {q: input.value.trim(), page: 1}; load(); }, 300); });
    wrap.querySelector("[data-prev]").addEventListener("click", () => { if (state.page > 1) { state.page--; load(); } });
    wrap.querySelector("[data-next]").addEventListener("click", () => { if (state.page < totalPages) { state.page++; load(); } });
    input.focus();
    load();
  }
})();
