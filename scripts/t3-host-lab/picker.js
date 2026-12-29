"use strict";

const $ = id => document.getElementById(id);
const app = "http://127.0.0.1:39830";
const picker = $("picker");
const embedded = window.parent !== window;
const query = $("query");
const list = $("list");
const sessionKey = "boxa.lab.session";
const recentKey = "boxa.lab.recent";
const launch = new URLSearchParams(location.hash.slice(1)).get("launch");
if (location.hash) history.replaceState(null, "", "/");
function session() {
  try { return localStorage.getItem(sessionKey) || "t3-browser"; }
  catch { return "t3-browser"; }
}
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

async function post(path, body = {}) {
  let response, result;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Boxa": session()},
      body: JSON.stringify(body), credentials: "same-origin", redirect: "error", cache: "no-store"
    });
    result = await response.json();
  } catch {
    throw Object.assign(new Error("Spojení s T3 Lab se přerušilo."), {lost:true});
  }
  if (response.status === 401) {
    throw new Error(path === "/launch" ?
      "Odkaz už neplatí. Ve WSL spusť boxa t3 --lab pro nový odkaz." :
      "Přihlášení k Projektům se nepodařilo ověřit. Ve WSL spusť boxa t3 --lab --pair a otevři soukromý odkaz ve stejném prohlížeči.");
  }
  if (!response.ok) throw new Error(result.error || "Služba Boxy neodpověděla.");
  return result;
}

// The course of a stop comes from the server's record. It has its own place, so
// neither a notice nor the refresh of the list covers it.
const operationTitles = {stop:"Zastavení Boxy", restart:"Restart Boxy", stopAll:"Zastavení všech Box",
  quit:"Ukončení T3 a Box"};
let operationId = null;
let hiddenOperation = null;
let shownOperation = "";
let deciding = false;
let countdowns = [];
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const now = () => globalThis.performance?.now() ?? Date.now();
const leftovers = {processes:"běžící procesy prohlížeče", "display-grant":"přístup k obrazovce",
  "firewall-rule":"pravidlo firewallu", unknown:"neznámý stav",
  files:"staré soubory a logy", "files-unknown":"soubory, které nejde zkontrolovat"};
const kinds = list => list.map(kind => leftovers[kind] || leftovers.unknown).join(", ");

// The host has the clock and decides. Here the number only runs between two answers.
function tick() {
  for (const {line, until} of countdowns)
    line.textContent = "Bez tvé volby se Boxa zastaví nouzově za " + Math.max(0, Math.ceil((until - now()) / 1000)) + " s.";
}
window.setInterval?.(tick, 1000);

// Sent once. A lost answer is not sent again, the record shows what happened.
async function decide(body) {
  if (deciding) return;
  deciding = true;
  for (const button of tree($("operation"))) if (button.onclick) button.disabled = true;
  let result;
  try { result = await post("/recovery", body); }
  catch (e) {
    notice(e.lost ? "Spojení se přerušilo. Volba možná platí, sleduj stav níž." : e.message);
    result = await post("/progress", {seen:-1}).catch(() => null);
  }
  deciding = false;
  shownOperation = "";
  if (result) showOperation(result.operation, result.cleanup);
  else for (const button of tree($("operation"))) if (button.onclick) button.disabled = false;
}
const tree = root => [root, ...Array.from(root.children || []).flatMap(tree)];

function choice(key, label, body, cls) {
  const button = el("button", cls, label);
  button.dataset.key = key;
  button.disabled = deciding;
  button.onclick = () => decide(body);
  return button;
}

function recoveryPanel(operation, row) {
  const {window:id, stage, reason, next, risk, left, looking, looks} = row.recovery;
  const box = el("section", "recovery"), body = {operation:operation.id, window:id};
  box.append(el("p", "warning", stage + " · " + reason));
  if (left !== null) {
    const line = el("p", "countdown");
    line.setAttribute("role", "timer");
    line.setAttribute("aria-live", "off");
    countdowns.push({line, until:now() + left * 1000});
    box.append(line);
  }
  box.append(el("p", "", next));
  if (risk) box.append(el("p", "", risk));
  else if (!looking) box.append(el("p", "", "Nouzové zastavení teď není bezpečné, proto neběží žádný odpočet."));
  if (looking || looks > 1) box.append(el("p", "", looking ? "Ověřuji Boxu…" : "Poslední ověření nic nezměnilo."));
  const buttons = el("div", "actions");
  buttons.append(choice("check" + id, "Znovu ověřit", {...body, choice:"check"}));
  if (left !== null) buttons.append(choice("now" + id, "Zastavit nouzově teď", {...body, choice:"now"}, "danger"));
  box.append(buttons);
  return box;
}

// What a stop left on this computer. It stays here until a person says that they know.
function cleanupPanel(entry) {
  const line = el("section", "recovery");
  line.append(el("p", "warning", entry.name + " · Po Agent-browseru zůstává " + kinds(entry.kinds) + "."),
    el("span", "", "Boxy se to netýká. Úklid dokončíš ve WSL:"),
    el("code", "", "boxa agent-browser stop " + entry.name));
  const buttons = el("div", "actions");
  buttons.append(choice("ack" + entry.id, "Beru na vědomí", {choice:"acknowledge", cleanup:entry.id}));
  line.append(buttons);
  return line;
}

function showOperation(operation, cleanup = []) {
  const box = $("operation");
  operationId = operation?.id ?? null;
  // Only a row that still waits has a clock and choices, whatever else the answer has.
  if (operation) operation = {...operation, rows:operation.rows.map(row =>
    operation.done || row.state !== "working" ? {...row, recovery:null} : row)};
  // The number alone is no reason to draw the buttons again.
  const still = operation && {...operation, rows:operation.rows.map(row => row.recovery ?
    {...row, seconds:null, recovery:{...row.recovery, left:row.recovery.left !== null}} : row)};
  const state = JSON.stringify([still, hiddenOperation, cleanup]);
  if (state === shownOperation) {
    const waiting = operation ? operation.rows.filter(row => row.recovery && row.recovery.left !== null) : [];
    waiting.forEach((row, index) => { if (countdowns[index]) countdowns[index].until = now() + row.recovery.left * 1000; });
    return tick();
  }
  shownOperation = state;
  countdowns = [];
  const focused = document.activeElement?.dataset?.key;
  box.replaceChildren();
  const told = !operation || operation.id === hiddenOperation ||
    (operation.ok && !operation.rows.some(row => row.state === "kept" || row.warnings?.length));
  box.hidden = told && !cleanup.length;
  if (!told) operationPanel(box, operation, cleanup);
  for (const entry of cleanup) box.append(cleanupPanel(entry));
  tick();
  if (focused) tree(box).find(item => item.dataset?.key === focused)?.focus();
}

function operationPanel(box, operation, cleanup) {
  box.append(el("strong", "", operationTitles[operation.action] +
    (operation.ok ? " · Dokončeno" : operation.done ? " · Vyžaduje kontrolu" : " · Probíhá")));
  for (const row of operation.rows) {
    const line = el("p");
    const trouble = !["queued","working","stopped","gone","kept"].includes(row.state);
    line.append(el("b", "", row.name + " · "), el("span", trouble ? "warning" : "",
      row.text + (row.seconds === null || row.recovery ? "" : " " + row.seconds + " s")));
    if (row.long && row.state === "working") line.append(el("span", "warning", " " + row.long));
    if (row.warnings?.length) line.append(el("span", "warning", " Po Agent-browseru zůstává " + kinds(row.warnings) + "."));
    if (row.check) line.append(el("span", "", " Ověření ve WSL:"), el("code", "", row.check));
    box.append(line);
    if (row.recovery) box.append(recoveryPanel(operation, row));
  }
  if (operation.cancel) {
    const names = sent => operation.rows.filter(row => ["queued","working"].includes(row.state) && !!row.sent === sent)
      .map(row => row.name).join(", ");
    const open = names(false), sent = names(true);
    if (open || sent) box.append(el("p", "", (open ? "Zrušení ještě zabrání zastavení · " + open + ". " : "") +
      (sent ? "Už odeslané zastavení nevezme zpět · " + sent + "." : "")));
    const buttons = el("div", "actions");
    buttons.append(choice("cancel", "Zrušit vypnutí", {choice:"cancel", operation:operation.id}));
    box.append(buttons);
  }
  if (operation.note) box.append(el("p", "warning", operation.note));
  if (operation.done) {
    const hide = el("button", "", "Skrýt");
    hide.onclick = () => { hiddenOperation = operation.id; showOperation(operation, cleanup); };
    box.append(hide);
  }
}

// Shows the running stop until the request that started it ends.
async function follow(run) {
  let seen = -1;
  while (run.on) {
    let data;
    try { data = await post("/progress", {seen}); }
    catch { return; }
    if (!run.on || !Number.isInteger(data.version)) return;
    if (data.version === seen) await pause(1000);
    if (!run.on) return;
    seen = data.version;
    if (data.operation?.id === run.id) showOperation(data.operation, data.cleanup);
  }
}

// Another window started the stop, or this page was loaded again. Follow its record
// without Docker and without the list, so the choices are here too.
let watching = false;
async function watch() {
  if (watching) return;
  watching = true;
  let seen = -1;
  try {
    while (!busy) {
      const data = await post("/progress", {seen});
      if (busy) break;
      showOperation(data.operation, data.cleanup);
      if (!data.operation || data.operation.done) break;
      await pause(data.version === seen ? 1000 : 250);
      seen = data.version;
    }
  } catch {} finally { watching = false; }
}

// The answer of a stop was lost. Only look at its record, never send it again.
// The preview gave the ID, so a stop from another window is not taken for it.
async function rejoin(run) {
  let seen = -1, failures = 0;
  notice("Spojení se přerušilo. Zjišťuji, jak akce pokračuje…");
  while (failures < 5) {
    try {
      const {version, operation, cleanup} = await post("/progress", {seen});
      failures = 0;
      if (!run.id || operation?.id !== run.id)
        return "Spojení se přerušilo a výsledek této akce není jistý. Ověř stav Box v seznamu.";
      showOperation(operation, cleanup);
      if (operation.done) return operation.ok ? "Akce je dokončená. Zkontroluj stav v seznamu." :
        "Akce skončila s problémem.";
      if (version === seen) await pause(1000);
      seen = version;
    } catch (e) {
      if (!e.lost) return e.message;
      failures++;
      await pause(2000);
    }
  }
  return "T3 Lab neodpovídá. Stav Box ověř ve WSL příkazem boxa ls.";
}

let expanded = null;
let worktrees = null;
let docker = false;
let unmanaged = 0;
let version = 0;
let loading = false;
const stacks = {on:"Stack běží", off:"Stack vypnutý", starting:"Stack se spouští…",
  partial:"Běží část stacku", error:"Chyba spuštění stacku", unknown:"Stav stacku neznámý"};

function actions(p, options) {
  const box = el("div", "actions");
  for (const [action, label, cls] of options) {
    const button = el("button", cls, label);
    button.disabled = !docker || p.stack === "starting";
    button.onclick = () => control(action, p);
    box.append(button);
  }
  return box;
}

async function loadTrees(p) {
  const request = worktrees = {id:p.id};
  render(true);
  try {
    request.data = await post("/worktrees", {id:p.id});
    request.time = new Date().toLocaleTimeString("cs-CZ");
  } catch (e) {
    request.error = e.message;
  }
  if (request === worktrees && expanded === p.id) render(true);
}

function treePanel(p) {
  const box = el("section","trees");
  box.setAttribute("aria-live","polite");
  const top = el("div","tool"), intro = el("div");
  const available = docker && p.running && !p.protected;
  const view = available && worktrees?.id === p.id ? worktrees : null;
  const data = view?.data;
  const pending = view && !data && !view.error;
  const hint = !available ? "Přehled je dostupný v běžící Boxě projektu." :
    pending ? "Kontroluji stav v Boxě…" : view?.error ||
    (data ? (data.items.length ? "Stav v " + view.time + " · Všechny větve sdílejí Docker této Boxy." :
        "V kořeni projektu není hlavní checkout Gitu.") :
        "Větve, místní změny a velikost vedlejších pracovních kopií.");
  intro.append(el("h2","","Git worktrees"), el("p",view?.error ? "warning" : "",hint));
  top.append(intro);
  if (available) {
    const actions = el("div","actions");
    const button = el("button","",pending ? "Načítám…" : data ? "Obnovit" : "Zobrazit");
    button.disabled = !!pending;
    button.setAttribute("aria-label",button.textContent + " worktrees · " + p.name);
    button.onclick = () => loadTrees(p);
    actions.append(button);
    top.append(actions);
  }
  box.append(top);
  const states = {clean:"Bez změn",dirty:"Změny",unknown:"Stav neověřen",
    outside:"Mimo projekt nebo neověřená cesta",prunable:"Chybí pracovní kopie"};
  for (const item of data?.items || []) {
    const line = el("div","tree");
    const text = el("div");
    const flags = [states[item.state] || states.unknown];
    if (item.ignored) flags.push("Ignorované soubory");
    if (item.locked) flags.push("Zamčeno");
    let path = item.main ? "Hlavní checkout" : item.path;
    if (!item.main && Number.isFinite(item.kib))
      path += " · " + (item.kib / 1024).toLocaleString("cs-CZ",{maximumFractionDigits:1}) + " MiB";
    text.append(el("strong","",item.branch),el("span","",path));
    const ok = item.state === "clean" && flags.length === 1;
    line.append(text,el("span",ok ? "clean" : "warning",flags.join(" · ")));
    box.append(line);
  }
  if (data?.more) box.append(el("p","warning","Další nezobrazené worktrees · " + data.more));
  return box;
}

function details(p) {
  const panel = el("div", "detail");
  const tool = (title, hint, options) => {
    const line = el("div", "tool"), intro = el("div");
    intro.append(el("h2", "", title), el("p", "", hint));
    line.append(intro);
    if (options.length) line.append(actions(p, options));
    panel.append(line);
  };
  tool(!docker ? "Docker není dostupný" : p.running ? "Boxa běží" : "Boxa je vypnutá", p.path,
    p.running ? [["restart","Restartovat"],["stop","Zastavit Boxu","danger"]] :
      [["start","Spustit Boxu","primary"]]);
  if (p.wezterm && p.running && p.added && !p.protected) {
    tool("Terminál Boxy", "Nová karta se zsh. V aktuálním vlákně také Ctrl+Alt+J.",
      [["wezterm", "WezTerm", "primary"]]);
  }
  const hint = p.changed ? "Konfigurace se změnila. Vypni automatický start a nastav ho znovu." :
    !p.compose ? "V kořeni ani ve složce docker/ není soubor Compose." :
    p.stack === "error" ? "Spuštění selhalo. Zkus znovu nebo ověř docker compose v terminálu Boxy." :
    p.compose + (p.running ? "" : " · Nejprve spusť Boxu.");
  tool("Docker Compose" + (p.stack ? " · " + stacks[p.stack] : ""), hint,
    p.compose && p.running ? [["up","Up","primary"],["stackStop","Stop"]] : []);
  if (p.compose || p.auto) {
    const label = el("label", "auto");
    const toggle = el("input");
    toggle.type = "checkbox";
    toggle.checked = p.auto;
    toggle.onchange = () => {
      const desired = toggle.checked;
      toggle.checked = p.auto;
      return control("auto",p,desired);
    };
    label.append(toggle,el("span","","Při spuštění Boxy z T3 automaticky spustit stack"));
    panel.append(label);
  }
  panel.append(treePanel(p));
  return panel;
}

// The version of this dialog, the same number as in controls.py. Raise both when it says
// something new that a person agrees to. Never take it from an answer of the server: a page
// that was loaded before an update has to say that its dialog is the old one.
const DIALOG = 1;

// Resolves to what the dialog showed, for the confirmation, or to null after a cancel.
function ask(action, data) {
  const shown = action === "stackStop" ? {} : {dialog:DIALOG};
  const fallback = ["stop","stopAll","quit"].includes(action) && data.items.length ? data.fallback : null;
  const titles = {quit:"Ukončit T3 a Boxy", stopAll:"Zastavit všechny Boxy", stop:"Zastavit Boxu",
    restart:"Restartovat Boxu", stackStop:"Zastavit stack"};
  const dialog = $("confirm");
  $("confirmTitle").textContent = titles[action] + "?";
  // Without the state of Jobs the person agrees to exactly that.
  const unsure = fallback && data.items.some(item => item.job === null);
  $("accept").textContent = (action === "quit" ? "Ukončit" : action === "restart" ? "Restartovat" : "Zastavit") +
    (unsure ? " i bez ověření Jobů" : "");
  $("impact").textContent = (action === "stackStop" ?
    "Služby Compose se zastaví. Boxa a agenti poběží dál." :
    (action === "stopAll" ? "Platí i pro Boxy spuštěné mimo T3. " : "") +
    "Ukončí se agenti, terminály a stacky uvnitř Boxy. Zkontroluj i práci mimo T3. " +
    "Boxa zachová pojmenované svazky a uklidí nepoužívané anonymní svazky.") +
    (data.unmanaged ? " Počet vynechaných kontejnerů mimo katalog je " + data.unmanaged + "." : "");
  if (action === "quit") {
    $("impact").textContent = (data.items.length ?
      "Zastaví se uvedené Boxy včetně jejich terminálů a stacků, i ty spuštěné mimo T3. Ověř si práci mimo T3. " :
      "Žádné Boxy neběží. ") +
      "T3 Lab se vypne pro všechna připojená zařízení. Potom se zavře toto okno.";
  }
  if (fallback) {
    $("impact").textContent += " Když řádné zastavení uvázne, panel ukáže důvod " +
      "a odpočet " + fallback + " s. Bez tvé volby se pak Boxa zastaví nouzově, i když nejde ověřit, jestli v ní běží Job. " +
      "Rozepsaná data se můžou ztratit, kontejner a svazky zůstanou. Vypnutí půjde zrušit.";
    shown.fallback = fallback;
  }
  $("targets").replaceChildren();
  for (const item of data.items) {
    const li = el("li", "", item.name);
    li.append(el("span","path",item.path));
    if (item.container) li.append(el("span","path","Kontejner " + item.container),
      el("span","path","Spuštěno " + item.started));
    if (item.working !== false)
      li.append(el("span","warning",item.working ? "V T3 právě běží úloha." : "Aktivitu T3 nelze ověřit."));
    if (item.job || item.job === null)
      li.append(el("span","warning",item.job ? "V Boxě běží Boxa Job. Zastavením skončí i jeho práce." :
        fallback ? "Stav Boxa Jobs nelze ověřit. Potvrzením souhlasíš, že se Boxa zastaví i tak a případný Job skončí. " +
          "Když kontrola po potvrzení Job najde, Boxa zůstane běžet." :
        "Stav Boxa Jobs nelze ověřit. Boxa se zastaví, jen když kontrola po potvrzení žádný Job nenajde."));
    $("targets").append(li);
  }
  return new Promise(resolve => {
    let confirmed = null;
    $("accept").onclick = () => { confirmed = shown; dialog.close(); };
    $("cancel").onclick = () => dialog.close();
    dialog.onclose = () => resolve(confirmed);
    dialog.showModal();
    $("cancel").focus();
  });
}

function lock(value) {
  busy = value;
  version++;
  list.inert = value;
  query.disabled = value;
  $("reload").disabled = value;
  $("close").disabled = value;
  $("quit").disabled = value || !docker;
  $("stopAll").disabled = value || !docker || !projects.some(p => p.running);
  for (const tab of document.querySelectorAll("[data-filter]")) tab.disabled = value;
}

async function control(action, p, enabled) {
  if (busy) return;
  lock(true);
  const title = p ? p.name + " · " : "";
  const pending = {wezterm:"Otevírám kartu ve WezTermu…",start:"Spouštím Boxu a ověřuji agenty…",stop:"Zastavuji Boxu…",
    restart:"Restartuji Boxu a ověřuji agenty…",stopAll:"Zastavuji Boxy…",
    up:"Spouštím stack…",stackStop:"Zastavuji stack…",auto:"Ukládám nastavení…"};
  const done = {wezterm:"Požadavek na novou kartu předán WezTermu.",start:"Boxa běží.",stop:"Boxa zastavena.",restart:"Boxa restartována.",
    up:"Spuštění stacku zadáno.", stackStop:"Stack zastaven.",
    auto:enabled ? "Stack se spustí při příštím startu Boxy z T3." : "Automatický start stacku vypnut."};
  let message = "";
  const run = {on:false};
  try {
    const body = p ? {id:p.id,action} : {action};
    if (!["auto","start","up","wezterm"].includes(action)) {
      notice("Kontroluji běžící Boxy…");
      const data = await post("/control", body);
      notice();
      const shown = data.confirm && await ask(action,data);
      if (!shown) return;
      Object.assign(body,{confirm:data.confirm},shown);
      run.id = data.operation;
    }
    notice(title + pending[action]);
    worktrees = null;
    if (["stop","restart","stopAll"].includes(action)) {
      hiddenOperation = operationId;
      run.on = true;
      follow(run);
    }
    const data = action === "auto" ? await post("/auto",{id:p.id,enabled}) : await post("/control",body);
    message = action === "stopAll" ? "Zastavené Boxy · " + data.stopped : title + done[action];
    if (data.kept?.length) message += ". Kontejner zůstal zastavený · " + data.kept.join(", ") +
      ". Po spuštění zkontroluj služby a data.";
    if (data.providerWarning) message += " Některý agent ještě není připraven.";
  } catch (e) {
    message = e.lost && run.on ? await rejoin(run) : e.message;
  } finally {
    run.on = false;
    lock(false);
    notice(message);
    await showProjects(true);
  }
}
$("stopAll").onclick = () => control("stopAll");

// The Lab is off, but an access on this computer is still open. Do not close over it.
function keepOpen(cleanup) {
  const box = $("operation");
  box.replaceChildren(...cleanup.map(cleanupPanel));
  for (const item of tree(box)) if (item.onclick) item.remove();
  const close = el("button", "", "Zavřít okno");
  close.onclick = () => embedded ? finish({type:"quit"}) : window.close();
  box.append(el("p", "", "Upozornění zůstane i po příštím spuštění T3 Lab, dokud ho nepotvrdíš."), close);
  box.hidden = false;
  notice("Boxy a T3 Lab jsou vypnuté.");
}

$("quit").onclick = async () => {
  if (busy) return;
  lock(true);
  let closed = false;
  const run = {on:false};
  try {
    notice("Kontroluji rozpracované úlohy a Boxy…");
    const plan = await post("/quit");
    notice();
    const shown = plan.confirm && await ask("quit", plan);
    if (!shown) return;
    notice("Ukončuji Boxy a T3 Lab. Počkej na dokončení…");
    if (embedded) window.parent.postMessage({type:"quitting"}, app);
    hiddenOperation = operationId;
    run.id = plan.operation;
    run.on = true;
    follow(run);
    const result = await post("/quit", {confirm:plan.confirm,...shown});
    run.on = false;
    showOperation(null);
    if (result.closed !== true) throw new Error("T3 nepotvrdilo vypnutí.");
    closed = true;
    list.replaceChildren();
    $("running").textContent = "T3 Lab je vypnutý";
    if (result.cleanup?.length) return keepOpen(result.cleanup);
    notice("Hotovo. Pokud prohlížeč okno nezavře, zavři ho ručně.");
    if (embedded) finish({type:"quit",windowTag:result.windowTag});
    else window.close();
  } catch (e) {
    notice(e.lost && run.on ? await rejoin(run) : e.message);
  } finally {
    run.on = false;
    if (!closed) {
      if (embedded) window.parent.postMessage({type:"quit-cancelled"}, app);
      lock(false);
      await showProjects(true);
    }
  }
};

function render(keepScroll = false) {
  const offset = keepScroll ? list.scrollTop : 0;
  const count = projects.filter(p=>p.running).length;
  $("running").textContent = docker ? "Běžící Boxy · " + count : "Docker není dostupný";
  $("hintLab").textContent = (unmanaged ? "Mimo katalog · " + unmanaged + ". " : "") +
    "Pozor, agent z Boxy může přes Git spustit kód na hostu. Otevírej jen důvěryhodné projekty.";
  $("stopAll").disabled = busy || !docker || !count;
  $("quit").disabled = busy || !docker;
  const term = query.value.toLocaleLowerCase().trim();
  const shown = projects.filter(p =>
    (filter === "all" || (filter === "recent" ? recent[p.id] : filter === "added" ? p.added : p.running))
    && p.path.toLocaleLowerCase().includes(term));
  shown.sort((a, b) => (recent[b.id]?.time || 0) - (recent[a.id]?.time || 0)
                   || Number(b.added) - Number(a.added) || Number(b.running) - Number(a.running) || a.name.localeCompare(b.name, "cs"));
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
    const info = [!docker ? "Stav neznámý" : p.running ? "Běží" : "Vypnutá"];
    if (p.protected) info.unshift("Řídicí složka Boxy · použij jiný checkout");
    if (p.working) info.push("Aktivní úloha");
    if (p.stack) info.push(stacks[p.stack]);
    if (p.auto) info.push(p.changed ? "Změna Compose" : "Auto");
    if (projects.some(other => other.name === p.name && other.id !== p.id)) info.unshift(p.path);
    const color = p.changed || p.stack === "error" ? "warning" : p.running ? "running" : "";
    names.append(name, el("span", "path " + color, info.join(" · ")));
    open.disabled = !docker || !!p.protected;
    open.append(icon("folder"), names, el("span", "action", p.added ? (p.running ? "Otevřít" : "Spustit") : "Přidat"));
    open.onclick = () => selectProject(p);
    const manage = el("button","manage","Boxa");
    manage.disabled = !!p.protected && !p.running;
    const isOpen = expanded === p.id;
    manage.setAttribute("aria-expanded",String(isOpen));
    manage.setAttribute("aria-label","Ovládání Boxy " + p.name);
    manage.append(icon("down"));
    manage.onclick = () => {
      worktrees = null;
      expanded = isOpen ? null : p.id;
      render(true);
      const selected = list.querySelector?.('[aria-expanded="true"]');
      selected?.focus({preventScroll:true});
      selected?.parentElement.scrollIntoView({block:"nearest"});
    };
    row.append(open, manage);
    if (isOpen) {
      row.className += " expanded";
      row.append(details(p));
    }
    list.append(row);
  }
  list.scrollTop = offset;
}

async function showProjects(quiet = false) {
  if (busy) return;
  const request = ++version;
  loading = true;
  if (!picker.open) {
    query.value = "";
    picker.showModal();
    query.focus();
  }
  if (!quiet) {
    notice();
    $("reload").disabled = true;
    list.replaceChildren(el("p", "empty", "Načítám projekty…"));
  }
  try {
    const data = await post("/projects");
    if (request !== version) return;
    showOperation(data.operation, data.cleanup);
    if (data.operation && !data.operation.done) watch();
    if (quiet && docker === data.docker && unmanaged === data.unmanaged &&
        JSON.stringify(projects) === JSON.stringify(data.projects)) return;
    projects = data.projects;
    docker = data.docker;
    if (!docker || !projects.some(p => p.id === expanded && p.running)) worktrees = null;
    unmanaged = data.unmanaged;
    if (!docker) notice("Docker neodpovídá. Spusť Docker a obnov seznam.");
    else if ($("notice").textContent.startsWith("Docker neodpovídá")) notice();
    render(quiet);
  } catch (e) {
    if (request !== version) return;
    docker = false;
    projects = [];
    list.replaceChildren();
    $("running").textContent = "Stav neznámý";
    $("stopAll").disabled = true;
    $("quit").disabled = true;
    notice(e.message);
  } finally {
    if (request === version) {
      loading = false;
      $("reload").disabled = false;
    }
  }
}

function finish(data) {
  if (embedded) window.parent.postMessage(data, app);
  else if (data.type === "thread") location.replace(app + "/" +
    encodeURIComponent(data.environment) + "/" + encodeURIComponent(data.thread));
  else location.replace(app);
}

async function selectProject(p) {
  if (busy) return;
  lock(true);
  notice("Připravuji " + p.name + " a kontroluji historii Codexu a Clauda…");
  try {
    const data = await post("/open", {id:p.id});
    recent[p.id] = {time:Date.now()};
    try { localStorage.setItem(recentKey, JSON.stringify(recent)); } catch {}
    if (data.historyWarning || data.imported) {
      notice(data.historyWarning ? "Historii se nepodařilo načíst. Při dalším výběru to zkusím znovu." :
        "Historie v sekci Settled · " + data.imported + (data.imported===1 ? " vlákno" : data.imported<5 ? " vlákna" : " vláken"));
      await new Promise(resolve => setTimeout(resolve, data.historyWarning ? 2800 : 850));
    }
    finish({type:"thread", environment:data.environment, thread:data.thread});
  } catch (e) {
    notice(e.message);
    lock(false);
    await showProjects(true);
  }
}
$("reload").onclick = () => showProjects();
$("close").onclick = () => finish({type:"close"});
picker.oncancel = e => {
  e.preventDefault();
  if (!busy) finish({type:"close"});
};
query.oninput = () => render();
query.onkeydown = e => {
  if (e.key === "Enter" && !e.isComposing && list.querySelectorAll(".open").length === 1)
    list.querySelector(".open").click();
};
for (const tab of document.querySelectorAll("[data-filter]")) {
  tab.onclick = () => {
    filter = tab.dataset.filter;
    for (const other of document.querySelectorAll("[data-filter]"))
      other.setAttribute("aria-pressed", String(other === tab));
    render();
  };
}

async function boot() {
  if (!launch || embedded) {
    watch();    // the list needs Docker, which can be what does not answer
    return showProjects();
  }
  try {
    const data = await post("/launch", {ticket:launch});
    if (!data.url.startsWith(app + "/pair#token=")) throw Error("Neplatný odkaz na T3.");
    try { localStorage.setItem(sessionKey, data.session); } catch {}
    location.replace(data.url);
  } catch (e) {
    picker.showModal();
    notice(e.message);
  }
}
window.setInterval?.(() => {
  if (picker.open && !document.hidden && !busy && !loading) showProjects(true);
}, 5000);
boot();
