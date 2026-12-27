// The session never leaves the picker origin. No arbitrary URL or command relay.
(() => {
  "use strict";
  if (parent === window || parent !== top) return;
  window.addEventListener("message", async event => {
    if (event.origin !== "http://127.0.0.1:39830" || event.source !== parent ||
        event.ports.length !== 1) return;
    const port = event.ports[0];
    const {action, environment, project, instance, model} = event.data || {};
    if (!["sleep","wake","terminal"].includes(action)) return;
    const terminal = action === "terminal";
    try {
      let session;
      try { session = localStorage.getItem("boxa.lab.session"); } catch {}
      const response = await fetch(terminal ? "/control" : action === "sleep" ? "/sleep" : "/wake", {
        method:"POST", headers:{"Content-Type":"application/json","X-Boxa":session || "t3-browser"},
        credentials:"same-origin", cache:"no-store", redirect:"error",
        body: JSON.stringify(terminal ? {action, environment, project, thread:event.data.thread,
          external:event.data.external, step:event.data.step} : action === "sleep" ? (event.data.preheat === true ? {preheat:true} : {}) :
          {environment,project,instance,model})
      });
      if (response.status === 401) {
        port.postMessage({error:"Přihlášení k Boxám se nepodařilo ověřit. Ve WSL spusť boxa t3 --lab --pair a otevři soukromý odkaz ve stejném prohlížeči."});
        return;
      }
      const data = await response.json();
      port.postMessage(response.ok ? data : {error:data.error || "Boxa neodpovídá. Zkus otevřít Projekty."});
    } catch {
      port.postMessage({error:"Panel Boxy neodpovídá. Zkontroluj připojení v Projektech."});
    } finally {
      port.close();
    }
  });
  parent.postMessage("boxa.bridge.ready","http://127.0.0.1:39830");
})();
