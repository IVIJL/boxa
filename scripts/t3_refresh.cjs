// Sent on stdin to node inside an already running T3 Container. No credentials
// or raw T3 responses leave the Container.
"use strict";
const {execFileSync} = require("node:child_process");
const origin = "http://127.0.0.1:38429";
function auth(...args) {
  return execFileSync("/opt/t3/t3", ["auth", "session", ...args, "--base-dir", "/home/node/.t3"],
    {timeout: 10000, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"]});
}

function rpc(socket, tag, payload, id) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error("timeout")), 35000);
    function finish(err, value) {
      clearTimeout(timer);
      if (err) reject(err);
      else resolve(value);
    }
    socket.onclose = socket.onerror = () => finish(Error("closed"));
    socket.onmessage = event => {
      try {
        const decoded = JSON.parse(event.data);
        for (const msg of [decoded].flat()) {
          if (msg._tag === "Ping") socket.send(JSON.stringify({_tag:"Pong"}));
          if (msg._tag !== "Exit" || msg.requestId !== id) continue;
          if (msg.exit._tag !== "Success") return finish(Error("rpc"));
          finish(null, msg.exit.value);
        }
      } catch { finish(Error("protocol")); }
    };
    const send = () => socket.send(JSON.stringify({_tag:"Request", id, tag, payload, headers:[]}));
    if (socket.readyState === WebSocket.OPEN) send();
    else socket.onopen = send;
  });
}

async function main() {
  const instanceId = process.argv[2];
  if (!["codex", "claudeAgent"].includes(instanceId)) throw Error("invalid");
  const session = JSON.parse(auth("issue", "--scope", "orchestration:read",
    "--ttl", "90s", "--label", "Boxa model refresh", "--json"));
  let socket;
  try {
    const response = await fetch(origin + "/api/auth/websocket-ticket/rpc", {
      method:"POST", headers:{Authorization:"Bearer " + session.token},
      redirect:"error", signal:AbortSignal.timeout(5000)
    });
    if (!response.ok) throw Error("ticket " + response.status);
    const {ticket} = await response.json();
    socket = new WebSocket(origin.replace("http:", "ws:") +
      "/ws?orchestrationProtocol=2&wsTicket=" + encodeURIComponent(ticket));
    const describe = ({providers}) => {
      const p = providers.find(p => p.instanceId === instanceId);
      if (!p) throw Error("missing provider");
      return {version:p.version, status:p.status, models:p.models.map(m => m.slug)};
    };
    const before = describe(await rpc(socket, "server.getConfig", {}, "1"));
    const after = describe(await rpc(socket, "server.refreshProviders",
      {instanceId, fresh:true, refreshModels:true}, "2"));
    console.log(JSON.stringify({before,after}));
  } finally {
    socket?.close();
    auth("revoke", session.sessionId);
  }
}
main().catch(e => {
  console.error(/^(?:rpc|closed|timeout|protocol|missing provider|ticket \d+)$/.test(e.message)
    ? e.message : e.name);
  process.exitCode = 1;
});
