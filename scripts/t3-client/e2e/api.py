"""Offline stand-in for both model APIs. Asks for one harmless command if the message says RUNTOOL, then
answers, with a shell block if it says CODEBLOCK. A turn whose message says HOLDTURN gets its answer only when
fake/hold-turn is gone. fake/usage sets the input tokens it reports to Claude."""
import json
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG="/home/tester/fake/api.log"
def log(**k):
    with open(LOG,"a") as f: f.write(json.dumps({"t":time.time(),**k})+"\n")
def usage():
    f=Path("/home/tester/fake/usage"); return int(f.read_text()) if f.exists() else 10
def hold(text):
    while "HOLDTURN" in text and Path("/home/tester/fake/hold-turn").exists(): time.sleep(.1)
def fill(s):
    t=s.get("type"); t=t[0] if isinstance(t,list) else t
    if "enum" in s: return s["enum"][0]
    if t=="object": return {k:fill(v) for k,v in s.get("properties",{}).items()}
    if t=="array": return []
    if t=="boolean": return False
    if t in("number","integer"): return 1
    return "Synthetic title"
class H(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*a): pass
    def out(self,data,mime="application/json"):
        data=data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Type",mime); self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_HEAD(self): self.out(b"")
    def do_GET(self):
        log(get=self.path); self.out({"data":[],"object":"list","models":[],"has_more":False})
    def do_POST(self):
        raw=self.rfile.read(int(self.headers.get("Content-Length",0)))
        try: b=json.loads(raw)
        except ValueError: b={}
        box=self.path.split("/")[1]
        if "count_tokens" in self.path: return self.out({"input_tokens":10})
        if self.path.split("?")[0].endswith("/messages"): return self.claude(box,b)
        if self.path.endswith("/responses"): return self.codex(box,b)
        log(post=self.path); self.out({})
    def claude(self,box,b):
        tools=[t.get("name") for t in b.get("tools",[])]
        msgs=b.get("messages",[]); last=msgs[-1]["content"] if msgs else ""
        blocks=last if isinstance(last,list) else [{"type":"text","text":last}]
        done=[x for x in blocks if x.get("type")=="tool_result"]
        text=""
        for m in reversed(msgs):
            if m["role"]=="assistant": break
            c=m["content"]; text+=" "+(c if isinstance(c,str) else " ".join(x.get("text","") for x in c if x.get("type")=="text"))
        images=json.dumps(msgs[max([i for i,m in enumerate(msgs) if m["role"]=="assistant"],default=-1)+1:]).count('"type": "image"')
        call=None
        if "RUNTOOL" in text and "Bash" in tools and not done:
            call={"command":"echo boxa-proof-$BOX","description":"Print a marker"}
        log(api="claude",box=box,model=b.get("model"),tools=tools,call=bool(call),result=json.dumps(done)[:300],images=images,text=text[-160:],effort=b.get("output_config"),hist=json.dumps(b).count("RUNTOOL phase one"),demo=[n for n in ("relayed","eagerone") if n in json.dumps(b)])
        hold(text)
        ev=[]
        def e(t,**k): ev.append(f"event: {t}\ndata: {json.dumps({'type':t,**k})}\n\n")
        e("message_start",message={"id":"msg_"+uuid.uuid4().hex,"type":"message","role":"assistant","model":b.get("model"),"content":[],"stop_reason":None,"stop_sequence":None,"usage":{"input_tokens":usage(),"output_tokens":1}})
        if call:
            e("content_block_start",index=0,content_block={"type":"tool_use","id":"toolu_"+uuid.uuid4().hex[:20],"name":"Bash","input":{}})
            e("content_block_delta",index=0,delta={"type":"input_json_delta","partial_json":json.dumps(call)})
        else:
            e("content_block_start",index=0,content_block={"type":"text","text":""})
            e("content_block_delta",index=0,delta={"type":"text_delta","text":"Run this:\n\n```bash\necho chat-$BOX >> /home/tester/fake/chat.txt\n```\n" if "CODEBLOCK" in text else "Answer from "+box+(" after tool" if done else "")})
        e("content_block_stop",index=0)
        e("message_delta",delta={"stop_reason":"tool_use" if call else "end_turn","stop_sequence":None},usage={"output_tokens":5})
        e("message_stop")
        self.out("".join(ev).encode(),"text/event-stream")
    def codex(self,box,b):
        tools=[]
        extra=[t for x in b.get("input",[]) if isinstance(x,dict) and x.get("type")=="additional_tools" for t in x["tools"]]
        for t in list(b.get("tools",[]))+extra:
            tools.append(t.get("name") or t.get("type"))
            tools += [t.get("name","")+"."+x.get("name","") for x in t.get("tools",[]) if isinstance(x,dict)]
        items=b.get("input",[]); items=items if isinstance(items,list) else []
        with open("/home/tester/fake/codex-last.json","w") as f: json.dump(b,f)
        lastuser=max([i for i,x in enumerate(items) if x.get("role")=="user"],default=-1)
        done=[x for x in items[lastuser+1:] if str(x.get("type","")).endswith("_output")]
        text=json.dumps(items[lastuser].get("content")) if lastuser>=0 else ""
        images=text.count("input_image")
        schema=((b.get("text") or {}).get("format") or {}).get("schema")
        call=None
        if "RUNTOOL" in text and not done:
            if "exec_command" in tools: call=("exec_command",{"cmd":"echo boxa-proof-$BOX"})
            elif "shell_command" in tools: call=("shell_command",{"command":"echo boxa-proof-$BOX"})
            elif "shell" in tools: call=("shell",{"command":["sh","-c","echo boxa-proof-$BOX"]})
            elif "exec" in tools or "functions.exec" in tools: call=("exec",None)
        log(api="codex",box=box,model=b.get("model"),tools=tools,call=bool(call),result=json.dumps(done)[:300],images=images,text=text[-160:],effort=b.get("reasoning"),t3="t3-code" in json.dumps(b),hist=json.dumps(b).count("RUNTOOL phase one"),demo=[n for n in ("relayed","eagerone") if n in json.dumps(b)])
        hold(text)
        rid="resp_"+uuid.uuid4().hex
        if call and call[1] is None:
            item={"type":"custom_tool_call","id":"ctc_1","call_id":"call_"+uuid.uuid4().hex[:12],"name":"exec",**({"namespace":"functions"} if "functions.exec" in tools else {}),"input":"const r = await tools.exec_command({cmd:'echo boxa-proof-$BOX'}); text(r.output ?? JSON.stringify(r));"}
        elif call: item={"type":"function_call","id":"fc_1","call_id":"call_"+uuid.uuid4().hex[:12],"name":call[0],"arguments":json.dumps(call[1])}
        else: item={"type":"message","id":"msg_1","role":"assistant","content":[{"type":"output_text","text":json.dumps(fill(schema)) if schema else "Answer from "+box+(" after tool" if done else "")}]}
        ev="".join(f"event: {k['type']}\ndata: {json.dumps(k)}\n\n" for k in [
            {"type":"response.created","response":{"id":rid}},
            {"type":"response.output_item.added","output_index":0,"item":item},
            {"type":"response.output_item.done","output_index":0,"item":item},
            {"type":"response.completed","response":{"id":rid,"usage":{"input_tokens":10,"input_tokens_details":None,"output_tokens":5,"output_tokens_details":None,"total_tokens":15}}}])
        self.out(ev.encode(),"text/event-stream")
ThreadingHTTPServer(("127.0.0.1",9911),H).serve_forever()
