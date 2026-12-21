// Installed before the pinned ChatView module. Keep prompts, files and credentials
// completely outside this channel, including while the user is waiting.
(() => {
  "use strict";
  if (location.origin !== "http://127.0.0.1:39830" || window !== window.top) return;
  const picker = "http://127.0.0.1:39831";
  const localInstance = /^(codex|claudeAgent)-p[a-f0-9]{20}$/;
  const defaults = /*LAB_DEFAULTS*/{};
  const supervised = "approval-required";
  const hostInstance = /^(codex|claudeAgent)-host$/;
  // Only seed the requested visual preferences, once per configuration.
  // Later changes in Settings are the user's own, including explicit hides.
  function seedAppearance() {
    if (typeof defaults.showBranch !== "boolean") return;
    const key = "t3code:client-settings:v1";
    const marker = "boxa.lab.appearance.v1";
    const options = {
      persistComposerContextStrip:defaults.keepComposerContext,
      usageLimitsShowUsed:!defaults.showRemaining,
      threadDetailsItems:{branch:defaults.showBranch,usage:defaults.showUsageLimits,
                          context:defaults.showContextWindow}
    };
    const version = JSON.stringify(options);
    try {
      const raw = localStorage.getItem(key);
      if (raw && localStorage.getItem(marker) === version) return;
      const current = JSON.parse(raw ?? "{}");
      if (!current || typeof current !== "object" || Array.isArray(current)) return;
      const threadDetailsItems = {...current.threadDetailsItems,...options.threadDetailsItems};
      localStorage.setItem(key,JSON.stringify({...current,...options,threadDetailsItems}));
      localStorage.setItem(marker,version);
    } catch { /* Leave unavailable or malformed browser storage untouched. */ }
  }
  seedAppearance();

  // Only for Thread details. Never change the provider's context or compaction decisions.
  function displayContext(instance, usage, live) {
    const cap = defaults.claudeContextDisplayLimit;
    if (!/^claudeAgent(?:-host|-b|-p[a-f0-9]{20})?$/.test(instance) ||
        !Number.isFinite(usage?.usedTokens) || usage.usedTokens < 0) return usage;
    const cache = cacheTiming(usage,live);
    if (cache) usage = {...usage,boxaCache:cache};
    if (!cap) return usage;
    const actual = usage.maxTokens > 0 ? usage.maxTokens : null;
    const maxTokens = Math.min(cap, actual ?? cap);
    const percent = 100 * usage.usedTokens / maxTokens;
    return {...usage, maxTokens, usedPercentage:Math.min(100, Math.floor(percent)),
      boxaTone:percent >= 80 ? "error" : usage.usedTokens >= 150000 ? "warning" : "boxaGreen",
      boxaWindow:actual};
  }

  function cacheTiming(usage, live) {
    // Never use timing from an earlier usage snapshot after a thread switch.
    const last = Date.parse(usage.updatedAt);
    if (!Number.isFinite(last) || !usage.usedTokens) return null;
    if (live?.updatedAt && Date.parse(live.updatedAt) !== last) live = null;
    const expiry = Date.parse(live?.promptCacheExpiresAt);
    if (Number.isFinite(expiry)) return {expires:expiry,source:"Čas z T3"};
    const ttl = live?.promptCacheTtlMs;
    if (ttl === 300000 || ttl === 3600000)
      return {expires:last+ttl,source:"Doba platnosti z T3 · "+(ttl/60000)+" min"};
    return {expires:last+3600000,source:"T3 neuvedlo dobu platnosti. Počítám s 1 hodinou."};
  }

  function CacheStatus({React,jsx,cache}) {
    const [,tick] = React.useState(0);
    React.useEffect(()=>{
      const timer = setInterval(()=>tick(x=>x+1),15000);
      return ()=>clearInterval(timer);
    },[]);
    const left = cache.expires - Date.now();
    const until = new Date(cache.expires).toLocaleTimeString("cs-CZ",{hour:"2-digit",minute:"2-digit"});
    const ago = Math.floor(-left/60000);
    const cold = ago >= 60 ? Math.floor(ago/60)+" h" : ago+" min";
    const text = left > 0 ? Math.ceil(left/60000)+" min · do "+until :
      ago > 0 ? "Vypršela před "+cold : "Právě vypršela";
    const color = left <= 0 ? "text-error-foreground" :
      left <= 600000 ? "text-warning-foreground" : "text-success-foreground";
    return jsx("div",{className:"flex items-center justify-between gap-2 text-xs",
      title:cache.source+" · "+new Date(cache.expires).toLocaleString("cs-CZ"),
      children:[jsx("span",{className:"text-muted-foreground",children:"Cache · odhad"},"label"),
        jsx("span",{className:color+" tabular-nums",children:text},"time")]});
  }

  const notice = "Boxa spí. Spustí se při odeslání zprávy.";
  const offline = "T3 Lab se nespojilo se službou Boxy. Otevři Lab zástupcem a zkus to znovu.";
  const listeners = new Set();
  let snapshot = {projects:[]};
  let bridge;
  let polling = false;
  let epoch = 0;
  let active = 0;
  function channel() {
    if (!bridge) {
      bridge = new Promise((resolve,reject) => {
        const frame = document.createElement("iframe");
        frame.hidden = true;
        frame.title = "Boxa Lab";
        frame.referrerPolicy = "no-referrer";
        function ready(event) {
          if (event.origin !== picker || event.source !== frame.contentWindow ||
              event.data !== "boxa.bridge.ready") return;
          window.removeEventListener("message",ready);
          clearTimeout(timer);
          resolve(frame);
        }
        window.addEventListener("message",ready);
        const timer = setTimeout(()=>{
          window.removeEventListener("message",ready);
          frame.remove(); reject(Error(offline));
        },6000);
        frame.src = picker + "/bridge";
        document.body.append(frame);
      }).catch(e => { bridge = null; throw e; });
    }
    return bridge;
  }
  async function request(data) {
    const frame = await channel();
    return new Promise((resolve,reject) => {
      const {port1,port2} = new MessageChannel();
      const timer = setTimeout(() => {
        port1.close();
        frame.remove();
        bridge = null;
        reject(Error("Vypršel čas čekání na Boxu. Zkontroluj Projekty a zkus zprávu odeslat znovu."));
      },data.action === "wake" ? 180000 : 15000);
      port1.onmessage = event => {
        port1.close();
        clearTimeout(timer);
        const result = event.data;
        if (!result || result.error) reject(Error(result?.error || offline));
        else resolve(result);
      };
      frame.contentWindow.postMessage(data,picker,[port2]);
    });
  }
  function update(data) {
    if (JSON.stringify(data) === JSON.stringify(snapshot)) return;
    snapshot = data;
    for (const fn of listeners) fn();
  }
  let preheat = true;
  let lastHint = -Infinity;
  let lastActivity = -Infinity;
  function hint() {
    // Boolean only. Never read or transmit the input, target or draft.
    lastActivity = Date.now();
    if (Date.now() - lastHint < 40000) return;
    preheat = true;
    refresh();
  }
  async function refresh() {
    if (polling || active || document.hidden || !listeners.size) return;
    const version = epoch;
    polling = true;
    try {
      const warm = preheat || (Date.now() - lastHint >= 40000 && Date.now() - lastActivity < 60000);
      preheat = false;
      if (warm) lastHint = Date.now();
      const data = await request({action:"sleep",preheat:warm});
      if (version === epoch && Array.isArray(data.projects)) update(data);
    } catch {
      if (version === epoch) update({projects:[]});
    } finally {
      polling = false;
    }
  }
  function subscribe(fn) {
    listeners.add(fn);
    refresh();
    return () => listeners.delete(fn);
  }
  const read = () => snapshot;
  function useProviders(React,env,project,providers) {
    const data = React.useSyncExternalStore(subscribe,read);
    return React.useMemo(()=>{
      const asleep = data.environment === env && data.projects.find(p=>p.id===project && p.sleeping);
      if (!asleep) return providers;
      return providers.map(p=>asleep.instances.includes(p.instanceId) && p.enabled
        ? {...p, status:"warning", message:notice, modelsRetained:p.models.length>0, boxaSleeping:true}
        : p);
    },[data,env,project,providers]);
  }
  function showWakeProgress() {
    const progress = document.createElement("div");
    progress.setAttribute("role","status");
    progress.style.cssText = "position:fixed;z-index:2147483640;top:14px;left:50%;transform:translateX(-50%);border-radius:10px;padding:10px 16px;background:#163931;color:#c5f8e9;box-shadow:0 6px 24px #0003;font:500 13px/1.5 system-ui;pointer-events:none";
    progress.textContent = "Připravuji Boxu a ověřuji agenta…";
    document.body.append(progress);
    return progress;
  }
  function mode(environment,project,instance,multiple,draft,previous,fallback) {
    if (hostInstance.test(instance) || multiple?.length) return supervised;
    if (!localInstance.test(instance)) return draft ?? previous ?? fallback;
    if (!environment || snapshot.environment !== environment ||
        !snapshot.projects.some(p=>p.id === project && p.instances.includes(instance))) return supervised;
    // Imported threads are stored supervised. Only the chosen verified Boxa
    // receives the default, with a manual lower selection kept for this turn.
    return defaults.boxaRuntimeMode === "full-access" ? draft ?? "full-access" : supervised;
  }
  function unsafeMode(instance,mode,multiple) {
    return (hostInstance.test(instance) || multiple?.length > 0) && mode !== supervised;
  }
  async function beforeSend(environment,project,threadProject,instance,model) {
    if (!localInstance.test(instance)) return;
    if (!environment || !project || threadProject !== project) throw Error("Projekt vlákna nesouhlasí s vybranou Boxou.");
    active++;
    epoch++;
    // The snapshot controls presentation only. Always verify the route on the server.
    const sleeping = snapshot.environment === environment && snapshot.projects.some(
      p => p.id === project && p.sleeping && p.instances.includes(instance)
    );
    let progress;
    const timer = sleeping ? setTimeout(()=>{ progress = showWakeProgress(); },550) : undefined;
    try {
      const result = await request({action:"wake",environment,project,instance,model});
      if (result.ready !== true) throw Error(offline);
      if (snapshot.environment === environment)
        update({...snapshot,projects:snapshot.projects.map(p=>p.id===project?{...p,sleeping:false}:p)});
    } finally {
      clearTimeout(timer);
      progress?.remove();
      active--;
      refresh();
    }
  }
  window.addEventListener("focus",hint);
  document.addEventListener("input",hint,{passive:true});
  document.addEventListener("visibilitychange",refresh);
  setInterval(refresh,10000);
  Object.defineProperty(globalThis,"boxaLab",{value:Object.freeze({
    beforeSend,useProviders,refresh,mode,unsafeMode,displayContext,CacheStatus
  })});
})();
