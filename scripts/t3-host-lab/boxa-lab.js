// Lab sidebar extension. Keep the picker credentials on the other origin.
(() => {
  "use strict";
  if (location.origin !== "http://127.0.0.1:39830") return;
  const picker = "http://127.0.0.1:39831";
  let popup;
  function show() {
    if (popup?.open) return;
    const dialog = document.createElement("dialog");
    dialog.setAttribute("aria-label", "Projekty Boxy");
    dialog.style.cssText = "width:100vw;height:100dvh;max-width:none;max-height:none;margin:0;padding:0;border:0;background:transparent";
    const frame = document.createElement("iframe");
    frame.title = "Projekty · Boxa Lab";
    frame.referrerPolicy = "no-referrer";
    frame.style.cssText = "display:block;width:100%;height:100%;border:none";
    frame.src = picker + "/";
    const message = event => {
      if (event.origin !== picker || event.source !== frame.contentWindow) return;
      const {type,environment,thread} = event.data || {};
      if (type === "quitting") dialog.oncancel = e => e.preventDefault();
      if (type === "quit-cancelled") dialog.oncancel = null;
      if (type === "quit") {
        const tag = event.data.windowTag;
        if (typeof tag === "string" && /^[a-f0-9]{32}$/.test(tag)) {
          // Scope the optional native fallback to this one window.
          document.title = "Boxa T3 " + tag;
          window.setTimeout(() => { document.title = "Boxa T3 · Vypnuto"; }, 6000);
        }
        window.close();
      }
      if (type === "close") dialog.close();
      const valid = value => typeof value === "string" && /^[\w:-]{1,140}$/.test(value);
      if (type === "thread" && valid(environment) && valid(thread)) {
        dialog.close();
        const dest = "/" + encodeURIComponent(environment) + "/" + encodeURIComponent(thread);
        if (location.pathname !== dest) location.assign(dest);
      }
    };
    window.addEventListener("message", message);
    dialog.onclose = () => {
      window.removeEventListener("message", message);
      dialog.remove();
      globalThis.boxaLab?.refresh();
    };
    dialog.append(frame);
    document.body.append(dialog);
    popup = dialog;
    dialog.showModal();
  }
  window.addEventListener("keydown", event => {
    if (event.altKey && event.shiftKey && event.code === "KeyP" && !event.repeat) {
      event.preventDefault();
      show();
    }
  });
  let queued = false;
  function install() {
    queued = false;
    for (const list of document.querySelectorAll('[data-sidebar="content"]')) {
      const area = list.closest('[data-slot="scroll-area-viewport"]')?.parentElement;
      const parent = area?.parentElement || list;
      if (parent.querySelector(":scope > [data-boxa-picker]")) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.boxaPicker = "true";
      button.title = "Projekty, běžící Boxy a Docker Compose · Alt+Shift+P";
      button.setAttribute("aria-haspopup", "dialog");
      button.style.cssText = "display:flex;align-items:center;gap:8px;cursor:pointer;margin:4px 10px 7px;padding:7px 10px;border:1px solid #0a998045;border-radius:8px;background:#0a998018;font:600 13px/18px system-ui;color:inherit;flex-shrink:0";
      button.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#0a9980" stroke-width="2" stroke-linejoin="round"><path d="M2 7V5a1 1 0 0 1 1-1h6l3 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2ZM2 9h20"/></svg>Projekty<span style="margin-left:auto;font-size:11px;opacity:.72">Boxy ▾</span>';
      button.onclick = show;
      if (area) area.before(button);
      else list.prepend(button);
    }
  }
  new MutationObserver(() => {
    if (!queued) {
      queued = true;
      requestAnimationFrame(install);
    }
  }).observe(document.body, {subtree:true, childList:true});
  install();
})();
