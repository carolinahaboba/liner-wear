// liner-wear web app: plain JS, hash routes
//   #/                         implant families
//   #/i/<implant>[/<design>]   one implant: drop zone, reference, results, cohort
//   #/r/<implant>/<design>/<id> one measured liner
//   #/v/<implant>              gallery: every liner, wear over intensity, same frame per design
//   #/g/<implant>              group comparison (designs side by side: wear and pits)
//   #/settings
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const view = () => $("#view");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v, d = 1) => (v === null || v === undefined || v === "" ? "–" : Number(v).toFixed(d));
const enc = encodeURIComponent;

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
  if (!r.ok || j.ok === false) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

function pollJob(id, onUpdate) {
  return new Promise((resolve, reject) => {
    const tick = async () => {
      try {
        const j = await api(`/api/jobs/${id}`);
        onUpdate && onUpdate(j);
        if (j.status === "running") return setTimeout(tick, 700);
        j.status === "done" ? resolve(j) : reject(new Error(j.error || "failed"));
      } catch (e) { reject(e); }
    };
    tick();
  });
}

// running jobs badge
setInterval(async () => {
  try {
    const { jobs } = await api("/api/jobs");
    const el = $("#jobs-indicator");
    el.classList.toggle("hidden", !jobs.length);
    el.textContent = jobs.map((j) => (j.kind === "rebuild" ? `rebuilding ${j.label.split("/")[1]} reference…` : `measuring ${j.label}…`)).join(" · ");
  } catch (e) {}
}, 2500);

// ------------------------------------------------------------ router
window.addEventListener("hashchange", route);
route();
function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  Plotly.purge && document.querySelectorAll(".js-plotly-plot").forEach((p) => Plotly.purge(p));
  if (parts[0] === "i") return implantPage(parts[1], parts[2]);
  if (parts[0] === "r") return resultPage(parts[1], parts[2], parts[3]);
  if (parts[0] === "g") return groupsPage(parts[1] || "poly-uka");
  if (parts[0] === "v") return galleryPage(parts[1] || "poly-uka");
  if (parts[0] === "settings") return settingsPage();
  return homePage();
}

function err(e) { view().insertAdjacentHTML("afterbegin", `<div class="banner bad">${esc(e.message || e)}</div>`); }

// ------------------------------------------------------------ home
async function homePage() {
  const { implants, data_dir } = await api("/api/implants");
  view().innerHTML = `
    <h1>Implants</h1>
    <p class="muted">Choose an implant family. Each design has a reference ("never used") surface learned from retrieved implants.</p>
    <div class="grid cards">
      ${implants.map((im) => `
        <div class="card implant-card" onclick="location.hash='#/i/${enc(im.id)}'">
          <h2>${esc(im.name)}</h2>
          <p class="muted small">${esc(im.description)}</p>
          ${im.designs.map((d) => `<div class="row small" style="margin:6px 0">
              <b style="min-width:60px">${esc(d.name)}</b>
              <span class="pill">reference ${esc(d.reference.version)}</span>
              <span class="pill grey">${d.n_cohort} liners in reference</span>
              <span class="pill grey">${d.n_results} measured</span></div>`).join("")}
          <a href="#/v/${enc(im.id)}" onclick="event.stopPropagation()" class="small">All liners: wear maps ›</a> &nbsp;
          <a href="#/g/${enc(im.id)}" onclick="event.stopPropagation()" class="small">Compare ${im.designs.map((d) => esc(d.name)).join(" vs ")}: wear and pits ›</a>
        </div>`).join("")}
      <div class="card implant-card disabled"><h2>More implants</h2><p class="muted small">New implant families (e.g. TKA inserts, hip liners) can be added as new sections.</p></div>
    </div>
    <p class="muted small">Data folder: ${esc(data_dir)}</p>`;
}

// ------------------------------------------------------------ implant
async function implantPage(implant, design) {
  const { implants } = await api("/api/implants");
  const im = implants.find((x) => x.id === implant);
  if (!im) return (view().innerHTML = "<p>Unknown implant.</p>");
  design = design || localStorage.getItem(`design:${implant}`) || im.designs[0].name;
  localStorage.setItem(`design:${implant}`, design);
  view().innerHTML = `
    <div class="muted small"><a href="#/">Implants</a> ›</div>
    <h1>${esc(im.name)}</h1>
    <p class="muted">${esc(im.description)}</p>
    <div class="card">
      <div id="drop" class="drop">
        <b>Drop a .redx scan here</b> <span class="muted">or click to choose files</span>
        <div class="muted small">Wear is measured against the reference of its design. Clean liners (no warnings) are then added to the reference cohort, and the reference is rebuilt and checked automatically.</div>
        <input id="file" type="file" accept=".redx" multiple class="hidden">
      </div>
      <div class="opts">
        <label>Design <select id="opt-design"><option value="auto">detect automatically</option>
          ${im.designs.map((d) => `<option>${esc(d.name)}</option>`).join("")}</select></label>
        <label>Side <select id="opt-side"><option value="">from file name</option><option>L</option><option>R</option></select></label>
      </div>
      <div id="upload-status"></div>
    </div>
    <div class="tabs">${im.designs.map((d) => `<button class="${d.name === design ? "on" : ""}" onclick="location.hash='#/i/${enc(implant)}/${enc(d.name)}'">${esc(d.name)}</button>`).join("")}
      <span class="spacer"></span><button style="align-self:center" onclick="location.hash='#/v/${enc(implant)}'">All liners: wear maps ›</button>
      <button style="align-self:center" onclick="location.hash='#/g/${enc(implant)}'">Compare ${im.designs.map((d) => esc(d.name)).join(" vs ")}: wear and pits ›</button></div>
    <div id="design-body"><p class="muted">Loading…</p></div>`;
  setupDrop(implant);
  designBody(implant, design);
}

function setupDrop(implant) {
  const drop = $("#drop"), input = $("#file");
  drop.onclick = () => input.click();
  input.onchange = () => uploadFiles(implant, [...input.files]);
  ["dragenter", "dragover"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (ev) => uploadFiles(implant, [...ev.dataTransfer.files]));
}

async function uploadFiles(implant, files) {
  files = files.filter((f) => f.name.toLowerCase().endsWith(".redx"));
  const box = $("#upload-status");
  if (!files.length) { box.innerHTML = `<div class="banner bad" style="margin-top:12px">Please drop .redx files.</div>`; return; }
  let last = null;
  for (const f of files) {
    box.innerHTML = `<div style="margin-top:14px"><b>${esc(f.name)}</b> <span class="muted">uploading…</span><div class="log" id="ulog"></div></div>`;
    const fd = new FormData();
    fd.append("file", f); fd.append("design", $("#opt-design").value); fd.append("side", $("#opt-side").value);
    try {
      const { job } = await api(`/api/implants/${enc(implant)}/measure`, { method: "POST", body: fd });
      const done = await pollJob(job.id, (j) => { const l = $("#ulog"); if (l) { l.textContent = j.log.join("\n"); l.scrollTop = 1e9; } });
      last = done.result;
    } catch (e) {
      box.innerHTML = `<div class="banner bad" style="margin-top:12px">${esc(f.name)}: ${esc(e.message)}</div>`;
      return;
    }
  }
  if (last) location.hash = `#/r/${enc(implant)}/${enc(last.design)}/${enc(last.id)}`;
}

async function designBody(implant, design) {
  const el = $("#design-body");
  let d;
  try { d = await api(`/api/implants/${enc(implant)}/${enc(design)}`); } catch (e) { el.innerHTML = `<div class="banner bad">${esc(e.message)}</div>`; return; }
  const r = d.reference;
  const flagged = (s) => (s.flags ? `<span class="pill warn" title="${esc(s.flags)}">check</span>` : `<span class="pill ok">ok</span>`);
  el.innerHTML = `
    <div class="grid two">
      <div class="card">
        <h2>${esc(design)} reference surface <span class="pill">${esc(r.version)}</span></h2>
        <div class="metrics">
          <div class="metric"><div class="v">${r.n_liners}</div><div class="k">liners it is built from</div></div>
          <div class="metric"><div class="v">${fmt(r.loo_median_um, 0)} µm</div><div class="k">typical reference error (leave-one-out median)</div></div>
          <div class="metric"><div class="v">${fmt(r.depth_mm, 2)} mm</div><div class="k">dish depth (median-size liner)</div></div>
          <div class="metric"><div class="v">${radiusText(r)}</div><div class="k">curvature radius at the deepest point (AP / ML)</div></div>
        </div>
        <p class="muted small">Over a ${fmt(r.size_mm[1], 0)} × ${fmt(r.size_mm[0], 0)} mm outline (median-size liner). Polynomial order ${r.order}, '${esc(r.model)}' size model.</p>
        <p class="muted small">${r.validation ? "Validated: " + esc(r.validation) + ". " : ""}Created ${esc(r.created)}.</p>
        <div class="row">
          <button id="rebuild-btn">Rebuild reference now</button>
          <span class="muted small">Uses all included cohort liners; adopted only if the leave-one-out error is not worse.</span>
        </div>
        <div id="rebuild-log"></div>
      </div>
      <div class="card">
        <div class="row"><span class="muted small">Height</span><div class="seg" id="ref-exag">
          <button data-v="1">true scale</button><button data-v="5">×5</button><button data-v="10">×10</button></div></div>
        <div id="refplot" style="height:380px"></div>
        <p class="muted small">Drag to rotate. Left liners are mirrored onto this right-side reference.</p></div>
    </div>

    <div class="card">
      <div class="row"><h2 style="margin:0">Measured liners</h2><span class="spacer"></span>
        <a href="/api/implants/${enc(implant)}/${enc(design)}/results.csv"><button>Download CSV</button></a></div>
      ${d.results.length ? `<table style="margin-top:10px"><tr><th>Liner</th><th>Measured</th><th class="num">Volume mm³</th><th class="num">Max depth µm</th>
        <th class="num">Worn area mm²</th><th class="num">Ref. error µm</th><th>Reference</th><th>Check</th><th>In reference</th></tr>
        ${d.results.map((s) => `<tr class="click" onclick="location.hash='#/r/${enc(implant)}/${enc(design)}/${enc(s.id)}'">
          <td><b>${esc(s.name)}</b></td><td class="small muted">${esc((s.date || "").replace("T", " "))}</td>
          <td class="num">${fmt(s.volume_mm3)}</td><td class="num">${fmt(s.max_depth_um, 0)}</td><td class="num">${fmt(s.worn_area_mm2)}</td>
          <td class="num">${fmt(s.ref_error_um, 0)}</td>
          <td>${esc(s.ref_version)}${s.ref_version !== r.version ? ' <span class="pill grey" title="measured with an older reference">older</span>' : ""}</td>
          <td>${flagged(s)}</td><td>${s.in_cohort ? '<span class="pill ok">yes</span>' : '<span class="pill grey">no</span>'}</td></tr>`).join("")}
      </table>` : `<p class="muted">Nothing measured yet. Drop a scan above.</p>`}
    </div>

    <div class="card">
      <details><summary><b>Reference cohort</b>: ${d.cohort.filter((c) => c.status === "included").length} included, ${d.cohort.filter((c) => c.status !== "included").length} excluded</summary>
      <p class="muted small">Wear of each cohort liner is measured against a reference built <i>without</i> it (leave-one-out), from the latest rebuild.</p>
      <table><tr><th>Liner</th><th>Status</th><th class="num">Volume mm³</th><th class="num">Max depth µm</th><th class="num">Ref. error µm</th><th class="num">Depth factor</th><th>Added</th><th></th></tr>
      ${d.cohort.map((c) => `<tr><td>${esc(c.name)}</td>
        <td>${c.status === "included" ? '<span class="pill ok">included</span>' : `<span class="pill grey" title="${esc(c.reason)}">excluded</span> <span class="small muted">${esc(c.reason)}</span>`}</td>
        <td class="num">${fmt(c.loo?.volume_mm3)}</td><td class="num">${fmt(c.loo?.max_depth_um, 0)}</td><td class="num">${fmt(c.loo?.ref_error_um, 0)}</td>
        <td class="num">${fmt(c.loo?.depth_factor, 2)}</td><td class="small muted">${esc((c.added || "").slice(0, 10))}</td>
        <td><button class="small" data-name="${esc(c.name)}" data-to="${c.status === "included" ? "excluded" : "included"}">${c.status === "included" ? "Exclude" : "Include"}</button></td></tr>`).join("")}
      </table></details>
    </div>

    <div class="card">
      <details><summary><b>Reference history</b>: ${d.builds.length} rebuilds</summary>
      <table><tr><th>Date</th><th>Result</th><th>Version</th><th class="num">Liners</th><th class="num">LOO error µm (before)</th><th class="num">Shape change µm</th><th>Why</th><th></th></tr>
      ${d.builds.map((b) => `<tr><td class="small">${esc(b.date.replace("T", " "))}</td>
        <td><span class="pill ${b.decision === "adopted" ? "ok" : b.decision === "rejected" ? "warn" : "grey"}">${esc(b.decision)}</span></td>
        <td>${esc(b.version_before)} → ${esc(b.version_after)}</td><td class="num">${b.n_used}</td>
        <td class="num">${fmt(b.loo_median_um)} (${fmt(b.old_loo_median_um)})</td><td class="num">${fmt(b.shape_change_rms_um)}</td>
        <td class="small">${esc(b.reason)}</td>
        <td>${b.decision === "rejected" ? `<button class="small" data-adopt="${esc(b.id)}">Adopt anyway</button>` : ""}</td></tr>`).join("")}
      </table></details>
    </div>`;

  refPlot(implant, design, r);
  $("#rebuild-btn").onclick = async () => {
    try { const { job } = await post(`/api/implants/${enc(implant)}/${enc(design)}/rebuild`); followRebuild(job.id, implant, design); } catch (e) { err(e); }
  };
  if (d.rebuild_job) followRebuild(d.rebuild_job.id, implant, design);
  el.querySelectorAll("button[data-name]").forEach((b) => (b.onclick = async () => {
    const reason = b.dataset.to === "excluded" ? prompt(`Why exclude ${b.dataset.name}?`, "set by hand") : "";
    if (reason === null) return;
    try { await post(`/api/implants/${enc(implant)}/${enc(design)}/cohort/${enc(b.dataset.name)}`, { status: b.dataset.to, reason }); designBody(implant, design); } catch (e) { err(e); }
  }));
  el.querySelectorAll("button[data-adopt]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Adopt this rebuilt reference even though its error was worse?")) return;
    try { await post(`/api/implants/${enc(implant)}/${enc(design)}/adopt/${enc(b.dataset.adopt)}`); designBody(implant, design); } catch (e) { err(e); }
  }));
}

function followRebuild(id, implant, design) {
  const box = $("#rebuild-log");
  if (!box) return;
  $("#rebuild-btn").disabled = true;
  box.innerHTML = `<div class="log" style="margin-top:10px"></div>`;
  pollJob(id, (j) => { const l = box.querySelector(".log"); if (l) { l.textContent = j.log.join("\n"); l.scrollTop = 1e9; } })
    .then(() => setTimeout(() => designBody(implant, design), 800))
    .catch((e) => { box.insertAdjacentHTML("beforeend", `<div class="banner bad">${esc(e.message)}</div>`); $("#rebuild-btn").disabled = false; });
}

function radiusText(r) {
  const t = (v) => (v ? `${v} mm` : "flat");
  return `${t(r.radius_ap_mm)} / ${t(r.radius_ml_mm)}`;
}

async function refPlot(implant, design, info) {
  const s = await api(`/api/implants/${enc(implant)}/${enc(design)}/reference_surface`);
  const exag = () => +(localStorage.getItem("refExag") || 5);
  const span = Math.max(info.size_mm[0], info.size_mm[1]);
  const aspect = () => ({ x: info.size_mm[0] / span, y: info.size_mm[1] / span, z: Math.max(0.02, (info.depth_mm / span) * exag()) });
  const draw = () => Plotly.react("refplot", [{ type: "surface", x: s.x, y: s.y, z: s.z, colorscale: "Viridis", showscale: true,
    colorbar: { title: { text: "mm", side: "right" }, len: 0.7 },
    contours: { z: { show: true, usecolormap: false, color: "white", width: 1, start: -3, end: 0, size: 0.1 } },
    hovertemplate: "x %{x:.1f} mm<br>y %{y:.1f} mm<br>%{z:.3f} mm<extra></extra>" }],
  { margin: { l: 0, r: 0, t: 0, b: 0 }, scene: { aspectmode: "manual", aspectratio: aspect(),
    xaxis: { title: { text: "ML (mm)" } }, yaxis: { title: { text: "AP (mm)" } }, zaxis: { title: { text: "mm" } },
    camera: { eye: { x: 0.9, y: -1.5, z: 0.8 } },
    annotations: [] } }, { displaylogo: false, responsive: true });
  const seg = $("#ref-exag");
  seg.querySelectorAll("button").forEach((b) => {
    b.classList.toggle("on", +b.dataset.v === exag());
    b.onclick = () => { localStorage.setItem("refExag", b.dataset.v); seg.querySelectorAll("button").forEach((o) => o.classList.toggle("on", o === b)); draw(); };
  });
  draw();
}

// ------------------------------------------------------------ result
const VIEW = Object.assign({ mode: "side", irange: "auto", rot: 0, fh: false, fv: false, wlim: 0, op: 0.55, exag: "3", showref: false, clean: "0", pits: true },
  JSON.parse(localStorage.getItem("view") || "{}"));
const saveView = () => localStorage.setItem("view", JSON.stringify(VIEW));

async function resultPage(implant, design, rid) {
  let d;
  try { d = await api(`/api/results/${enc(implant)}/${enc(design)}/${enc(rid)}`); } catch (e) { view().innerHTML = `<div class="banner bad">${esc(e.message)}</div>`; return; }
  const s = d.summary;
  const flags = s.flags ? s.flags.split(" | ") : [];
  const base = `/api/results/${enc(implant)}/${enc(design)}/${enc(rid)}`;
  view().innerHTML = `
    <div class="muted small"><a href="#/">Implants</a> › <a href="#/i/${enc(implant)}/${enc(design)}">${esc(design)}</a> ›</div>
    <div class="row"><h1>${esc(s.name)}</h1><span class="pill">${esc(design)}</span><span class="pill grey">side ${esc(s.side)}</span>
      <span class="pill grey">reference ${esc(s.ref_version)}</span></div>
    <p class="muted small">${esc(s.file)} · measured ${esc((s.date || "").replace("T", " "))}</p>
    ${s.ref_version !== d.current_ref_version ? `<div class="banner info">Measured with reference ${esc(s.ref_version)}; ${esc(d.current_ref_version)} is now in use.
      ${d.has_scan ? '<button id="remeasure" style="margin-left:8px">Measure again with ' + esc(d.current_ref_version) + "</button>" : ""}</div>` : ""}
    ${flags.length ? `<div class="banner warn"><b>Check before using these numbers:</b><ul style="margin:6px 0 0">${flags.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>`
      : `<div class="banner ok">No warnings: the reference fits this liner as well as it fits the cohort.</div>`}
    ${s.auto_add && !s.auto_add.added && !s.in_cohort ? `<div class="banner info small">Not added to the reference automatically: ${esc(s.auto_add.reason)}</div>` : ""}
    <div class="card">
      <div class="metrics">
        <div class="metric"><div class="v">${fmt(s.volume_mm3)} mm³</div><div class="k">volume of material missing (wear + creep)</div></div>
        <div class="metric"><div class="v">${fmt(s.max_depth_um, 0)} µm</div><div class="k">maximum depth</div></div>
        <div class="metric"><div class="v">${fmt(s.worn_area_mm2)} mm²</div><div class="k">area deeper than ${fmt(s.threshold_um, 0)} µm</div></div>
        <div class="metric"><div class="v">${fmt(s.ref_error_um, 0)} µm</div><div class="k">reference error on unworn surface</div></div>
        <div class="metric"><div class="v">${fmt(s.depth_factor, 2)}</div><div class="k">dish depth vs reference</div></div>
        <div class="metric"><div class="v">${fmt(100 * s.unworn_fraction, 0)}%</div><div class="k">surface found unworn</div></div>
        <div class="metric" id="m-pits" style="border-left:4px solid #8a00e6"><div class="v" style="color:#8a00e6">…</div><div class="k">third-body wear (pits)</div></div>
      </div>
      <p class="muted small" style="margin:10px 0 0">
        ${d.outline ? `Over the full ${esc(design)} outline with scan gaps filled (${fmt(d.outline.filled_area_mm2)} mm² interpolated): <b>${fmt(d.outline.volume_mm3)} mm³</b>. The measured value above uses only scanned points.` : ""}
        ${s.n_cuts ? ` · <b>${s.n_cuts} cut region(s)</b> removed from this scan. <a href="#" id="uncut">Remove all cuts</a>` : ""}</p>
      <div class="row" style="margin-top:14px">
        ${s.in_cohort ? '<span class="pill ok">in the reference cohort</span>' : d.name_in_cohort ? '<span class="pill grey">a liner with this name is already in the reference cohort</span>' : '<button class="primary" id="add">Add to reference cohort</button>'}
        <button id="open3d">Open 3D window</button>
        <a href="${base}/file/wear_map.png" target="_blank"><button>Wear map (PNG)</button></a>
        <a href="${base}/file/wear.vtp"><button>3D file (VTP)</button></a>
        <span class="spacer"></span>
        ${s.in_cohort ? "" : '<button class="danger" id="del">Delete</button>'}
      </div>
      <div id="act-status"></div>
    </div>
    <div class="card">
      <div class="toolbar">
        <div class="grp"><span class="muted small">View</span><div class="seg" id="mode">
          <button data-v="side">Side by side</button><button data-v="overlay">Overlay</button><button data-v="contours">Intensity + depth contours</button><button data-v="3d">3D</button></div></div>
        <div class="grp"><span class="muted small">Borders</span><div class="seg" id="clean">
          <button data-v="0">as scanned</button><button data-v="1">fit to ${esc(design)} outline</button></div></div>
        <div class="grp"><span class="muted small">Intensity range</span><div class="seg" id="irange">
          <button data-v="auto">auto 1–99%</button><button data-v="full">min–max (RedLux)</button></div></div>
        <div class="grp"><span class="muted small">Wear scale ±</span><input id="wlim" type="number" step="50" min="50" style="width:80px"> µm</div>
        <div class="grp" id="op-grp"><span class="muted small">Overlay</span><input id="op" type="range" min="0.1" max="1" step="0.05"></div>
        <div class="grp" id="orient-grp"><button id="rot" title="rotate 90°">⟳ 90°</button><button id="fh">⇋ flip</button><button id="fv">⇵ flip</button></div>
        <div class="grp hidden" id="d3-grp"><span class="muted small">Height</span><div class="seg" id="exag">
          <button data-v="1">true scale</button><button data-v="3">×3</button><button data-v="10">×10</button><button data-v="30">×30</button></div>
          <label><input type="checkbox" id="showref"> reference (gold)</label></div>
        <span class="spacer"></span>
        <button id="cutbtn" title="draw around parts to remove, e.g. scanned outside the implant">✂ Cut regions</button>
        <button id="savepng">Save image (PNG)</button>
      </div>
      <div id="cutbar" class="banner info hidden">
        <div class="row" style="margin-bottom:6px"><b>Cut mode:</b> remove <div class="seg" id="cutside">
          <button data-v="inside" class="on">inside the shapes</button><button data-v="outside">outside the shapes (keep only inside)</button></div></div>
        Click point by point around a region; each click adds a corner joined to the previous one.
        Click the first point again (or press Enter / "Close shape") to close it. Backspace removes the last point. You can draw several shapes; scroll still zooms.
        The liner is then <b>measured again without those points</b>. The full scan is kept, so cuts can be undone ("Remove all cuts").
        <div class="row" style="margin-top:8px"><button class="primary" id="cutapply">Apply cuts and measure again</button>
          <button id="cutclose">Close shape</button><button id="cutundo">Undo point</button>
          <button id="cutclear">Clear all</button><button id="cutcancel">Cancel</button><span id="cutmsg" class="small"></span></div>
      </div>
      <div id="pitbar" class="banner info hidden"></div>
      <div id="pitinfo" class="banner hidden" style="border-left:4px solid #8a00e6;background:#f6efff"></div>
      <div id="plots" class="plots"><div id="p1" class="plot"></div><div id="p2" class="plot"></div></div>
      <p class="muted small" id="plot-help"></p>
    </div>
    <div class="card" id="pitcard"><p class="muted">Looking for third-body pits…</p></div>`;

  const act = (msg, cls = "info") => ($("#act-status").innerHTML = `<div class="banner ${cls}" style="margin-top:10px">${esc(msg)}</div>`);
  $("#open3d").onclick = () => post(`${base}/open3d`).then(() => act("A 3D window is opening on this computer (press t to show the reference).")).catch(err);
  if ($("#add")) $("#add").onclick = async () => {
    if (flags.length && !confirm("This measurement has warnings. Add it to the reference cohort anyway?")) return;
    try { const r = await post(`${base}/add`); act(r.rebuild_job ? "Added. The reference is being rebuilt in the background." : "Added."); setTimeout(() => resultPage(implant, design, rid), 900); } catch (e) { act(e.message, "bad"); }
  };
  if ($("#del")) $("#del").onclick = async () => {
    if (!confirm(`Delete the measurement of ${s.name}?`)) return;
    try { await post(`${base}/delete`); location.hash = `#/i/${enc(implant)}/${enc(design)}`; } catch (e) { act(e.message, "bad"); }
  };
  if ($("#uncut")) $("#uncut").onclick = async (ev) => {
    ev.preventDefault();
    if (!confirm("Measure again without any cut regions?")) return;
    try { const { job } = await post(`${base}/uncut`); act("Measuring again…"); const j = await pollJob(job.id); location.hash = `#/r/${enc(implant)}/${enc(design)}/${enc(j.result.id)}`; } catch (e) { act(e.message, "bad"); }
  };
  if ($("#remeasure")) $("#remeasure").onclick = async () => {
    try { const { job } = await post(`${base}/remeasure`); act("Measuring again…"); const j = await pollJob(job.id); location.hash = `#/r/${enc(implant)}/${enc(design)}/${enc(j.result.id)}`; } catch (e) { act(e.message, "bad"); }
  };

  setupImageControls(base, implant, design);
}

function transform(z, x, y) {
  // z[row][col] with rows = y (long axis), cols = x
  let Z = z, X = x, Y = y;
  for (let k = 0; k < VIEW.rot; k++) { // rotate 90° counter-clockwise
    const R = Z[0].map((_, c) => Z.map((row) => row[c])).reverse();
    Z = R; const nx = Y.slice(), ny = X.slice(); X = nx; Y = ny;
  }
  if (VIEW.fh) Z = Z.map((row) => row.slice().reverse());
  if (VIEW.fv) Z = Z.slice().reverse();
  return { Z, X, Y };
}

async function setupImageControls(base, implant, design) {
  let im = await api(`${base}/images?clean=${VIEW.clean}`).catch(async (e) => { VIEW.clean = "0"; saveView(); return api(`${base}/images`); });
  let W = im.intensity[0].length, H = im.intensity.length;
  let x = Array.from({ length: W }, (_, i) => +(i * im.px).toFixed(3));
  let y = Array.from({ length: H }, (_, i) => +(i * im.px).toFixed(3));
  let cutting = false;
  let cutPolys = [], cutCur = [], cutSide = "inside";
  let pitData = null, pitEdit = null;   // pitEdit: null | "remove" | "add"
  const drawing = () => cutting || !!pitEdit;
  const PURPLE = "#8a00e6";   // in original image coordinates (mm), so rotating/flipping keeps them in place
  const dep = im.depth_um.flat().filter((v) => v !== null).map(Math.abs).sort((a, b) => a - b);
  const autoW = Math.max(200, Math.ceil((dep[Math.floor(dep.length * 0.995)] || 200) / 50) * 50);
  if (!VIEW.wlim) VIEW.wlim = autoW;
  const seg = (id, key) => {
    const el = $(id);
    el.querySelectorAll("button").forEach((b) => {
      b.classList.toggle("on", b.dataset.v === VIEW[key]);
      b.onclick = () => { VIEW[key] = b.dataset.v; saveView(); el.querySelectorAll("button").forEach((o) => o.classList.toggle("on", o === b)); draw(); };
    });
  };
  seg("#mode", "mode"); seg("#irange", "irange"); seg("#exag", "exag");
  $("#clean").querySelectorAll("button").forEach((b) => {
    b.classList.toggle("on", b.dataset.v === VIEW.clean);
    b.onclick = async () => {
      try { im = await api(`${base}/images?clean=${b.dataset.v}`); } catch (e) { err(e); return; }
      VIEW.clean = b.dataset.v; saveView(); im3d = null;
      $("#clean").querySelectorAll("button").forEach((o) => o.classList.toggle("on", o === b));
      draw();
    };
  });
  const setCut = (on) => {
    cutting = on;
    if (on && pitEdit) setPitEdit(null, false);
    if (on && VIEW.mode === "3d") { VIEW.mode = "side"; saveView(); $("#mode").querySelectorAll("button").forEach((o) => o.classList.toggle("on", o.dataset.v === "side")); }
    $("#cutbar").classList.toggle("hidden", !on);
    $("#cutbtn").classList.toggle("primary", on);
    draw();
  };
  const cutMsg = () => ($("#cutmsg").textContent = (cutPolys.length ? `${cutPolys.length} shape(s) ready. ` : "") +
    (cutCur.length ? `Current shape: ${cutCur.length} point(s)` + (cutCur.length >= 3 ? " (click the first point or Enter to close)" : "") : ""));
  const renderCut = () => {
    const disp = (P) => P.map(([a, b]) => transformPoint(a, b, W, H, im.px));
    const col = pitEdit === "add" ? PURPLE : "#e600e6";
    const path = (P, close) => "M" + disp(P).map(([a, b]) => `${a},${b}`).join("L") + (close ? "Z" : "");
    let shapes;
    if (cutSide === "outside" && cutPolys.length) {
      // shade what will be removed: everything outside the shapes (frame + holes, even-odd fill)
      const cs = [[0, 0], [(W - 1) * im.px, 0], [(W - 1) * im.px, (H - 1) * im.px], [0, (H - 1) * im.px]];
      const frame = path(cs.map(([a, b]) => [a, b]), true);
      shapes = [{ type: "path", path: frame + cutPolys.map((P) => path(P, true)).join(""), fillrule: "evenodd",
        line: { width: 0 }, fillcolor: "rgba(230,0,230,0.3)" }]
        .concat(cutPolys.map((P) => ({ type: "path", path: path(P, true), line: { color: "#e600e6", width: 2 } })));
    } else {
      shapes = cutPolys.map((P) => ({ type: "path", path: path(P, true), line: { color: "#e600e6", width: 2 }, fillcolor: "rgba(230,0,230,0.2)" }));
    }
    if (cutCur.length) {
      if (cutCur.length > 1) shapes.push({ type: "path", path: path(cutCur, false), line: { color: col, width: 2 } });
      disp(cutCur).forEach(([a, b], i) => {
        const r = (i === 0 ? 0.25 : 0.12);
        shapes.push({ type: "circle", x0: a - r, x1: a + r, y0: b - r, y1: b + r, line: { color: col, width: 1.5 },
          fillcolor: i === 0 ? "#ffffff" : col });
      });
    }
    ["p1", "p2"].forEach((p) => { if ($("#" + p).layout && !$("#" + p).classList.contains("hidden")) Plotly.relayout(p, { shapes }); });
    if (cutting) cutMsg();
  };
  const closeShape = () => {
    if (cutCur.length < 3) { (pitEdit ? pitMsg : (t) => ($("#cutmsg").textContent = t))("A shape needs at least 3 points."); return; }
    if (pitEdit === "add") { const poly = cutCur; cutCur = []; renderCut(); pitPost({ add: poly }, "Pit added."); return; }
    cutPolys.push(cutCur); cutCur = []; renderCut();
  };
  const onPlotClick = (gd, ev) => {
    const fl = gd._fullLayout, xa = fl.xaxis, ya = fl.yaxis, r = gd.getBoundingClientRect();
    const px = ev.clientX - r.left - xa._offset, py = ev.clientY - r.top - ya._offset;
    if (px < 0 || py < 0 || px > xa._length || py > ya._length) return;
    if (pitEdit === "remove") { pitPost({ remove: untransformPoint(xa.p2d(px), ya.p2d(py), W, H, im.px) }, "Pit removed."); return; }
    if (cutCur.length >= 3) {   // click near the first point closes the shape
      const [fx, fy] = transformPoint(cutCur[0][0], cutCur[0][1], W, H, im.px);
      if (Math.hypot(xa.d2p(fx) - px, ya.d2p(fy) - py) < 12) { closeShape(); return; }
    }
    cutCur.push(untransformPoint(xa.p2d(px), ya.p2d(py), W, H, im.px));
    renderCut();
  };
  const attachCut = (id) => {
    const gd = $("#" + id);
    let down = null;
    gd.addEventListener("pointerdown", (ev) => { if (drawing()) down = [ev.clientX, ev.clientY]; }, true);
    // plotly covers the page while the button is down, so the release (pointerup) never reaches the plot;
    // the click event does, on the plot's drag layer
    gd.addEventListener("click", (ev) => {
      if (!drawing() || !down || ev.button !== 0) return;
      const moved = Math.hypot(ev.clientX - down[0], ev.clientY - down[1]); down = null;
      if (moved < 5) onPlotClick(gd, ev);
    }, true);
  };
  attachCut("p1"); attachCut("p2");
  document.addEventListener("keydown", (ev) => {
    if (!(cutting || pitEdit === "add") || ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
    if (ev.key === "Enter") { ev.preventDefault(); closeShape(); }
    else if (ev.key === "Backspace") { ev.preventDefault(); cutCur.pop(); renderCut(); }
    else if (ev.key === "Escape") { cutCur = []; renderCut(); }
  });
  $("#cutside").querySelectorAll("button").forEach((b) => (b.onclick = () => {
    cutSide = b.dataset.v;
    $("#cutside").querySelectorAll("button").forEach((o) => o.classList.toggle("on", o === b));
    renderCut();
  }));
  $("#cutbtn").onclick = () => setCut(!cutting);
  $("#cutcancel").onclick = () => { cutPolys = []; cutCur = []; setCut(false); };
  $("#cutclose").onclick = closeShape;
  $("#cutundo").onclick = () => { if (cutCur.length) cutCur.pop(); else if (cutPolys.length) cutCur = cutPolys.pop(); renderCut(); };
  $("#cutclear").onclick = () => { cutPolys = []; cutCur = []; renderCut(); };
  $("#cutapply").onclick = async () => {
    if (cutCur.length >= 3) closeShape();
    const polys = cutPolys;
    if (!polys.length) { $("#cutmsg").textContent = "Draw at least one closed shape first."; return; }
    $("#cutapply").disabled = true; $("#cutmsg").textContent = "Measuring again without the cut regions…";
    try {
      const { job } = await post(`${base}/cut`, { polygons: polys, mode: cutSide });
      const j = await pollJob(job.id, (jj) => ($("#cutmsg").textContent = jj.log[jj.log.length - 1] || ""));
      location.hash = `#/r/${enc(implant)}/${enc(design)}/${enc(j.result.id)}`;
    } catch (e) { $("#cutmsg").textContent = e.message; $("#cutapply").disabled = false; }
  };
  // ---------- third-body pits ----------
  const pitMsg = (t, cls = "") => { const el = $("#pit-msg"); if (el) { el.textContent = t; el.className = "small " + cls; } };
  async function loadPits() {
    try { pitData = await api(`${base}/pits`); } catch (e) { $("#pitcard").innerHTML = `<div class="banner info">${esc(e.message)}</div>`; return; }
    renderPitPanel();
  }
  async function pitPost(body, done) {
    pitMsg("Updating…");
    try { pitData = await post(`${base}/pits`, body); renderPitPanel(); pitMsg(done || "Updated.", "ok-text"); draw(); }
    catch (e) { pitMsg(e.message, "bad-text"); }
  }
  function setPitEdit(mode, redraw = true) {
    pitEdit = mode; cutCur = [];
    if (mode && cutting) { cutting = false; $("#cutbar").classList.add("hidden"); $("#cutbtn").classList.remove("primary"); }
    if (mode && VIEW.mode === "3d") { VIEW.mode = "side"; saveView(); $("#mode").querySelectorAll("button").forEach((o) => o.classList.toggle("on", o.dataset.v === "side")); }
    if (mode && !VIEW.pits) { VIEW.pits = true; saveView(); }
    document.querySelectorAll("#pit-edit button").forEach((b) => b.classList.toggle("on", b.dataset.v === mode));
    const bar = $("#pitbar");
    bar.classList.toggle("hidden", !mode);
    bar.innerHTML = mode === "remove"
      ? '<b>Remove pits:</b> click on a purple pit (on either image) to remove it. <button id="pit-done" style="margin-left:8px">Done</button>'
      : mode === "add" ? '<b>Add a pit:</b> click point by point around it; click the first point again or press Enter to close. It is added straight away. Backspace removes the last point. <button id="pit-done" style="margin-left:8px">Done</button>' : "";
    if ($("#pit-done")) $("#pit-done").onclick = () => setPitEdit(null);
    if (redraw) draw();
  }
  function renderPitPanel() {
    const d = pitData, sm = d.summary, st = sm.settings, P = d.pits;
    const pct = (v) => (sm.total_mm3 ? fmt((100 * v) / sm.total_mm3, 1) + "%" : "–");
    $("#pitcard").innerHTML = `
      <h2 style="margin-top:0">Two-body vs third-body wear</h2>
      <div class="metrics">
        <div class="metric"><div class="v">${fmt(sm.total_mm3)} mm³</div><div class="k">total volume missing</div></div>
        <div class="metric"><div class="v">${fmt(sm.two_body_mm3)} mm³</div><div class="k">two-body (broad scar) · ${pct(sm.two_body_mm3)}</div></div>
        <div class="metric" style="border-left:4px solid ${PURPLE}"><div class="v" style="color:${PURPLE}">${fmt(sm.third_body_mm3, 2)} mm³</div><div class="k">third-body pits · ${pct(sm.third_body_mm3)}</div></div>
        <div class="metric" style="border-left:4px solid ${PURPLE}"><div class="v" style="color:${PURPLE}">${sm.n_pits}</div><div class="k">pits${P.filter((p) => p.source === "manual").length ? ` (${P.filter((p) => p.source === "manual").length} drawn by hand)` : ""}</div></div>
        ${sm.n_in_scar != null ? `
        <div class="metric" style="border-left:4px solid ${PURPLE}"><div class="v" style="color:${PURPLE}">${sm.n_in_scar} <span style="font-size:60%">pits</span></div><div class="k">inside the wear scar · ${fmt(sm.in_scar_mm3, 2)} mm³ · ${pct(sm.in_scar_mm3)}</div></div>
        <div class="metric" style="border-left:4px solid ${PURPLE}"><div class="v" style="color:${PURPLE}">${sm.n_out_scar} <span style="font-size:60%">pits</span></div><div class="k">outside the wear scar · ${fmt(sm.out_scar_mm3, 2)} mm³ · ${pct(sm.out_scar_mm3)}</div></div>` : ""}
      </div>
      <p class="muted small">A pit is a small, round spot that drops more than <b>${fmt(sm.threshold_um, 0)} µm</b> below the broad wear surface around it
        (traced by a ${fmt(st.ball_radius_mm, 1)} mm rolling ball). Its volume is only what lies below that surrounding surface, so two-body + third-body = total.
        Long scratches and the scan edge are ignored.
        ${sm.n_in_scar != null ? `A pit is <b>inside the wear scar</b> when at least half of it lies in the main scar: the largest connected area deeper than this liner's wear threshold (${fmt(sm.scar_threshold_um, 0)} µm), small gaps closed and holes filled (${fmt(sm.scar_area_mm2, 0)} mm²).` : ""}
        Treat this as an estimate and check the purple regions against the intensity image.</p>
      <div class="toolbar">
        <div class="grp"><span class="muted small">Min pit depth</span><input id="pit-depth" type="number" step="5" min="5" style="width:70px" value="${st.min_depth_um}"> µm</div>
        <div class="grp"><span class="muted small">Max diameter</span><input id="pit-diam" type="number" step="0.5" min="0.5" style="width:70px" value="${st.max_diam_mm}"> mm</div>
        <div class="grp"><span class="muted small">Min area</span><input id="pit-area" type="number" step="0.01" min="0.01" style="width:70px" value="${st.min_area_mm2}"> mm²</div>
        <div class="grp"><label><input type="checkbox" id="pit-show" ${VIEW.pits ? "checked" : ""}> show pits in purple</label></div>
        <span class="spacer"></span>
        <div class="seg" id="pit-edit"><button data-v="remove">✕ Click to remove</button><button data-v="add">✎ Draw to add</button></div>
        ${d.removed.length ? `<button id="pit-restore">Restore ${d.removed.length} removed</button>` : ""}
        <button id="pit-reset" title="forget all manual changes and settings">Reset</button>
      </div>
      <div id="pit-msg" class="small"></div>
      ${P.length ? `<div style="max-height:320px;overflow:auto;margin-top:8px"><table class="tbl"><thead><tr>
        <th>#</th><th>found</th><th>diameter mm</th><th>depth below scar µm</th><th>volume mm³</th><th>% of total</th><th>wear scar</th><th></th></tr></thead><tbody>
        ${P.map((p) => `<tr data-id="${p.id}" style="cursor:pointer"><td><b style="color:${PURPLE}">${p.id}</b></td><td>${p.source === "manual" ? "by hand" : "auto"}</td><td>${fmt(p.diam_mm, 2)}</td>
          <td>${fmt(p.depth_um, 0)}</td><td>${fmt(p.volume_mm3, 3)}</td><td>${pct(p.volume_mm3)}</td>
          <td>${p.in_scar == null ? "–" : p.in_scar ? "inside" : "outside"}</td>
          <td><button class="small" data-rm="${p.id}">remove</button></td></tr>`).join("")}</tbody></table></div>`
        : '<p class="muted">No pits found with these settings.</p>'}`;
    const setting = (id, key) => ($(id).onchange = (e) => pitPost({ settings: { [key]: +e.target.value } }, "Settings applied."));
    setting("#pit-depth", "min_depth_um"); setting("#pit-diam", "max_diam_mm"); setting("#pit-area", "min_area_mm2");
    $("#pit-show").onchange = (e) => { VIEW.pits = e.target.checked; saveView(); draw(); };
    document.querySelectorAll("#pit-edit button").forEach((b) => {
      b.classList.toggle("on", b.dataset.v === pitEdit);
      b.onclick = () => setPitEdit(pitEdit === b.dataset.v ? null : b.dataset.v);
    });
    if ($("#pit-restore")) $("#pit-restore").onclick = () => pitPost({ restore_all: true }, "Removed pits restored.");
    $("#pit-reset").onclick = () => { if (confirm("Forget all manual pit changes and settings for this liner?")) pitPost({ reset: true }, "Back to automatic detection."); };
    document.querySelectorAll("[data-rm]").forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); pitPost({ remove_id: +b.dataset.rm }, `Pit ${b.dataset.rm} removed.`); }));
    document.querySelectorAll("#pitcard tbody tr").forEach((r) => (r.onclick = () => showPitInfo(+r.dataset.id)));
    const m = $("#m-pits");
    if (m) m.innerHTML = `<div class="v" style="color:${PURPLE}">${fmt(sm.third_body_mm3, 2)} mm³</div>
      <div class="k">third-body wear (${sm.n_pits} pits) · ${sm.total_mm3 ? fmt((100 * sm.third_body_mm3) / sm.total_mm3, 1) : "–"}% of total · <a href="#pitcard" onclick="document.getElementById('pitcard').scrollIntoView({behavior:'smooth'});return false">details</a></div>`;
  }
  const pitMask = () => (VIEW.pits && pitData && pitData.pits.length ? pitData.labels : null);
  const pitById = (id) => pitData && pitData.pits.find((p) => p.id === id);
  const pitPct = (v) => (pitData && pitData.summary.total_mm3 ? ((100 * v) / pitData.summary.total_mm3).toFixed(2) + "% of total" : "");
  const pitText = (id) => { const p = pitById(id); return p ? `pit ${id}: ${p.volume_mm3.toFixed(3)} mm³ (${pitPct(p.volume_mm3)})` : `pit ${id}`; };
  function showPitInfo(id) {
    const p = pitById(id), box = $("#pitinfo");
    document.querySelectorAll("#pitcard tbody tr").forEach((r) => r.classList.toggle("sel", r.dataset.id === String(id)));
    if (!p) { box.classList.add("hidden"); return; }
    box.innerHTML = `<b style="color:${PURPLE}">Pit ${p.id}</b> (${p.source === "manual" ? "drawn by hand" : "found automatically"}):
      <b>${p.volume_mm3.toFixed(3)} mm³</b> of wear · ${pitPct(p.volume_mm3)} · ${((100 * p.volume_mm3) / (pitData.summary.third_body_mm3 || 1)).toFixed(1)}% of all pits ·
      ${p.depth_um.toFixed(0)} µm deep · ${p.diam_mm.toFixed(2)} mm across · ${p.area_mm2.toFixed(2)} mm²
      <button class="small" id="pitinfo-rm" style="margin-left:10px">remove this pit</button> <button class="small" id="pitinfo-x">close</button>`;
    box.classList.remove("hidden");
    $("#pitinfo-x").onclick = () => { box.classList.add("hidden"); showPitInfo(0); };
    $("#pitinfo-rm").onclick = () => { box.classList.add("hidden"); pitPost({ remove_id: p.id }, `Pit ${p.id} removed.`); };
    const row = document.querySelector(`#pitcard tbody tr[data-id="${id}"]`);
    if (row) row.scrollIntoView({ block: "nearest" });
  }
  const pitAt = (xo, yo) => {   // original image coords (mm) -> pit id or 0
    if (!pitData) return 0;
    const px = pitData.summary.px, L = pitData.labels;
    const r = Math.round(yo / px - 0.5), c = Math.round(xo / px - 0.5);
    return (L[r] || [])[c] || 0;
  };
  const onPitClick = (gd, ev) => {   // a normal click (not editing) on a pit shows its numbers
    if (drawing() || !ev.points || !ev.points.length) return;
    const pt = ev.points[0];
    let id = 0;
    if (VIEW.mode === "3d") id = pitAt(pt.x, pt.y);
    else { const [xo, yo] = untransformPoint(pt.x, pt.y, W, H, im.px); id = pitAt(xo, yo); }
    if (id) showPitInfo(id);
  };

  $("#showref").checked = VIEW.showref; $("#showref").onchange = (e) => { VIEW.showref = e.target.checked; saveView(); draw(); };
  $("#savepng").onclick = () => {
    if (VIEW.mode === "3d") { ["p1", "p2"].forEach((p, i) => Plotly.downloadImage(p, { format: "png", scale: 2, filename: `${i ? "wear" : "intensity"}_3d` })); return; }
    const q = new URLSearchParams({ mode: VIEW.mode, rot: VIEW.rot, fh: VIEW.fh ? 1 : 0, fv: VIEW.fv ? 1 : 0, irange: VIEW.irange, wlim: VIEW.wlim, op: VIEW.op, clean: VIEW.clean, pits: pitMask() ? 1 : 0 });
    location.href = `${base}/images.png?${q}`;
  };
  let im3d = null;
  $("#wlim").value = VIEW.wlim; $("#wlim").onchange = (e) => { VIEW.wlim = Math.max(50, +e.target.value || autoW); saveView(); draw(); };
  $("#op").value = VIEW.op; $("#op").oninput = (e) => { VIEW.op = +e.target.value; saveView(); draw(); };
  $("#rot").onclick = () => { VIEW.rot = (VIEW.rot + 1) % 4; saveView(); draw(); };
  $("#fh").onclick = () => { VIEW.fh = !VIEW.fh; saveView(); draw(); };
  $("#fv").onclick = () => { VIEW.fv = !VIEW.fv; saveView(); draw(); };

  async function draw() {
    const is3d = VIEW.mode === "3d";
    $("#d3-grp").classList.toggle("hidden", !is3d);
    $("#orient-grp").classList.toggle("hidden", is3d);
    $("#plot-help").textContent = is3d
      ? "Drag to rotate (look underneath too), scroll to zoom, right-drag to pan; both views turn together. Height is exaggerated as chosen above."
      : drawing() ? "Editing: click on the image; scroll to zoom (panning is off until you press Done / leave cut mode)."
      : "Scroll to zoom, drag to pan, double-click to reset; both images zoom together. Depth = reference − scan: red = material missing, blue = above the reference.";
    $("#op-grp").classList.toggle("hidden", VIEW.mode !== "overlay");
    if (is3d) return draw3d();
    const I = transform(im.intensity, x, y), D = transform(im.depth_um, x, y);
    const [imin, imax] = VIEW.irange === "auto" ? im.intensity_auto : im.intensity_range;
    const gray = [[0, "black"], [1, "white"]];
    const inten = (extra = {}) => ({ type: "heatmap", x: I.X, y: I.Y, z: I.Z, colorscale: gray, zmin: imin, zmax: imax,
      colorbar: { title: { text: "Sensor intensity", side: "right" }, x: -0.02, xanchor: "right", len: 0.85 },
      hovertemplate: "%{x:.2f}, %{y:.2f} mm<br>intensity %{z:.0f}<extra></extra>", ...extra });
    const wear = (extra = {}) => ({ type: "heatmap", x: D.X, y: D.Y, z: D.Z, colorscale: "RdBu",
      zmin: -VIEW.wlim, zmax: VIEW.wlim, zmid: 0, colorbar: { title: { text: "depth µm", side: "right" }, len: 0.85 },
      hovertemplate: "%{x:.2f}, %{y:.2f} mm<br>depth %{z:.0f} µm<extra></extra>", ...extra });
    const lay = (title) => ({ title: { text: title, font: { size: 14 } }, margin: { l: 70, r: 20, t: 40, b: 40 },
      xaxis: { visible: false, constrain: "domain" }, yaxis: { visible: false, scaleanchor: "x", constrain: "domain" },
      plot_bgcolor: "#ffffff", dragmode: drawing() ? false : "pan", showlegend: false });
    const M = VIEW.clean === "1" && im.mask ? transform(im.mask, x, y) : null;
    const outlineTrace = () => ({ type: "contour", x: M.X, y: M.Y, z: M.Z, showscale: false, hoverinfo: "skip",
      contours: { start: 0.5, end: 0.5, size: 1, coloring: "none" }, line: { color: "black", width: 1.2 } });
    const L = pitMask();
    const PL = L ? transform(L.map((row) => row.map((v) => (v > 0 ? v : null))), x, y) : null;
    const PB = L ? transform(L.map((row) => row.map((v) => (v > 0 ? 1 : 0))), x, y) : null;
    const pitFill = () => ({ type: "heatmap", x: PL.X, y: PL.Y, z: PL.Z, colorscale: [[0, PURPLE], [1, PURPLE]], zmin: 0, zmax: 1,
      showscale: false, opacity: 0.9, text: PL.Z.map((row) => row.map((v) => (v ? pitText(v) : ""))),
      hovertemplate: "%{text}<br><i>click for details</i><extra></extra>" });
    const pitLine = () => ({ type: "contour", x: PB.X, y: PB.Y, z: PB.Z, showscale: false, hoverinfo: "skip",
      contours: { start: 0.5, end: 0.5, size: 1, coloring: "none" }, line: { color: PURPLE, width: 1.6 } });
    const pitLabels = () => {
      const pts = pitData.pits.map((p) => transformPoint(p.x_mm, p.y_mm, W, H, im.px));
      return { type: "scatter", mode: "text", x: pts.map((q) => q[0]), y: pts.map((q) => q[1]), text: pitData.pits.map((p) => String(p.id)),
        textfont: { size: 10, color: "#2b0047" }, hoverinfo: "skip", textposition: "top right" };
    };
    const withOutline = (traces, fill) => {
      let t = M ? traces.concat([outlineTrace()]) : traces;
      if (L) t = t.concat(fill ? [pitFill(), pitLabels()] : [pitLine()]);
      return t;
    };
    const cfg = { displaylogo: false, responsive: true, scrollZoom: true, doubleClick: drawing() ? false : "reset+autosize",
      modeBarButtonsToRemove: ["toImage"] };
    const plots = $("#plots");
    $("#op-grp").classList.toggle("hidden", VIEW.mode !== "overlay");
    [ "p1", "p2" ].forEach((p) => Plotly.purge(p));
    if (VIEW.mode === "side") {
      plots.classList.remove("one"); $("#p2").classList.remove("hidden");
      Plotly.newPlot("p1", withOutline([inten()], false), lay("Sensor intensity"), cfg);
      Plotly.newPlot("p2", withOutline([wear()], true), lay(L ? `Wear: depth below reference · pits (purple): ${pitData.summary.third_body_mm3.toFixed(2)} mm³ third-body` : "Wear: depth below reference"), cfg);
      linkZoom("p1", "p2");
    } else {
      plots.classList.add("one"); $("#p2").classList.add("hidden");
      const second = VIEW.mode === "overlay"
        ? wear({ opacity: VIEW.op })
        : { type: "contour", x: D.X, y: D.Y, z: D.Z, showscale: true, zmin: -VIEW.wlim, zmax: VIEW.wlim,
            contours: { coloring: "lines", start: 100, end: 5000, size: 100, showlabels: true, labelfont: { size: 10, color: "#d62728" } },
            colorscale: [[0, "#d62728"], [1, "#d62728"]], line: { width: 1.4 }, showlegend: false,
            colorbar: { title: { text: "depth µm (every 100)", side: "right" } },
            hovertemplate: "depth %{z:.0f} µm<extra></extra>" };
      Plotly.newPlot("p1", withOutline([inten(), second], VIEW.mode === "overlay"), lay(VIEW.mode === "overlay" ? "Sensor intensity with wear overlay" : "Sensor intensity with depth contours (100 µm steps)"), cfg);
    }
    ["p1", "p2"].forEach((p) => { const gd = $("#" + p); if (gd.on && gd.layout) gd.on("plotly_click", (ev) => onPitClick(gd, ev)); });
    if (cutting || pitEdit === "add") renderCut();
  }

  async function draw3d() {
    const plots = $("#plots");
    plots.classList.remove("one"); $("#p2").classList.remove("hidden");
    ["p1", "p2"].forEach((p) => Plotly.purge(p));
    if (!im3d) {
      $("#p1").innerHTML = '<p class="muted">Loading 3D…</p>';
      try { im3d = await api(`${base}/images3d?clean=${VIEW.clean}`); } catch (e) { $("#p1").innerHTML = `<div class="banner info">${esc(e.message)}</div>`; $("#p2").innerHTML = ""; return; }
      $("#p1").innerHTML = "";
    }
    const h = im3d.height, W = h[0].length, H = h.length;
    const xs = Array.from({ length: W }, (_, i) => +(i * im3d.px).toFixed(3));
    const ys = Array.from({ length: H }, (_, i) => +(i * im3d.px).toFixed(3));
    let zmin = Infinity, zmax = -Infinity;
    h.forEach((row) => row.forEach((v) => { if (v !== null) { zmin = Math.min(zmin, v); zmax = Math.max(zmax, v); } }));
    const span = Math.max(W, H) * im3d.px;
    const aspect = { x: (W * im3d.px) / span, y: (H * im3d.px) / span, z: Math.max(0.01, ((zmax - zmin) / span) * +VIEW.exag) };
    const [imin, imax] = VIEW.irange === "auto" ? im.intensity_auto : im.intensity_range;
    const light = { ambient: 0.75, diffuse: 0.45, specular: 0.05, roughness: 0.9 };
    const surf = (color, extra) => ({ type: "surface", x: xs, y: ys, z: h, surfacecolor: color, lighting: light, ...extra });
    const refTrace = () => ({ type: "surface", x: xs, y: ys, z: im3d.ref, opacity: 0.35, showscale: false, colorscale: [[0, "#e0b000"], [1, "#e0b000"]], hoverinfo: "skip" });
    const scene = { aspectmode: "manual", aspectratio: aspect, xaxis: { visible: false }, yaxis: { visible: false }, zaxis: { visible: false },
      camera: { eye: { x: 0.0, y: -1.6, z: 1.1 }, up: { x: 0, y: 0, z: 1 } } };
    const lay = (t) => ({ title: { text: t, font: { size: 14 } }, margin: { l: 0, r: 0, t: 40, b: 0 }, scene });
    const cfg = { displaylogo: false, responsive: true };
    const t1 = [surf(im3d.intensity, { colorscale: [[0, "black"], [1, "white"]], cmin: imin, cmax: imax,
      colorbar: { title: { text: "Sensor intensity", side: "right" }, len: 0.7 }, hovertemplate: "intensity %{surfacecolor:.0f}<extra></extra>" })];
    const L3 = pitMask();
    let t2;
    if (L3) {
      // pits get a value above the wear range, drawn in purple by an extended colour scale
      // wear values (clipped to ±w) use the lower part of the scale, pits sit at the very top; a clear gap between
      // the two keeps Plotly's coarse colour sampling from painting clipped (deep) wear purple
      const w = VIEW.wlim, st = im3d.stride || 2, top = 1.4 * w, f = 2 * w / (top + w);
      const rd = [[0, "rgb(5,10,172)"], [0.35, "rgb(106,137,247)"], [0.5, "rgb(190,190,190)"], [0.6, "rgb(220,170,132)"], [0.7, "rgb(230,145,90)"], [1, "rgb(178,10,28)"]];
      const cs = rd.map(([v, c]) => [v * f, c]).concat([[f + 0.6 * (1 - f), "rgb(178,10,28)"], [f + 0.65 * (1 - f), PURPLE], [1, PURPLE]]);
      const col = im3d.depth_um.map((row, i) => row.map((v, j) => { const l = (L3[i * st] || [])[j * st]; return v === null ? null : l > 0 ? top : Math.max(-w, Math.min(w, v)); }));
      const txt = im3d.depth_um.map((row, i) => row.map((v, j) => { const l = (L3[i * st] || [])[j * st]; return v === null ? "" : `depth ${v.toFixed(0)} µm` + (l > 0 ? `<br>${pitText(l)}` : ""); }));
      t2 = [surf(col, { colorscale: cs, cmin: -w, cmax: top, text: txt, hovertemplate: "%{text}<extra></extra>",
        colorbar: { title: { text: "depth µm", side: "right" }, len: 0.7, tickvals: [-w, -w / 2, 0, w / 2, w, top],
          ticktext: [-w, -w / 2, 0, w / 2, `≥ ${w}`, "pits"].map(String) } })];
    } else {
      t2 = [surf(im3d.depth_um, { colorscale: "RdBu", cmin: -VIEW.wlim, cmax: VIEW.wlim, cmid: 0,
        colorbar: { title: { text: "depth µm", side: "right" }, len: 0.7 }, hovertemplate: "depth %{surfacecolor:.0f} µm<extra></extra>" })];
    }
    if (VIEW.showref) { t1.push(refTrace()); t2.push(refTrace()); }
    await Plotly.newPlot("p1", t1, lay("Sensor intensity (3D)"), cfg);
    await Plotly.newPlot("p2", t2, lay(L3 ? `Wear (3D) · pits: ${pitData.summary.third_body_mm3.toFixed(2)} mm³` : "Wear (3D)"), cfg);
    ["p1", "p2"].forEach((p) => $("#" + p).on("plotly_click", (ev) => onPitClick($("#" + p), ev)));
    let busy = false;
    const link = (a, b) => $("#" + a).on("plotly_relayout", (ev) => {
      if (busy || !ev["scene.camera"]) return;
      busy = true; Plotly.relayout(b, { "scene.camera": ev["scene.camera"] }).then(() => (busy = false));
    });
    link("p1", "p2"); link("p2", "p1");
  }
  draw();
  loadPits().then(() => { if (pitMask()) draw(); });
}

function transformPoint(xo, yo, W0, H0, px) {
  // original image coordinates (mm) -> displayed (rotated / flipped) coordinates; inverse of untransformPoint
  const rot = VIEW.rot % 4;
  let xx = xo, yy = yo;
  for (let m = 1; m <= rot; m++) {
    const Wold = (m - 1) % 2 === 0 ? W0 : H0;
    [xx, yy] = [yy, (Wold - 1) * px - xx];
  }
  const odd = rot % 2 === 1;
  const Wf = odd ? H0 : W0, Hf = odd ? W0 : H0;
  if (VIEW.fh) xx = (Wf - 1) * px - xx;
  if (VIEW.fv) yy = (Hf - 1) * px - yy;
  return [xx, yy];
}

function untransformPoint(xd, yd, W0, H0, px) {
  // displayed (rotated / flipped) coordinates -> original image coordinates (mm from the image origin)
  const rot = VIEW.rot % 4;
  const odd = rot % 2 === 1;
  const Wf = odd ? H0 : W0, Hf = odd ? W0 : H0;
  let xx = xd, yy = yd;
  if (VIEW.fv) yy = (Hf - 1) * px - yy;
  if (VIEW.fh) xx = (Wf - 1) * px - xx;
  for (let m = rot; m >= 1; m--) {
    const Wold = (m - 1) % 2 === 0 ? W0 : H0;
    [xx, yy] = [(Wold - 1) * px - yy, xx];
  }
  return [+xx.toFixed(3), +yy.toFixed(3)];
}

function linkZoom(a, b) {
  let busy = false;
  const sync = (src, dst) => $("#" + src).on("plotly_relayout", (ev) => {
    if (busy) return;
    const upd = {};
    for (const k of ["xaxis.range[0]", "xaxis.range[1]", "yaxis.range[0]", "yaxis.range[1]", "xaxis.autorange", "yaxis.autorange"]) if (k in ev) upd[k] = ev[k];
    if (!Object.keys(upd).length) return;
    busy = true; Plotly.relayout(dst, upd).then(() => (busy = false));
  });
  sync(a, b); sync(b, a);
}

// ------------------------------------------------------------ settings
async function settingsPage() {
  const s = await api("/api/settings");
  view().innerHTML = `
    <h1>Settings</h1><p class="muted">Settings are kept on this computer only (local_config.json, not in git).</p>
    <div class="card">
      <h3>Data folder</h3>
      <p class="muted small">Where measurements, the reference cohorts and reference versions are kept. Put it on a shared lab drive so every computer sees the same database.</p>
      <input id="dd" type="text" style="width:100%" value="${esc(s.data_dir)}">
      <h3 style="margin-top:18px">Learning</h3>
      <label><input type="checkbox" id="aa" ${s.auto_add_clean ? "checked" : ""}> Add liners without warnings to the reference cohort automatically</label><br>
      <label><input type="checkbox" id="ar" ${s.auto_rebuild ? "checked" : ""}> Rebuild the reference after a liner is added</label><br>
      <label>Adopt a rebuilt reference if its leave-one-out error is at most × <input id="tol" type="number" step="0.05" min="1" style="width:70px" value="${s.adopt_tolerance}"> the previous one (+2 µm)</label><br>
      <label><input type="checkbox" id="cs" ${s.copy_scans ? "checked" : ""}> Keep a copy of each uploaded scan in the data folder (needed to re-measure later)</label>
      <div class="row" style="margin-top:16px"><button class="primary" id="save">Save</button><span id="saved" class="muted small"></span></div>
    </div>`;
  $("#save").onclick = async () => {
    try {
      await post("/api/settings", { data_dir: $("#dd").value, auto_add_clean: $("#aa").checked, auto_rebuild: $("#ar").checked,
        adopt_tolerance: +$("#tol").value, copy_scans: $("#cs").checked });
      $("#saved").textContent = "Saved.";
    } catch (e) { err(e); }
  };
}

// ------------------------------------------------------------ group comparison (#/g/<implant>)
const GROUP_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"];   // one fixed colour per design, in design order
function stats(v) {
  v = v.filter((x) => x !== null && x !== undefined && Number.isFinite(+x)).map(Number).sort((a, b) => a - b);
  if (!v.length) return null;
  const m = v.length >> 1;
  return { n: v.length, median: v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2, min: v[0], max: v[v.length - 1], sum: v.reduce((a, b) => a + b, 0) };
}
const ymax = (tr) => Math.max(1e-6, ...tr.flatMap((t) => t.y.map(Number)));
const GROUP_MEASURES = [
  { key: "n_pits", label: "Pits per liner", unit: "", d: 0, chart: true },
  { key: "volume_mm3", label: "Total wear", unit: "mm³", d: 1, chart: true },
  { key: "third_body_mm3", label: "Third-body wear (pits)", unit: "mm³", d: 2, chart: true, purple: true },
  { key: "two_body_mm3", label: "Two-body wear (rest)", unit: "mm³", d: 1 },
  { key: "third_body_pct", label: "Pits share of total wear", unit: "%", d: 1, purple: true },
];

async function groupsPage(implant) {
  view().innerHTML = `<p class="muted">Loading the measured liners and their pits…</p>`;
  let G;
  try { G = await api(`/api/implants/${enc(implant)}/groups`); } catch (e) { view().innerHTML = ""; return err(e); }
  const key = `gx:${implant}`;
  const excluded = new Set(JSON.parse(localStorage.getItem(key) || "[]"));
  let noFlags = localStorage.getItem(`${key}:noflags`) === "1";
  const col = (i) => GROUP_COLORS[i % GROUP_COLORS.length];
  const used = (l) => !excluded.has(l.id) && !(noFlags && l.flags);
  const range = (st, d) => (st ? `${fmt(st.min, d)} – ${fmt(st.max, d)}` : "–");

  view().innerHTML = `
    <div class="muted small"><a href="#/">Implants</a> › <a href="#/i/${enc(implant)}">${esc(G.name)}</a> ›</div>
    <h1>${esc(G.name)}: group comparison</h1>
    <p class="muted">Every measured liner, the newest measurement of each, grouped by design. Pits are the third-body wear found by the pit detector (with any manual edits made on the liner's page). Two-body wear is the total minus the pits.</p>
    <div class="row" style="margin-bottom:12px">
      <label><input type="checkbox" id="g-noflags" ${noFlags ? "checked" : ""}> Leave out liners with warnings</label>
      <span class="muted small">Untick a liner in the tables below to leave it out of the numbers.</span>
      <span class="spacer"></span><button onclick="location.hash='#/v/${enc(implant)}'">All liners: wear maps ›</button><button id="g-csv">Download CSV</button>
    </div>
    <div class="card"><h2 style="margin-top:0">Median (range)</h2><div id="g-summary"></div></div>
    <div class="card"><div class="grid" id="g-charts" style="grid-template-columns:repeat(3,1fr)"></div>
      <p class="muted small">Each dot is one liner; the bar is the group median. Hover a dot for the liner, click it to open the liner.</p></div>
    <div id="g-lists"></div>`;

  function render() {
    const S = G.groups.map((g) => {
      const L = g.liners.filter(used);
      const o = { n: L.length };
      GROUP_MEASURES.forEach((m) => (o[m.key] = stats(L.map((l) => l[m.key]))));
      return o;
    });
    $("#g-summary").innerHTML = `<table><tr><th></th>${G.groups.map((g, i) => `<th><span class="swatch" style="background:${col(i)}"></span>${esc(g.design)}</th>`).join("")}</tr>
      <tr><td>Liners</td>${S.map((s) => `<td><b>${s.n}</b></td>`).join("")}</tr>
      ${GROUP_MEASURES.map((m) => `<tr><td${m.purple ? ` style="color:${"#8a00e6"}"` : ""}>${m.label}${m.unit ? ` (${m.unit})` : ""}</td>
        ${S.map((s) => `<td><b>${s[m.key] ? fmt(s[m.key].median, m.d) : "–"}</b> <span class="muted">(${range(s[m.key], m.d)})</span></td>`).join("")}</tr>`).join("")}
      <tr><td>Pits in the group, all liners</td>${S.map((s) => `<td><b>${s.n_pits ? fmt(s.n_pits.sum, 0) : "–"}</b></td>`).join("")}</tr>
      <tr><td>Liners with at least one pit</td>${G.groups.map((g) => { const L = g.liners.filter(used); return `<td><b>${L.filter((l) => l.n_pits > 0).length}</b> of ${L.length}</td>`; }).join("")}</tr>
    </table>`;

    $("#g-charts").innerHTML = GROUP_MEASURES.filter((m) => m.chart).map((m) => `<div id="gc-${m.key}" style="height:320px"></div>`).join("");
    GROUP_MEASURES.filter((m) => m.chart).forEach((m) => {
      const tr = [];
      G.groups.forEach((g, i) => {
        const L = g.liners.filter(used).filter((l) => l[m.key] !== null && l[m.key] !== undefined);
        tr.push({ type: "scatter", mode: "markers", name: g.design, showlegend: false,
          x: L.map((_, k) => i + ((k * 0.618) % 1 - 0.5) * 0.36), y: L.map((l) => l[m.key]),
          customdata: L.map((l) => [g.design, l.id]), text: L.map((l) => l.name),
          marker: { color: col(i), size: 10, line: { color: "#fff", width: 2 } },
          hovertemplate: `%{text}<br>${m.label}: %{y:.${m.d}f} ${m.unit}<extra>${esc(g.design)}</extra>` });
        const st = stats(L.map((l) => l[m.key]));
        if (st) tr.push({ type: "scatter", mode: "lines", x: [i - 0.3, i + 0.3], y: [st.median, st.median], showlegend: false,
          line: { color: "#1d2330", width: 2 }, hovertemplate: `median ${fmt(st.median, m.d)} ${m.unit}<extra>${esc(g.design)}</extra>` });
      });
      Plotly.newPlot(`gc-${m.key}`, tr, {
        title: { text: `${m.label}${m.unit ? ` (${m.unit})` : ""}`, font: { size: 14 } }, margin: { l: 50, r: 10, t: 40, b: 30 },
        xaxis: { tickvals: G.groups.map((_, i) => i), ticktext: G.groups.map((g) => g.design), range: [-0.6, G.groups.length - 0.4], zeroline: false, fixedrange: true },
        yaxis: { range: [-0.05 * ymax(tr), 1.08 * ymax(tr)], gridcolor: "#eef0f3", zeroline: false, fixedrange: true },
        plot_bgcolor: "#fff", paper_bgcolor: "#fff", hovermode: "closest" }, { displayModeBar: false, responsive: true });
      $(`#gc-${m.key}`).on("plotly_click", (e) => {
        const c = e.points[0].customdata;
        if (c) location.hash = `#/r/${enc(implant)}/${enc(c[0])}/${enc(c[1])}`;
      });
    });

    $("#g-lists").innerHTML = G.groups.map((g, i) => `<div class="card">
      <h2 style="margin-top:0"><span class="swatch" style="background:${col(i)}"></span>${esc(g.design)} liners <span class="pill grey">${g.liners.filter(used).length} of ${g.liners.length} used</span></h2>
      ${g.liners.length ? `<table><tr><th>Use</th><th>Liner</th><th class="num">Total wear mm³</th><th class="num">Pits</th><th class="num">Third-body mm³</th>
        <th class="num">Two-body mm³</th><th class="num">Pits share %</th><th>Check</th></tr>
      ${g.liners.map((l) => `<tr class="${used(l) ? "" : "muted"}">
        <td><input type="checkbox" data-id="${esc(l.id)}" ${excluded.has(l.id) ? "" : "checked"}></td>
        <td><a href="#/r/${enc(implant)}/${enc(g.design)}/${enc(l.id)}"><b>${esc(l.name)}</b></a></td>
        <td class="num">${fmt(l.volume_mm3)}</td><td class="num">${l.n_pits ?? "–"}</td><td class="num">${fmt(l.third_body_mm3, 2)}</td>
        <td class="num">${fmt(l.two_body_mm3)}</td><td class="num">${fmt(l.third_body_pct)}</td>
        <td>${l.flags ? `<span class="pill warn" title="${esc(l.flags)}">check</span>${noFlags ? ' <span class="small muted">left out</span>' : ""}` : '<span class="pill ok">ok</span>'}</td></tr>`).join("")}
      </table>` : `<p class="muted">No ${esc(g.design)} liner measured yet.</p>`}</div>`).join("");
    $("#g-lists").querySelectorAll("input[data-id]").forEach((b) => (b.onchange = () => {
      b.checked ? excluded.delete(b.dataset.id) : excluded.add(b.dataset.id);
      localStorage.setItem(key, JSON.stringify([...excluded]));
      render();
    }));
  }
  $("#g-noflags").onchange = (e) => { noFlags = e.target.checked; localStorage.setItem(`${key}:noflags`, noFlags ? "1" : "0"); render(); };
  $("#g-csv").onclick = () => {
    const q = (v) => (v === null || v === undefined ? "" : `"${String(v).replace(/"/g, '""')}"`);
    const lines = [["group", "measure", "n", "median", "min", "max"].join(",")];
    G.groups.forEach((g) => {
      const L = g.liners.filter(used);
      GROUP_MEASURES.forEach((m) => { const s = stats(L.map((l) => l[m.key])); lines.push([q(g.design), q(`${m.label} ${m.unit}`.trim()), s ? s.n : 0, s?.median ?? "", s?.min ?? "", s?.max ?? ""].join(",")); });
    });
    lines.push("", ["group", "liner", "used", "total_wear_mm3", "n_pits", "third_body_mm3", "two_body_mm3", "pits_share_pct", "flags"].join(","));
    G.groups.forEach((g) => g.liners.forEach((l) => lines.push([q(g.design), q(l.name), used(l) ? "yes" : "no", l.volume_mm3 ?? "", l.n_pits ?? "",
      l.third_body_mm3 ?? "", l.two_body_mm3 ?? "", l.third_body_pct ?? "", q(l.flags)].join(","))));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
    a.download = `${implant}_group_comparison.csv`; a.click();
  };
  render();
}

// ------------------------------------------------------------ gallery (#/v/<implant>): every liner, same frame
const RDBU_CSS = "#053061,#2166ac,#4393c3,#92c5de,#d1e5f0,#f7f7f7,#fddbc7,#f4a582,#d6604d,#b2182b,#67001f";
const shortName = (n) => n.replace(/[-_ ]*(ZUK|Sigma)\b.*$/i, "").replace(/\s+Condyle.*$/i, "");

async function galleryPage(implant) {
  view().innerHTML = `<p class="muted">Loading the measured liners…</p>`;
  let G;
  try { G = await api(`/api/implants/${enc(implant)}/groups`); } catch (e) { view().innerHTML = ""; return err(e); }
  const GV = Object.assign({ wlim: 300, op: 0.55, pits: true, clean: false, size: 230, sort: "name", anat: true },
    JSON.parse(localStorage.getItem("gallery") || "{}"));
  const save = () => localStorage.setItem("gallery", JSON.stringify(GV));
  let stamp = Date.now();
  const seg = (id, opts, cur) => `<div class="seg" id="${id}">${opts.map(([v, t]) => `<button data-v="${v}" class="${String(v) === String(cur) ? "on" : ""}">${t}</button>`).join("")}</div>`;

  view().innerHTML = `
    <div class="muted small"><a href="#/">Implants</a> › <a href="#/i/${enc(implant)}">${esc(G.name)}</a> ›</div>
    <h1>${esc(G.name)}: all liners</h1>
    <p class="muted">Every measured liner (newest measurement of each): sensor intensity with the wear map over it. All liners of a design are drawn in the same frame,
      aligned on the design's outline (black line) and scaled to the design's median size, so they can be compared directly; anterior is up, as in the liner photos.
      Click a liner to open it; ⟲ on a liner turns it 180° if it is upside down compared with its photo.</p>
    <div class="card" style="position:sticky;top:0;z-index:5">
      <div class="row" style="flex-wrap:wrap;gap:14px">
        <span class="muted small">Wear scale</span>${seg("gv-wlim", [[50, "±50"], [100, "±100"], [200, "±200"], [300, "±300"], [500, "±500 µm"]], GV.wlim)}
        <span class="muted small">Overlay</span><input id="gv-op" type="range" min="0" max="1" step="0.05" value="${GV.op}" style="width:110px">
        <label><input type="checkbox" id="gv-pits" ${GV.pits ? "checked" : ""}> Pits</label>
        <label><input type="checkbox" id="gv-clean" ${GV.clean ? "checked" : ""}> Borders: fit to outline</label>
        <label title="Off: left liners are mirrored so every liner looks like a right one"><input type="checkbox" id="gv-anat" ${GV.anat ? "checked" : ""}> Left liners as left</label>
        <span class="muted small">Size</span>${seg("gv-size", [[160, "S"], [230, "M"], [330, "L"]], GV.size)}
        <span class="muted small">Sort by</span><select id="gv-sort">
          <option value="name">liner</option><option value="volume_mm3">total wear</option><option value="third_body_mm3">pit wear</option><option value="n_pits">number of pits</option></select>
      </div>
      <div class="row small" style="margin-top:10px;gap:10px">
        <span id="gv-lo"></span><span style="display:inline-block;width:220px;height:12px;border-radius:3px;background:linear-gradient(to right,${RDBU_CSS})"></span><span id="gv-hi"></span>
        <span class="muted">depth below reference: red = material missing</span>
        <span class="swatch" style="background:#8a00e6;margin-left:12px"></span>third-body pits
        <span class="swatch" style="background:#e1e3e8;margin-left:12px"></span>inside the outline, not scanned
      </div>
    </div>
    <div id="gv-body"></div>`;
  $("#gv-sort").value = GV.sort;

  function render() {
    $("#gv-lo").textContent = `−${GV.wlim}`; $("#gv-hi").textContent = `+${GV.wlim} µm`;
    const q = `wlim=${GV.wlim}&op=${GV.op}&pits=${GV.pits ? 1 : 0}&clean=${GV.clean ? 1 : 0}&anat=${GV.anat ? 1 : 0}&t=${stamp}`;
    $("#gv-body").innerHTML = G.groups.map((g, gi) => {
      const L = [...g.liners].sort((a, b) => GV.sort === "name" ? a.name.localeCompare(b.name) : (b[GV.sort] ?? -1) - (a[GV.sort] ?? -1));
      return `<div class="card"><div class="row"><h2 style="margin:0"><span class="swatch" style="background:${GROUP_COLORS[gi % GROUP_COLORS.length]}"></span>${esc(g.design)}
          <span class="pill grey">${L.length} liners</span></h2><span class="spacer"></span>
          <button class="small" data-design-turn="${esc(g.design)}" title="Turn every ${esc(g.design)} liner 180° (anterior up, as in the photos)">⟲ Turn all ${esc(g.design)} 180°</button></div>
        ${L.length ? `<div class="gallery" style="grid-template-columns:repeat(auto-fill,minmax(${GV.size}px,1fr))">
          ${L.map((l) => `<a class="tile" href="#/r/${enc(implant)}/${enc(g.design)}/${enc(l.id)}" title="${esc(l.name)}${l.flags ? "\n⚠ " + esc(l.flags) : ""}">
            <span class="turn" data-turn="${esc(g.design)}|${esc(l.id)}" title="Turn this liner 180° (if it is upside down compared with its photo)">⟲</span>
            <img loading="lazy" src="/api/results/${enc(implant)}/${enc(g.design)}/${enc(l.id)}/tile.png?${q}" alt="${esc(l.name)}">
            <div class="cap"><b>${esc(shortName(l.name))}</b> ${l.side ? `<span class="muted">${esc(l.side)}</span>` : ""}
              ${l.flags ? '<span class="pill warn">check</span>' : ""}<br>
              <span>${fmt(l.volume_mm3)} mm³</span>
              <span style="color:#8a00e6"> · ${l.n_pits ?? "–"} pit${l.n_pits === 1 ? "" : "s"}${l.n_pits ? `, ${fmt(l.third_body_mm3, 2)} mm³` : ""}</span></div></a>`).join("")}
        </div>` : `<p class="muted">No ${esc(g.design)} liner measured yet.</p>`}</div>`;
    }).join("");
  }
  const segOn = (id, key, num) => $(id).querySelectorAll("button").forEach((b) => (b.onclick = () => {
    GV[key] = num ? +b.dataset.v : b.dataset.v; $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); save(); render();
  }));
  segOn("#gv-wlim", "wlim", true); segOn("#gv-size", "size", true);
  $("#gv-op").onchange = (e) => { GV.op = +e.target.value; save(); render(); };
  $("#gv-pits").onchange = (e) => { GV.pits = e.target.checked; save(); render(); };
  $("#gv-clean").onchange = (e) => { GV.clean = e.target.checked; save(); render(); };
  $("#gv-sort").onchange = (e) => { GV.sort = e.target.value; save(); render(); };
  $("#gv-anat").onchange = (e) => { GV.anat = e.target.checked; save(); render(); };
  $("#gv-body").addEventListener("click", async (e) => {
    const t = e.target.closest("[data-turn]"), dt = e.target.closest("[data-design-turn]");
    if (!t && !dt) return;
    e.preventDefault(); e.stopPropagation();
    try {
      if (t) { const [d, id] = t.dataset.turn.split("|"); await post(`/api/results/${enc(implant)}/${enc(d)}/${enc(id)}/orient`, { turn: "rot180" }); }
      else { if (!confirm(`Turn every ${dt.dataset.designTurn} liner 180°?`)) return; await post(`/api/implants/${enc(implant)}/${enc(dt.dataset.designTurn)}/orient`, { turn: "rot180" }); }
      stamp = Date.now(); render();
    } catch (x) { err(x); }
  });
  render();
}
