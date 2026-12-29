"use strict";
// Pure DOM fixtures. No browser, network, Docker or model usage.
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const read = file => fs.readFileSync(path.join(__dirname,file),"utf8");
const app = "http://127.0.0.1:39830";
const picker = "http://127.0.0.1:39831";
// The page has its own number and must agree with the server.
const version = Number(/^DIALOG = (\d+)$/m.exec(read("controls.py"))[1]);

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.style = {};
    this.dataset = {};
    this.value = "";
  }
  setAttribute(name,val) { this[name]=val; }
  append(...x) { this.children.push(...x); }
  replaceChildren(...x) { this.children=x; }
  focus() {}
  showModal() { this.open=true; }
  close() { this.open=false; this.onclose?.(); }
  remove() { this.removed=true; }
}
const createElement = tag => new Element(tag);
async function test() {
  const html = read("picker.html");
  const elements = new Map(Array.from(html.matchAll(/<(\w+)[^>]*?\sid="([^"]+)"/g),
    ([,tag,id]) => [id,createElement(tag)]));
  const tabs = Array.from(html.matchAll(/data-filter="(\w+)"/g),
    ([,filter]) => ({dataset:{filter},setAttribute(){}}));
  const storage = new Map();
  const calls = [], progress = [], lost = new Set();
  let operation = null, record = 0;
  const course = [];
  let preview = "mine";  // each one has its own ID
  let job = {}, fallback = {}, cleanup = [], quitCleanup = {};
  let quitPlan = {items:[]};
  let dest, quitSuccess = false, closes = 0;
  let clock = 0, tick;   // the time of the page and what it does every second
  const context = {
    setTimeout, URLSearchParams, performance:{now:()=>clock}, history:{replaceState(){}},location:{hash:"#launch=sample",replace:url=>dest=url},
    localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
    document:{getElementById:id=>elements.get(id),createElement,
      createElementNS:(_,tag)=>createElement(tag),querySelectorAll:()=>tabs},
    fetch:async (url,params) => {
      const body = JSON.parse(params.body);
      // Apart from the other calls, because it runs next to them.
      if (url === "/progress") {
        progress.push(body);
        if (course.length) operation = course.shift();
        return {ok:true,status:200,json:async()=>({version:++record,operation,cleanup})};
      }
      calls.push({url,body});
      if ((body.confirm || url === "/recovery") && lost.has(url)) throw new TypeError("network");
      assert.equal(params.credentials,"same-origin");
      if (url !== "/launch") assert.equal(params.headers["X-Boxa"],storage.get("boxa.lab.session") || "t3-browser");
      return {ok:true,status:200,json:async()=>url==="/launch"?{session:"session",url:app+"/pair#token=sample"}:
        url==="/recovery"?{version:++record,operation,cleanup}:
        url==="/quit"?(body.confirm?{closed:quitSuccess,...(quitCleanup.cleanup ? quitCleanup : {windowTag:"f".repeat(32)})}:{confirm:"quit-once",dialog:99,operation:"my-quit",...quitPlan}):
        url==="/worktrees"?{items:[
          {main:true,branch:"main",state:"clean"},
          {main:false,path:"junk/wt",branch:"feat/<test>",state:"dirty",ignored:true,kib:14336}
        ],more:0}:url==="/projects"?{docker:true,projects:[
          {name:"signage",path:"/test/signage",id:"a",running:true,added:true,wezterm:true,compose:"compose.yaml",stack:"on"},
          {name:"futureplayer",path:"/test/futureplayer",id:"b",running:false,added:false,compose:"docker/compose.yml"}
        ],unmanaged:0,operation,cleanup}:url==="/control" && !body.confirm && !["start","up","wezterm"].includes(body.action)?
        {confirm:"ticket",dialog:99,operation:preview,...fallback,items:[{name:"signage",path:"/test/signage",working:true,...job,
          container:"c".repeat(64),started:"2026-12-29T08:00:00.123456789Z"}]}:
        {environment:"env",thread:"thread",stopped:1}};
    }
  };
  context.window = {setInterval:(run,ms)=>{ if (ms === 1000) tick = run; }};
  context.window.parent = context.window;
  await vm.runInNewContext(read("picker.js"),{...context});
  assert.equal(dest,app+"/pair#token=sample");
  assert.ok(!JSON.stringify([...storage]).includes("sample"));
  let message;
  context.window.parent = {postMessage:(data,origin)=>{assert.equal(origin,app);message=data;}};
  context.location.hash = "";
  await vm.runInNewContext(read("picker.js"),{...context});
  const rows=elements.get("list"), query=elements.get("query");
  assert.ok(elements.get("picker").open);
  assert.equal(rows.children.length,2);
  storage.delete("boxa.lab.session");
  await elements.get("reload").onclick();
  assert.equal(rows.children.length,2);
  storage.set("boxa.lab.session","updated");
  const tree = root => [root,...root.children.flatMap(tree)];
  const button = label => tree(rows).find(x=>x.tag==="button" && x.textContent===label);
  rows.children[0].children[1].onclick();
  assert.ok(button("Restartovat") && button("Zastavit Boxu"));
  assert.equal(calls.some(c=>c.url==="/worktrees"),false);
  await button("WezTerm").onclick();
  assert.deepEqual(calls.at(-2),{url:"/control",body:{action:"wezterm",id:"a"}});
  assert.equal(message,undefined,"opening a terminal must leave the thread in place");
  await button("Zobrazit").onclick();
  assert.deepEqual(calls.at(-1),{url:"/worktrees",body:{id:"a"}});
  const texts = ()=>tree(rows).map(x=>x.textContent);
  assert.ok(texts().includes("feat/<test>"));
  assert.ok(texts().includes("Změny · Ignorované soubory"));
  assert.ok(texts().includes("junk/wt · 14 MiB"));
  assert.ok(button("Obnovit"));
  const toggle=tree(rows).find(x=>x.type==="checkbox");
  toggle.checked=true;
  await toggle.onchange();
  assert.deepEqual(calls.at(-2),{url:"/auto",body:{id:"a",enabled:true}});
  await button("Up").onclick();
  assert.deepEqual(calls.at(-2),{url:"/control",body:{action:"up",id:"a"}});
  const confirm = async (target,answer) => {
    const request = target.onclick();
    await new Promise(resolve=>setImmediate(resolve));
    assert.ok(elements.get("confirm").open);
    assert.match(elements.get("targets").children[0].children.at(-1).textContent,/úloha/);
    elements.get(answer).onclick();
    await request;
  };
  await confirm(button("Stop"),"accept");
  assert.deepEqual(calls.at(-2).body,{action:"stackStop",id:"a",confirm:"ticket"});
  await confirm(button("Restartovat"),"accept");
  assert.deepEqual(calls.at(-2).body,{action:"restart",id:"a",confirm:"ticket",dialog:version});
  await confirm(button("Zastavit Boxu"),"cancel");
  assert.deepEqual(calls.at(-2).body,{action:"stop",id:"a"});
  await confirm(elements.get("stopAll"),"accept");
  assert.deepEqual(calls.at(-2).body,{action:"stopAll",confirm:"ticket",dialog:version});
  const shown = tree(elements.get("targets")).map(x=>x.textContent);
  assert.ok(shown.includes("Kontejner "+"c".repeat(64)) && shown.includes("Spuštěno 2026-12-29T08:00:00.123456789Z"));
  // Only a live Job and an unknown state are named, in the same dialog.
  for (const [state,text] of [[{},null],[{job:false},null],
    [{job:true},"V Boxě běží Boxa Job. Zastavením skončí i jeho práce."],
    [{job:null},"Stav Boxa Jobs nelze ověřit. Boxa se zastaví, jen když kontrola po potvrzení žádný Job nenajde."]]) {
    job = state;
    const request = button("Zastavit Boxu").onclick();
    await new Promise(resolve=>setImmediate(resolve));
    assert.deepEqual(tree(elements.get("targets")).map(x=>x.textContent).filter(x=>/Job/.test(x)),text ? [text] : []);
    elements.get("cancel").onclick();
    await request;
  }
  // The consent to a stop by force names the uncertainty, a restart above has none.
  assert.ok(!/nouzově/.test(elements.get("impact").textContent));
  fallback = {fallback:120};
  job = {job:null};
  const asking = button("Zastavit Boxu").onclick();
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(elements.get("impact").textContent,/odpočet 120 s.*nouzově.*Job.*Rozepsaná data/);
  assert.match(tree(elements.get("targets")).map(x=>x.textContent).join(),/Potvrzením souhlasíš.*případný Job skončí/);
  assert.equal(elements.get("accept").textContent,"Zastavit i bez ověření Jobů");
  elements.get("cancel").onclick();
  await asking;
  job = {};
  // The confirmation has the seconds only from the dialog that showed them.
  for (const seconds of [120,60]) {
    fallback = {fallback:seconds};
    for (const [target,sent] of [[()=>button("Zastavit Boxu"),{action:"stop",id:"a"}],[()=>elements.get("stopAll"),{action:"stopAll"}]]) {
      await confirm(target(),"accept");
      assert.ok(elements.get("impact").textContent.includes("odpočet "+seconds+" s"));
      assert.deepEqual(calls.at(-3).body,sent);
      assert.deepEqual(calls.at(-2).body,{...sent,confirm:"ticket",dialog:version,fallback:seconds});
    }
    for (const [label,sent] of [["Restartovat",{action:"restart",id:"a",confirm:"ticket",dialog:version}],
      ["Stop",{action:"stackStop",id:"a",confirm:"ticket"}]]) {
      await confirm(button(label),"accept");
      assert.ok(!/nouzově/.test(elements.get("impact").textContent));
      assert.deepEqual(calls.at(-2).body,sent);
    }
  }
  fallback = {};
  // A lost answer: follow the record and never send the stop again.
  const trouble = {name:"signage",container:"c".repeat(64),state:"unverified",text:"Neověřeno.",long:"",
    check:"docker inspect c",seconds:481};
  lost.add("/control");
  // The last operation belongs to another window, or there is none.
  for (const foreign of [{id:"other",action:"stop",done:true,ok:true,note:"",rows:[]}, null]) {
    operation = foreign;
    const before = calls.length;
    await confirm(button("Restartovat"),"accept");
    assert.match(elements.get("notice").textContent,/není jistý/);
    assert.equal(calls.slice(before).filter(c=>c.body.confirm).length,1,"never sent again");
  }
  // Its own one counts only when the whole action is over.
  const mine = {id:"mine",action:"restart",done:false,ok:false,note:"",rows:[{...trouble,state:"stopped",check:""}]};
  course.push(mine,mine,{...mine,done:true,ok:true});
  await confirm(button("Restartovat"),"accept");
  assert.equal(course.length,0);
  assert.match(elements.get("notice").textContent,/je dokončená/);
  preview = "next";
  operation = {id:"next",action:"stop",done:true,ok:false,note:"Traefik možná běží.",rows:[trouble]};
  const asked = progress.length, sent = calls.length;
  await confirm(button("Zastavit Boxu"),"accept");
  assert.deepEqual(calls.slice(sent).map(c=>[c.url,!!c.body.confirm]),
    [["/control",false],["/control",true],["/projects",false]]);
  assert.ok(progress.length > asked);
  assert.match(elements.get("notice").textContent,/skončila s problémem/);
  lost.clear();
  // The result has its own place. A refresh of the list keeps it.
  await elements.get("reload").onclick();
  const panel = elements.get("operation"), said = ()=>tree(panel).map(x=>x.textContent);
  assert.equal(panel.hidden,false);
  assert.ok(said().includes("docker inspect c") && said().includes("Traefik možná běží.") && said().includes("Neověřeno. 481 s"));
  panel.children.at(-1).onclick();
  assert.equal(panel.hidden,true);
  await elements.get("reload").onclick();
  assert.equal(panel.hidden,true);
  operation = {...operation,id:"third",done:false,rows:[{...trouble,state:"working",check:"",long:"Může trvat až 700 s."}]};
  await elements.get("reload").onclick();
  assert.ok(said().includes(" Může trvat až 700 s."));
  operation = {...operation,done:true,ok:true,note:""};
  await elements.get("reload").onclick();
  assert.equal(panel.hidden,true);
  // A stalled stop, as every tab gets it from the record of the server.
  const waiting = {window:"a".repeat(16),stage:"Příprava zastavení",reason:"Boxa neodpovídá.",next:"Počkej.",
    risk:"Data se můžou ztratit.",left:90,looking:false,looks:1};
  const line = values => ({...trouble,state:"working",check:"",seconds:null,warnings:[],recovery:null,sent:false,...values});
  const stuck = left => ({id:"stuck",action:"stopAll",done:false,ok:false,note:"",cancel:true,rows:[
    line({recovery:{...waiting,left}}), line({name:"other",sent:true})]});
  const press = label => tree(panel).find(x=>x.tag==="button" && x.textContent===label);
  operation = stuck(90);
  await elements.get("reload").onclick();
  for (const text of ["Příprava zastavení · Boxa neodpovídá.","Počkej.","Data se můžou ztratit.",
    "Bez tvé volby se Boxa zastaví nouzově za 90 s.",
    "Zrušení ještě zabrání zastavení · signage. Už odeslané zastavení nevezme zpět · other."])
    assert.ok(said().includes(text),text);
  const same = press("Zastavit nouzově teď");
  operation = stuck(60);
  await elements.get("reload").onclick();
  assert.ok(said().includes("Bez tvé volby se Boxa zastaví nouzově za 60 s."));
  assert.equal(press("Zastavit nouzově teď"),same,"a new second must not take the button away");
  for (const [label,body] of [["Znovu ověřit",{operation:"stuck",window:waiting.window,choice:"check"}],
    ["Zastavit nouzově teď",{operation:"stuck",window:waiting.window,choice:"now"}],
    ["Zrušit vypnutí",{operation:"stuck",choice:"cancel"}]]) {
    const before = calls.length;
    const first = press(label), pressed = first.onclick();
    assert.equal(first.disabled,true);
    await first.onclick();   // a double click
    await pressed;
    assert.deepEqual(calls.slice(before).filter(c=>c.url==="/recovery"),[{url:"/recovery",body}]);
  }
  lost.add("/recovery");
  const before = calls.length;
  await press("Zastavit nouzově teď").onclick();
  assert.equal(calls.slice(before).filter(c=>c.url==="/recovery").length,1,"a lost choice is not sent again");
  assert.match(elements.get("notice").textContent,/Volba možná platí/);
  lost.clear();
  // The clock runs only for a row that still waits. An answer of an older server can
  // have a window after the end, and also while another Project is still working.
  const clocks = ()=>said().filter(x=>/ nouzově za /.test(x));
  const cancelled = line({state:"cancelled",text:"Boxa běží dál.",recovery:{...waiting,left:118}});
  const notice = [{name:"signage",id:"d".repeat(16),kinds:["firewall-rule"]}];
  for (const over of [{...stuck(118),done:true,cancel:false,rows:[cancelled]},
    {...stuck(118),cancel:false,rows:[cancelled,line({name:"other",sent:true})]},
    {...stuck(118),done:true,cancel:false}]) {
    operation = stuck(60);
    await elements.get("reload").onclick();
    clock += 3000;
    tick();
    assert.deepEqual(clocks(),["Bez tvé volby se Boxa zastaví nouzově za 57 s."]);
    assert.ok(press("Znovu ověřit") && press("Zastavit nouzově teď"));
    const old = tree(panel).find(x=>x.className==="countdown");
    operation = over;
    cleanup = notice;
    for (let look = 0; look < 2; look++) {   // the second answer is the same one
      await elements.get("reload").onclick();
      const before = old.textContent;
      clock += 3000;
      tick();
      assert.deepEqual(clocks(),[]);
      assert.equal(old.textContent,before,"the old clock has stopped");
      assert.ok(!press("Znovu ověřit") && !press("Zastavit nouzově teď") && press("Beru na vědomí"));
      assert.equal(!!press("Skrýt"),over.done);
      assert.ok(said().includes(over.rows[0].text));
    }
    cleanup = [];
  }
  // Nothing safe can be done, so there is no countdown and no button for it.
  operation = {...stuck(null),id:"blocked"};
  operation.rows[0].recovery.risk = "";
  await elements.get("reload").onclick();
  assert.ok(press("Znovu ověřit") && press("Zrušit vypnutí") && !press("Zastavit nouzově teď"));
  assert.ok(!said().some(x=>/ nouzově za /.test(x)));
  // An open access outlives the operation that left it.
  operation = null;
  cleanup = [{name:"signage",id:"d".repeat(16),kinds:["firewall-rule","files"]}];
  await elements.get("reload").onclick();
  assert.equal(panel.hidden,false);
  assert.ok(said().includes("signage · Po Agent-browseru zůstává pravidlo firewallu, staré soubory a logy."));
  assert.ok(said().includes("boxa agent-browser stop signage"));
  const known = press("Beru na vědomí");
  cleanup = [];
  await known.onclick();
  assert.deepEqual(calls.at(-1),{url:"/recovery",body:{choice:"acknowledge",cleanup:"d".repeat(16)}});
  assert.equal(panel.hidden,true);
  rows.children[1].children[1].onclick();
  assert.ok(!button("Zobrazit") && !button("Obnovit") && !texts().includes("feat/<test>"));
  assert.ok(!button("WezTerm"));
  await button("Spustit Boxu").onclick();
  assert.deepEqual(calls.at(-2).body,{action:"start",id:"b"});
  assert.equal(message,undefined,"controls must not switch threads");
  tabs.find(t=>t.dataset.filter==="added").onclick();
  assert.equal(rows.children.length,1);
  tabs.find(t=>t.dataset.filter==="all").onclick();
  query.value="FUTURE";
  query.oninput();
  assert.equal(rows.children.length,1);
  const row=rows.children[0].children[0];
  assert.equal(row.children.at(-1).textContent,"Přidat");
  await row.onclick();
  assert.deepEqual(calls.at(-1),{url:"/open",body:{id:"b"}});
  assert.equal(message.thread,"thread");

  const threadMessage = message;
  await vm.runInNewContext(read("picker.js"),{...context});
  async function quit(answer,text=/Žádné Boxy/) {
    const clicked=elements.get("quit").onclick();
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(elements.get("confirm").open,true);
    assert.match(elements.get("impact").textContent,text);
    elements.get(answer).onclick();
    await clicked;
  }
  await quit("cancel");
  assert.equal(calls.filter(c=>c.url==="/quit").length,1);
  await quit("accept");
  assert.notEqual(message.type,"quit","a failed stop must not close the app");
  assert.deepEqual(calls.findLast(c=>c.url==="/quit").body,{confirm:"quit-once",dialog:version});
  quitPlan = {fallback:120,items:[{name:"signage",path:"/test/signage",working:false,job:false}]};
  await quit("accept",/odpočet 120 s.*nouzově/);
  assert.deepEqual(calls.findLast(c=>c.url==="/quit").body,{confirm:"quit-once",dialog:version,fallback:120});
  quitPlan = {items:[]};
  lost.add("/quit");
  operation = {id:"other",action:"quit",done:true,ok:true,note:"",rows:[]};
  await quit("accept");
  assert.match(elements.get("notice").textContent,/není jistý/);
  assert.notEqual(message.type,"quit");
  lost.clear();
  operation = null;
  quitSuccess=true;
  // The Lab ended, but an access is still open: the window says so and stays.
  quitCleanup = {cleanup:[{name:"signage",id:"d".repeat(16),kinds:["display-grant"]}]};
  await quit("accept");
  assert.notEqual(message.type,"quit");
  assert.ok(said().includes("signage · Po Agent-browseru zůstává přístup k obrazovce."));
  panel.children.at(-1).onclick();
  assert.equal(message.type,"quit");
  message = threadMessage;
  quitCleanup = {};
  await vm.runInNewContext(read("picker.js"),{...context});
  await quit("accept");
  assert.deepEqual(calls.at(-1),{url:"/quit",body:{confirm:"quit-once",dialog:version}});
  assert.equal(message.type,"quit");
  const handlers = {};
  const body = new Element("body");
  const shell = {body, createElement, querySelectorAll:()=>[sidebar]};
  const area={parentElement:{querySelector:()=>area.button},before:button=>area.button=button};
  const sidebar={closest:()=>({parentElement:area})};
  const location={origin:app,pathname:"/",assign:url=>dest=url};
  vm.runInNewContext(read("boxa-lab.js"),{
    location, window:{close(){ closes++; },setTimeout(){},addEventListener:(name,fn)=>handlers[name]=fn,removeEventListener(){}},
    MutationObserver: class {observe() {}}, document:shell
  });
  area.button.onclick();
  const dialog=body.children[0], frame=dialog.children[0];
  assert.equal(frame.src,picker+"/");
  frame.contentWindow={};
  handlers.message({origin:app,source:frame.contentWindow,data:message});
  handlers.message({origin:picker,source:{},data:message});
  assert.ok(dialog.open);
  assert.equal(closes,0);
  handlers.message({origin:picker,source:frame.contentWindow,data:message});
  assert.equal(closes,1);
  assert.equal(shell.title,"Boxa T3 "+"f".repeat(32));
  handlers.message({origin:picker,source:frame.contentWindow,data:threadMessage});
  assert.ok(dialog.removed);
  assert.equal(dest, "/env/thread");
  console.log("Launch, catalog, sidebar, controls, confirmation, cancel, session and origin checks OK");
}
test().catch(error=>{console.error(error);process.exitCode=1;});
