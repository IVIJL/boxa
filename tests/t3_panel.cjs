// Run the picker functions against a tiny in-memory DOM fixture, without a browser.
const vm=require("vm"),fs=require("fs"),assert=require("node:assert/strict")
const src=fs.readFileSync(__dirname+"/../scripts/t3-web/panel.js","utf8")
const html=fs.readFileSync(__dirname+"/../scripts/t3-web/index.html","utf8")
const idmap=new Map()
class Element{
  constructor(tag){ this.tag=tag;this.children=[];this.value='';this.dataset={} }
  setAttribute(name,val){this[name]=val}
  append(...x){this.children.push(...x)}
  replaceChildren(...x){this.children=x}
  addEventListener(){}
  focus(){}
  showModal(){this.open=true}
  close(){this.open=false}
}
for(const [,tag,id] of html.matchAll(/<(\w+)[^>]*?\sid="([^"]+)"/g))idmap.set(id,new Element(tag))
const document={getElementById:id=>idmap.get(id),createElement:t=>new Element(t),createElementNS:(_,t)=>new Element(t),querySelectorAll:()=>[]}
const store=new Map()
const callLog=[]
const context={URL,URLSearchParams,document,localStorage:{getItem:key=>store.get(key),setItem:(k,v)=>store.set(k,v)},location:{hash:"#launch=sample"},history:{replaceState(){}},fetch:async(url,params)=>{
  const body=JSON.parse(params.body)
  callLog.push({url,body})
  if(url==="/versions")return {ok:true,status:200,json:async()=>({
    count:2, codex:{current:"0.162.1",latest:"0.178.0"},claude:{current:"2.1.346"},
    t3:{current:"0.1.16",latest:"0.1.17"}
  })}
  if(url==="/maintain")return {ok:true,status:200,json:async()=>({
    current:body.action==="update"?"0.178.0":null,
    projects:[{name:"a",version:"0.178.0",models:["gpt-6.3-astra"]},{name:"b",error:true}]
  })}
  const response = url==="/launch"?{session:"test"}:url==="/projects"?{docker:true,projects:[
    {name:'aaa-test',id:'A',path:'/test/aaa-test',running:true},
    {name:'bbb-test',id:'B',path:'/test/bbb-test',running:false}
  ]}: {environment:body.id,address:'http://127.0.0.1:19000',name:'test',...(body.known?{thread:'mcp:test'}:{pairing:"sample-token"})}
  return {ok:true,status:200,json:async()=>response}
}}
;(async()=>{
  vm.createContext(context)
  await vm.runInContext(src,context)
  const frame=idmap.get('client'), picker=idmap.get('picker'),list=idmap.get('list')
  assert.equal(picker.open,true)
  assert.equal(list.children.length,2)
  assert.equal(callLog.length,2)
  await list.children[0].children[0].onclick()
  assert.equal(picker.open,false)
  assert.equal(new URL(frame.src).pathname,'/pair')
  assert.equal(new URL(frame.src).searchParams.get('host'),'http://127.0.0.1:19000')
  assert.ok(!JSON.stringify([...store]).includes('sample-token'))
  await idmap.get('choose').onclick()
  idmap.get('query').value='bbb'
  idmap.get('query').oninput()
  assert.equal(list.children.length,1)
  await list.children[0].children[0].onclick()
  assert.equal(callLog.at(-1).body.id,'B')
  await idmap.get('choose').onclick()
  idmap.get('query').value='aaa'
  idmap.get('query').oninput()
  await list.children[0].children[0].onclick()
  assert.equal(frame.src,'http://127.0.0.1:39731/threads/A/mcp%3Atest')
  assert.equal(frame,idmap.get('client'))
  await idmap.get('choose').onclick()
  await list.children[0].children[1].onclick()
  assert.equal(new URL(frame.src).pathname,'/pair')
  console.log('Picker passed: launch, results, filter, two selections, reuse same frame, repeat and re-pair.')
  const before=frame.src
  await idmap.get('updates').onclick()
  const buttons=n=>idmap.get("versions").children[n].children[1].children
  assert.equal(buttons(2).length,0,"T3 update blocked while a project is running")
  buttons(1)[1].onclick()
  assert.match(idmap.get("question").textContent,/claude update.*WSL/)
  idmap.get("decline").onclick()
  assert.equal(callLog.at(-1).url,"/versions","cancel leaves host intact")
  await buttons(0)[0].onclick()
  assert.deepEqual(callLog.at(-1).body,{tool:"codex",action:"refresh"})
  assert.equal(idmap.get("results").children[0].children[1].textContent,"gpt-6.3-astra")
  assert.equal(idmap.get("results").children[1].className,"error")
  buttons(0)[1].onclick()
  assert.equal(idmap.get("confirmation").hidden,false)
  assert.equal(callLog.at(-1).body.action,"refresh")
  await idmap.get("proceed").onclick()
  assert.deepEqual(callLog.at(-1).body,{tool:"codex",action:"update",version:"0.178.0"})
  assert.equal(buttons(0).length,1,"current Codex can refresh without reinstall")
  assert.equal(frame.src,before)
  console.log("Updates passed: version gating, confirmation, cancel, refresh, models, partial failure and same T3 frame.")
})().catch(err=>{console.error(err);process.exitCode=1})
