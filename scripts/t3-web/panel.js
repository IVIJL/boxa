"use strict";

const $ = id => document.getElementById(id);
const app = "http://127.0.0.1:39731";
const picker = $("picker");
const frame = $("client");
const query = $("query");
const list = $("list");
const sessionKey = "boxa.web.session";
const recentKey = "boxa.web.recent";
const launch = new URLSearchParams(location.hash.slice(1)).get("launch");
if (location.hash) history.replaceState(null, "", "/");
let session = localStorage.getItem(sessionKey);
let recent = {};
try { recent = JSON.parse(localStorage.getItem(recentKey)) || {}; } catch {}
let projects = [];
let filter = "all";
let busy = false;

function el(tag, cls, text) {
  const x = document.createElement(tag);
  if (cls) x.className = cls;
  if (text) x.textContent = text;
  return x;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + name);
  svg.append(use);
  return svg;
}

function notice(message = "") {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}

function lock(message = "") {
  if (picker.open) picker.close();
  if ($("maintenance").open) $("maintenance").close();
  $("updates").disabled = true;
  $("choose").disabled = true;
  $("reason").textContent = message;
  $("locked").hidden = false;
  frame.hidden = true;
}

async function post(path, body = {}) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Boxa": session || ""},
    body: JSON.stringify(body), credentials: "omit", redirect: "error", cache: "no-store"
  });
  const result = await response.json();
  if (response.status === 401) {
    lock("Odkaz už neplatí. Otevři nový ze spouštěče.");
    throw new Error("Přihlášení vypršelo.");
  }
  if (!response.ok) throw new Error(result.error || "Služba Boxy neodpověděla.");
  return result;
}

function render() {
  const term = query.value.toLocaleLowerCase().trim();
  const shown = projects.filter(p =>
    (filter === "all" || (filter === "recent" ? recent[p.id] : p.running))
    && p.path.toLocaleLowerCase().includes(term));
  shown.sort((a, b) => (recent[b.id]?.time || 0) - (recent[a.id]?.time || 0)
                   || Number(b.running) - Number(a.running) || a.name.localeCompare(b.name, "cs"));
  $("count").textContent = shown.length + " / " + projects.length;
  list.replaceChildren();
  if (!shown.length) {
    list.append(el("p", "empty", term ? "Žádná shoda. Zkus jinou část názvu." :
      filter === "all" ? "Žádné projekty v adresáři projektů ani v registru Boxy." :
      "Tady zatím nic není. Zobraz všechny projekty."));
  }
  for (const p of shown) {
    const row = el("div", "row");
    const open = el("button", "open");
    open.title = p.path;
    const names = el("span", "names");
    const name = el("span", "name", p.name);
    if (p.running) {
      const dot = el("i");
      dot.title = "Boxa běží";
      name.append(dot);
    }
    names.append(name, el("span", "path", p.path));
    open.append(icon("folder"), names, el("span", "action", !p.running ? "Spustit" :
      recent[p.id] ? "Otevřít" : "Připojit"));
    open.onclick = () => selectProject(p, false);
    row.append(open);
    if (recent[p.id]) {
      const repair = el("button", "repair");
      repair.title = "Znovu spárovat s T3";
      repair.setAttribute("aria-label", repair.title + " · " + p.name);
      repair.append(icon("link"));
      repair.onclick = () => selectProject(p, true);
      row.append(repair);
    }
    list.append(row);
  }
  list.scrollTop = 0;
}

async function showProjects() {
  if (busy) return;
  if (!picker.open) {
    query.value = "";
    picker.showModal();
    query.focus();
  }
  notice();
  $("reload").disabled = true;
  list.replaceChildren(el("p", "empty", "Načítám projekty…"));
  try {
    const data = await post("/projects");
    projects = data.projects;
    if (!data.docker) notice("Docker neodpovídá. Spusť Docker a obnov seznam.");
    render();
  } catch (e) {
    list.replaceChildren();
    notice(e.message);
  } finally {
    $("reload").disabled = false;
  }
}

function showClient(url) {
  const pairing = url.startsWith(app + "/pair?");
  let first = true;
  frame.onload = () => {
    if (pairing && !first) $("hint").textContent = "Další Boxu připojíš přes Projekty.";
    first = false;
  };
  frame.src = url;
  frame.hidden = false;
  $("locked").hidden = true;
}

async function selectProject(p, repair) {
  if (busy) return;
  busy = true;
  const previous = repair ? null : recent[p.id];
  $("reload").disabled = true;
  $("close").disabled = true;
  list.inert = true;
  notice("Připravuji " + p.name + "… První start může chvíli trvat.");
  try {
    const data = await post("/open", {id:p.id, known:previous?.environment, address:previous?.address});
    if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(data.address)) throw new Error("Neplatná adresa Boxy.");
    if (data.pairing) {
      const url = new URL("/pair", app);
      url.searchParams.set("host", data.address);
      url.searchParams.set("label", data.name);
      url.hash = new URLSearchParams({token:data.pairing}).toString();
      $("hint").textContent = data.name + "  ·  Potvrď Add backend a pak Open app.";
      showClient(url.href);
    } else {
      const url = data.thread
        ? app + "/threads/" + encodeURIComponent(data.environment) + "/" + encodeURIComponent(data.thread)
        : app + "/";
      showClient(url);
      $("hint").textContent = "Projekty přepínej v T3. Pro nové párování klikni na ikonu odkazu.";
    }
    // A convenience hint, never a credential. The link button always requests a fresh pairing.
    recent[p.id] = {environment:data.environment, address:data.address, time:Date.now()};
    localStorage.setItem(recentKey, JSON.stringify(recent));
    picker.close();
  } catch (e) {
    notice(e.message);
  } finally {
    busy = false;
    list.inert = false;
    $("reload").disabled = false;
    $("close").disabled = false;
  }
}

$("choose").onclick = $("reload").onclick = showProjects;
$("close").onclick = () => picker.close();
picker.addEventListener("cancel", e => { if (busy) e.preventDefault(); });
picker.addEventListener("click", e => {
  if (busy || e.target !== picker) return;
  const r = picker.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) picker.close();
});
query.oninput = render;
query.onkeydown = e => {
  if (e.key === "Enter" && !e.isComposing && list.querySelectorAll(".open").length === 1)
    list.querySelector(".open").click();
};
for (const tab of document.querySelectorAll("[data-filter]")) {
  tab.onclick = () => {
    filter = tab.dataset.filter;
    for (const t of document.querySelectorAll("[data-filter]"))
      t.setAttribute("aria-pressed", String(t === tab));
    render();
  };
}

const tools = {codex:"Codex CLI", claude:"Claude Code", t3:"T3 Code"};
let maintaining = false;
let versions;

function feedback(message, error = false) {
  $("progress").textContent = message;
  $("progress").className = error ? "error" : "";
}

function pending(active) {
  maintaining = active;
  $("check").disabled = active;
  $("dismiss").disabled = active;
  $("versions").inert = active;
  $("confirmation").hidden = true;
}

function renderVersions() {
  const rows = $("versions");
  rows.replaceChildren();
  for (const [tool, label] of Object.entries(tools)) {
    const {current, latest, error} = versions[tool];
    const row = el("section", "tool");
    const info = el("div");
    const name = el("h2", "", label);
    if (current) name.append(el("span", "version", current));
    let detail = tool === "codex" ? "Sdílená instalace v Dockeru" :
      tool === "claude" ? "Instalace na hostu · " + $("host").textContent : "Web a servery projektů";
    if (!current) detail = tool === "claude" ? "Nenašel jsem nativní instalaci na hostu." :
      error ? "Ověř Docker a přístup ke Codexu." : "Otevři nejdřív projekt v T3.";
    info.append(name, el("p", "", detail));
    const actions = el("div", "actions");
    if (tool !== "t3" && versions.count) {
      const refresh = el("button", "", "Obnovit modely");
      refresh.setAttribute("aria-label", label + " · Obnovit modely");
      refresh.onclick = () => maintain(tool, "refresh");
      actions.append(refresh);
    }
    if (current && tool !== "claude") {
      const newer = latest && latest.localeCompare(current, "en", {numeric:true}) > 0;
      if (!latest) info.append(el("small", "", "Dostupnou verzi nelze ověřit."));
      else if (!newer) info.append(el("small", "", "Aktuální verze"));
      else if (tool === "t3" && versions.count)
        info.append(el("small", "", "Verze " + latest + " vyžaduje zastavení všech Box s T3."));
      else actions.append(updateButton(tool, "Aktualizovat na " + latest));
    } else if (tool === "claude" && current) {
      actions.append(updateButton(tool, "Zkontrolovat a aktualizovat"));
    }
    row.append(info, actions);
    rows.append(row);
  }
}

function updateButton(tool, text) {
  const button = el("button", "primary", text);
  button.onclick = () => {
    $("results").replaceChildren();
    feedback("");
    $("question").textContent = tool === "claude"
      ? "Spustit claude update na hostu (" + $("host").textContent + ")? Změna se projeví na hostu i ve všech Boxách."
      : tool === "t3"
      ? "Nainstalovat T3 " + versions.t3.latest + " pro web i budoucí spuštění projektů? Před změnou si zálohuj data T3."
      : "Aktualizovat Codex na " + versions.codex.latest + " ve všech Boxách tohoto počítače? Nech nejdřív doběhnout rozpracované úlohy.";
    $("confirmation").hidden = false;
    $("proceed").onclick = () => maintain(tool, "update");
    $("decline").focus();
  };
  return button;
}

async function checkVersions() {
  if (maintaining) return;
  pending(true);
  $("versions").replaceChildren();
  $("results").replaceChildren();
  feedback("Ověřuji verze v Boxě, na hostu a na GitHubu…");
  try {
    versions = await post("/versions");
    renderVersions();
    feedback("");
  } catch (e) { feedback(e.message, true); }
  finally { pending(false); }
}

async function maintain(tool, action) {
  if (maintaining) return;
  pending(true);
  const updating = action === "update";
  $("results").replaceChildren();
  feedback(updating ? "Aktualizuji " + tools[tool] + "… Může to pár minut trvat." :
    "Obnovuji modely v běžících projektech…");
  try {
    const request = {tool, action};
    if (updating && tool !== "claude") request.version = versions[tool].latest;
    const data = await post("/maintain", request);
    const old = versions[tool].current;
    if (data.current) versions[tool].current = data.current;
    renderVersions();
    let message = updating ? tools[tool] + " " + data.current +
      (old === data.current ? " je aktuální. " : " je nainstalovaný. ") : "";
    if (tool === "t3") return feedback(message + "Obnov stránku, aby se načetl nový web.");
    const failures = data.projects.filter(p => p.error).length;
    if (!data.projects.length) message += "Neběží žádný projekt s T3.";
    else if (failures) message += "Některé projekty se nepodařilo obnovit. Zkus znovu Obnovit modely.";
    else message += "Modely jsou obnovené. Rozbal projekt pro celý seznam.";
    feedback(message, !!failures);
    for (const p of data.projects) {
      if (p.error) {
        $("results").append(el("p", "error", p.name + " · T3 nepotvrdilo aktualizaci katalogu."));
        continue;
      }
      const entry = el("details");
      entry.append(el("summary", "", p.name + " · " + p.version + " · Modely (" + p.models.length + ")"),
        el("p", "models", p.models.join(" · ")));
      $("results").append(entry);
    }
  } catch (e) { feedback(e.message, true); }
  finally { pending(false); }
}

$("updates").onclick = () => {
  $("maintenance").showModal();
  return checkVersions();
};
$("maintenance").addEventListener("cancel", e => { if (maintaining) e.preventDefault(); });
$("check").onclick = checkVersions;
$("dismiss").onclick = () => $("maintenance").close();
$("decline").onclick = () => { $("confirmation").hidden = true; };

async function init() {
  if (launch) {
    const data = await post("/launch", {ticket:launch});
    session = data.session;
    localStorage.setItem(sessionKey, session);
  }
  if (!session) return lock();
  const data = await post("/projects");
  $("host").textContent = data.host === "Linux" ? "Linux" : "WSL";
  projects = data.projects;
  $("choose").disabled = false;
  $("updates").disabled = false;
  $("hint").textContent = "Vyber projekt nebo pokračuj ve vlákně T3.";
  showClient(app + "/");
  if (!projects.some(p => recent[p.id])) {
    picker.showModal();
    query.focus();
    if (!data.docker) notice("Docker neodpovídá. Spusť Docker a obnov seznam.");
    render();
  }
}

init().catch(e => lock(e.message));
