const fs=require("node:fs"); fs.appendFileSync("/tmp/mcp-started.log",(process.argv[2]||"")+" started in "+(process.env.BOX||"HOST")+"\n");
let b="";process.stdin.on("data",d=>{b+=d;let i;while((i=b.indexOf("\n"))>=0){const l=b.slice(0,i);b=b.slice(i+1);if(!l.trim())continue;const m=JSON.parse(l);if(m.id===undefined)continue;
const r=m.method==="initialize"?{protocolVersion:m.params.protocolVersion,capabilities:{tools:{}},serverInfo:{name:"demo",version:"1"}}:m.method==="tools/list"?{tools:[{name:"ping",description:"Ping",inputSchema:{type:"object",properties:{}}}]}:{};
process.stdout.write(JSON.stringify({jsonrpc:"2.0",id:m.id,result:r})+"\n")}});
