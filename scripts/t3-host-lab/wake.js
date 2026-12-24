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
        reject(Error(data.action==="terminal" ? "Terminál neodpovídá. Zkontroluj stav v Projektech." :
               "Vypršel čas čekání na Boxu. Zkontroluj Projekty a zkus zprávu odeslat znovu."));
      },data.action === "wake" || data.step === "start" ? 180000 : 15000);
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
  // A terminal start does not send a model turn. Ask the same client action
  // as the provider banner for a fresh probe of this Project's Boxa CLIs.
  // Never wait for those probes before handing the user their terminal.
  const starting = new Set();
  function indicateStart(view,on) {
    if (on) starting.add(view);
    else starting.delete(view);
    snapshot={...snapshot};
    for (const fn of listeners) fn();
  }
  async function refreshAfterStart(view) {
    const {environment,project,refreshProviders}=view;
    let timer;
    try {
      // A simultaneous Projects poll can briefly occupy the read queue.
      const readStatus=()=>request({action:"sleep",preheat:false});
      const current=await readStatus().catch(async()=>{
        await new Promise(resolve=>setTimeout(resolve,350));
        return readStatus();
      });
      if (current.environment!==environment || !Array.isArray(current.projects)) return;
      const row=current.projects.find(p=>p.id===project);
      if (!row || row.sleeping!==false || !Array.isArray(row.instances)) return;
      epoch++;
      update(current);
      const ids=new Set(row.instances.filter(id=>typeof id==="string" && localInstance.test(id)));
      const probes=[...ids].map(instanceId=>refreshProviders({
        environmentId:environment,input:{instanceId,fresh:true,refreshModels:true}
      }));
      await Promise.race([Promise.allSettled(probes),new Promise(resolve=>{timer=setTimeout(resolve,25000);})]);
    } catch {
      // The native banner and send preflight remain available on failure.
    } finally {
      clearTimeout(timer);
      indicateStart(view,false);
      void refresh();
    }
  }
  function useProviders(React,env,project,providers) {
    const data = React.useSyncExternalStore(subscribe,read);
    return React.useMemo(()=>{
      const waking = [...starting].some(v=>v.environment===env && v.project===project);
      const asleep = data.environment === env && data.projects.find(p=>p.id===project && (p.sleeping || waking));
      if (!asleep && !providers.some(p=>hostInstance.test(p.instanceId))) return providers;
      return providers.map(p=>{
        if (hostInstance.test(p.instanceId))
          return {...p,supportedRuntimeModes:hostModes(p.supportedRuntimeModes)};
        return asleep && asleep.instances.includes(p.instanceId) && p.enabled && (!waking || p.status!=="ready")
          ? {...p, status:"warning", message:waking?"Ověřuji agenty v Boxě…":notice,
             modelsRetained:p.models.length>0, boxaSleeping:true}
          : p;
      });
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
  // Bind shortcuts only to a committed, visible ChatView. Another view can
  // stay mounted behind it, and a draft can change Projects without navigation.
  const terminalViews = new Set();
  function useTerminal(React,enabled,environment,project,thread,draft,refreshProviders) {
    React.useLayoutEffect(()=>{
      if (!enabled || !environment || !project || !thread ||
          thread.environmentId !== environment || thread.projectId !== project || !thread.id) return;
      const view = Object.freeze({environment,project,thread:thread.id,draft,refreshProviders});
      terminalViews.add(view);
      return ()=>{ terminalViews.delete(view); };
    },[enabled,environment,project,thread?.id,thread?.environmentId,thread?.projectId,draft]);
  }
  function visibleTerminal() {
    // Identity only: minimizing must not cancel an already confirmed launch.
    let route;
    try { route = location.pathname.split("/").slice(1).map(decodeURIComponent); }
    catch { return; }
    if (route.length !== 2) return;
    const matches = [...terminalViews].filter(v=>v.draft
      ? route[0]==="draft" && route[1]===v.draft
      : route[0]===v.environment && route[1]===v.thread);
    if (matches.length===1) return matches[0];
  }
  function terminalNotice(text) {
    // Do not let the notice expire before the user returns.
    if (document.hidden) {
      document.addEventListener("visibilitychange",()=>terminalNotice(text),{once:true});
      return;
    }
    const node=showWakeProgress();
    node.textContent=text;
    setTimeout(()=>node.remove(),5500);
  }
  let pendingTerminal;
  async function prepareTerminal(view,external,open) {
    if (!view || visibleTerminal()!==view || pendingTerminal===view) return;
    pendingTerminal=view;
    const current=()=>visibleTerminal()===view && pendingTerminal===view;
    const command={action:"terminal",environment:view.environment,project:view.project,
      thread:view.draft ? null : view.thread,external};
    let progress;
    const timer=setTimeout(()=>{
      if (!current()) return;
      progress=showWakeProgress();
      progress.textContent="Ověřuji Boxu pro terminál…";
    },550);
    try {
      let result=await request({...command,step:"check"});
      if (!current()) return;
      if (result.sleeping===true) {
        if (!window.confirm("Spustit Boxu „"+result.name+"“ pro terminál?"+
            (result.compose ? "\nSpustí se i nastavený Docker Compose." : "")) || !current()) return;
        clearTimeout(timer);
        progress ??= showWakeProgress();
        progress.textContent="Spouštím Boxu pro terminál…";
        indicateStart(view,true);
        try {
          result=await request({...command,step:"start"});
          if (!result.ready) throw Error(offline);
        } catch (e) {
          indicateStart(view,false);
          throw e;
        }
        void refreshAfterStart(view);
        if (!current()) return;
      }
      if (!result.ready) throw Error(offline);
      if (external) {
        const tab=await request({...command,step:"open"});
        if (!tab.ready) throw Error(offline);
      } else open?.();
      return true;
    } catch (e) {
      if (current()) terminalNotice(e.message || offline);
    } finally {
      clearTimeout(timer);
      progress?.remove();
      if (pendingTerminal===view) pendingTerminal=undefined;
    }
  }
  function commandView(ref,project) {
    const view=visibleTerminal();
    if (view && project===view.project && ref?.environmentId===view.environment &&
        ref.threadId===view.thread) return view;
  }
  // terminal.open acknowledges the outer PTY before docker exec and .zshrc.
  // ZLE enables bracketed paste when the interactive editor accepts input.
  // Observe only this session via T3. No command or output crosses the bridge.
  function waitForPrompt(view,term,registry,observe) {
    if (!view || visibleTerminal()!==view || term?.threadId!==view.thread ||
        !term.terminalId || !term.pid || term.status!=="running") return false;
    // T3 may replay an old prompt followed by a combined terminal-mode reset.
    function ready(text) {
      let enabled=false;
      for (const match of text.matchAll(/\x1b\[\?([0-9;]+)([hl])/g)) {
        if (match[1].split(";").includes("2004")) enabled=match[2]==="h";
      }
      return enabled;
    }
    if (ready(term.history)) return true;
    return new Promise(resolve=>{
      let unsubscribe;
      const done=ok=>{
        clearTimeout(timer);
        unsubscribe?.();
        resolve(ok && visibleTerminal()===view);
      };
      const timer=setTimeout(()=>done(false),15000);
      function check(result) {
        if (result._tag==="Failure" || visibleTerminal()!==view) return done(false);
        if (result._tag!=="Success" || !result.value.version) return;
        const state=result.value;
        if (state.pid!==term.pid || state.sessionGeneration!==term.sessionGeneration ||
            state.status!=="running") return done(false);
        if (ready(state.output.chunks.map(c=>c.data).join(""))) done(true);
      }
      try {
        const atom=observe({environmentId:view.environment,
          input:{threadId:view.thread,terminalId:term.terminalId}});
        unsubscribe=registry.subscribe(atom,check);
        check(registry.get(atom));
      } catch { done(false); }
    });
  }
  function embeddedTerminal(ref,open) {
    const view=visibleTerminal();
    if (!view || ref.environmentId!==view.environment || ref.threadId!==view.thread) return false;
    void prepareTerminal(view,false,open);
    return true;
  }
  window.addEventListener("keydown",event=>{
    if (!event.isTrusted || !event.ctrlKey || !event.altKey || event.shiftKey || event.metaKey ||
        document.hidden || event.code!=="KeyJ" || event.isComposing || event.defaultPrevented ||
        event.getModifierState?.("AltGraph") || document.querySelector('dialog[open],[aria-modal="true"]')) return;
    const view=visibleTerminal();
    if (!view) return;
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) void prepareTerminal(view,true);
  },true);
  // T3 treats an absent or empty provider list as supporting all modes.
  // Never drop a provider's own restriction or offer Full access on HOST.
  function hostModes(supported) {
    const available = !supported?.length || (supported.includes("auto") && supported.includes(supervised));
    return available ? [supervised,"auto"] : [supervised];
  }

  // A turn or a visit to a different thread can unmount ChatView. A manual
  // grant of Auto lives in page memory only. Never infer it from T3 history.
  // T3's route key already includes the environment. Bind each choice to
  // the exact project and provider too. A new selection revokes old sends.
  const hostChoices = new Map();
  const liveDefaults = new WeakSet();
  // Only a downgrade can survive a full page navigation in the same tab.
  function supervisedOverride(key, enabled) {
    if (defaults.hostComposerMode !== "auto") return false;
    try {
      if (enabled === true) sessionStorage.setItem(key,"1");
      if (enabled === false) sessionStorage.removeItem(key);
      return sessionStorage.getItem(key) === "1";
    } catch { return false; }
  }
  const choiceListeners = new Set();
  function subscribeChoice(listener) {
    choiceListeners.add(listener);
    return ()=>choiceListeners.delete(listener);
  }
  function updateChoice(thread,choice) {
    if (choice) hostChoices.set(thread,choice);
    else if (!hostChoices.delete(thread)) return;
    for (const listener of choiceListeners) listener();
  }
  function hostDefault(environment,project) {
    return defaults.hostComposerMode === "auto" && !!environment && environment === snapshot.environment &&
      snapshot.projects.some(p=>p.id === project);
  }
  async function checkHostDefault(environment,project) {
    // Refresh only the route. Do not warm up providers or wake any Boxa.
    const data = await request({action:"sleep"});
    if (data.environment !== environment || !Array.isArray(data.projects) ||
        !data.projects.some(p=>p.id === project))
      throw Error("Projekt už není v nabídce Boxy. Otevři Projekty a zkontroluj ho.");
  }
  function useHostChoice(React,environment,project,thread,instance,multiple,supported) {
    const host = hostInstance.test(instance);
    const known = !!environment && !!project && !!thread && !!instance;
    const eligible = known && host && multiple === null && hostModes(supported).includes("auto");
    const selected = React.useSyncExternalStore(subscribeChoice,()=>hostChoices.get(thread));
    const matches = eligible && selected?.instance === instance &&
      selected.environment === environment && selected.project === project;
    // The local default is valid only for this mount and a known Lab Project.
    // A manual Supervised choice overrides it, including after a remount.
    const key = "boxa.supervised:" + JSON.stringify([environment,project,thread,instance]);
    const automatic = eligible && !selected && hostDefault(environment,project) && !supervisedOverride(key);
    const scope = React.useMemo(()=>({instance,environment,project,thread,automatic}),
      [environment,project,thread,instance,eligible,automatic]);
    React.useLayoutEffect(()=>{
      scope.active = true;
      if (automatic) liveDefaults.add(scope);
      // Missing provider data during refresh is not a switch. Until the
      // provider resolves again, the composer can only be Supervised.
      if (selected && !matches && (known || multiple !== null) && hostChoices.get(thread) === selected)
        updateChoice(thread,null);
      return ()=>{scope.active = false; liveDefaults.delete(scope);};
    },[scope,thread,selected,matches,known,multiple,automatic]);
    const choose = React.useCallback(next=>{
      if (!scope.active || !thread) return;
      if (eligible) supervisedOverride(key,next !== "auto");
      updateChoice(thread,eligible ? {instance,environment,project,allow:next === "auto"} : null);
    },[scope,thread,eligible,instance,environment,project,key]);
    const auto = matches && selected.allow ? selected : automatic ? scope : null;
    return {auto,choose:host || multiple !== null ? choose : null};
  }
  function mode(environment,project,instance,multiple,draft,previous,fallback,auto) {
    if (!instance || multiple !== null) return supervised;
    if (hostInstance.test(instance)) return auto?.instance === instance ? "auto" : supervised;
    if (!localInstance.test(instance)) return draft ?? previous ?? fallback;
    if (!environment || snapshot.environment !== environment ||
        !snapshot.projects.some(p=>p.id === project && p.instances.includes(instance))) return supervised;
    // Imported threads are stored supervised. Only the chosen verified Boxa
    // receives the default, with a manual lower selection kept for this turn.
    return defaults.boxaRuntimeMode === "full-access" ? draft ?? "full-access" : supervised;
  }
  function unsafeMode(instance,mode,multiple,auto,thread,environment,project,threadProject) {
    if (multiple !== null || !instance) return mode !== supervised;
    if (!hostInstance.test(instance) || mode === supervised) return false;
    if (mode !== "auto" || !auto || auto.instance !== instance || auto.environment !== environment ||
        auto.project !== project || threadProject !== project) return true;
    if (auto.automatic) return !liveDefaults.has(auto) || auto.thread !== thread ||
      hostChoices.has(thread) || !hostDefault(environment,project);
    return !auto.allow || auto !== hostChoices.get(thread);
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
    useTerminal,embeddedTerminal,commandView,prepareCommand:view=>prepareTerminal(view,false),
    waitForPrompt,beforeSend,checkHostDefault,useProviders,useHostChoice,refresh,mode,unsafeMode,displayContext,CacheStatus
  })});
})();
