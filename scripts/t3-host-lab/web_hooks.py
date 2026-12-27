"""Version-locked hooks in Lab's private copy of the web client."""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHAT = "assets/ChatView-C7QGXF8Z.js"
TERMINAL_MODULE = "assets/PierreEntryIcon-DWjsIoyw.js"
TERMINAL_SHA = "7280dd558f3f53bfb7db113e6c8d9a465fa72607ea9eb56f34453215206a4032"
CHAT_SHA = "18134442ae2fe7a85bb198f8ea551ef8c585855c4947f87388fe001a596a278a"
HEAD = b'<script type="module" crossorigin src="/assets/index-DUCFexyl.js"></script>'
PROVIDERS = "ls=Se((ss===void 0?void 0:ne.get(ss))??J$,cs)"
BANNER = "fd=S5(ec,dd)?ec:null"
NOTICE = "p=(0,$.jsx)(y5,{environmentId:e.environmentId,status:n,onDismiss:f,onOpenProviderSetup:i})"
SEND = "k.current=!0;let jn=q.current,Mn=++jn;q.current=jn;let Pn=Mn,Fn=En();"
# Delay computing the displayed and dispatched mode until T3 has resolved
# the effective instance (including a locked provider or a model switch).
MODE = "Fi=Ft??(qr?Xr?.runtimeMode:void 0)??Pi,"
SELECTED = "Qs=Ys?.instanceId??null,ec=Ys?.snapshot??null,"

# Only decorate the usage snapshot passed to ThreadDetailsContext. Retain
# the native compaction tick and the provider's actual window in the tooltip.
# il is the selected context snapshot and tt its live provider metrics. The
# compiled panel is memoized by il alone, so the decorated snapshot replaces
# it in that check too. Otherwise a changed cache lifetime would stay hidden.
USAGE = "il=Y1(rt,tt,et),"
CONTEXT = "contextWindow:il},taskList:D0"
CACHE_ROW = "M=t[39];let N;return t[40]!==v||t[41]!==M"
TONE = "i===null?null:i>=90?`error`:i>=80?`warning`:null"
TOOLTIP = "{used:i}),E;t[4]===T?"
BAR = "i===`warning`?`bg-warning`:_?`bg-muted-foreground`"
VALUE = "i===`warning`?`text-warning-foreground`:r===null?`text-muted-foreground`"

# Pinned ChatView right beside its native editor shortcut. Hu is the background
# flag, m embedded, b terminal:operate and x the client draft ID. The drawer
# launch occurs only after T3 has checked permissions and found no reusable
# shell. nT receives the thread ref as e.
TERMINAL_VIEW = "Qd({enabled:Xu&&!Hu,environmentId:Ku,keybindings:Vu,availableEditors:qu,openInCwd:cs});"
TERMINAL_NEW = "s.launchTerminal({place:t=>o(e,t,{open:!0})})?.result,y2(e)"
# Qw builds the script runner outside the component. e() checks permissions,
# n is the Project, t the thread ID, f the thread ref, _ reports a thread error,
# b is the script and k.value the acknowledged terminal D.
SCRIPT = "return async(b,x)=>{if(!e()||!t||!n||!r)return;x?.rememberAsLastInvoked"
SCRIPT_WRITE = "let A=await m.writeToTerminal(D,"

# T3 v0.1.18 useComposerSend. The React compiler moved onSend to KT, whose
# arguments are positional and whose result zT caches. boxaAuto is therefore
# both a new last argument and a new cache key, in the one added slot.
SEND_CACHE = "function zT(e){let t=(0,Q.c)(155),"
SEND_ARGS = "ke,Ae,je,Me,Ne,Pe,Fe,Ie,Le,Re,ze,Be,He,Ue,We,Ke,qe,Je,Ye,Xe,Ze,Qe,et){return async(tt,nt,rt,at,ot)=>{"
SEND_KEY = "t[114]!==tt?(nt=KT(k,P,"
SEND_CALL = "Me,Ze,he,Le,be),t[27]=we,"

# In KT k is its own send-in-flight ref. Lt is the chosen model, G the resolved
# Project, h the thread (also for drafts), m the environment, E the scoped
# thread key, Ae the mode and xt the models of a multiple send. ot is a
# detached send. An checks for edits/uploads and dt verifies the route.
# The gate runs before clearing a draft, declining approvals or dispatch.
GATE = r"""
k.current=!0;
if(!globalThis.boxaLab || globalThis.boxaLab.unsafeMode(
    Lt.instanceId,Ae,xt,boxaAuto,E,m,G?.id,h?.projectId)){
  k.current=!1;
  I(Zt,xt!==null ? "Pro více agentů vyber Supervised." :
    "Zkontroluj oprávnění. Pro HOST vyber Supervised nebo znovu ručně zvol Auto.");
  return;
}
const boxaDefaultHost=Ae==="auto" && boxaAuto?.automatic && /^(codex|claudeAgent)-host$/.test(Lt.instanceId);
if(xt===null && (boxaDefaultHost || /^(codex|claudeAgent)-p[a-f0-9]{20}$/.test(Lt.instanceId))){
  try {
    if(!dt()) throw Error("Vlákno se změnilo. Zpráva nebyla odeslána.");
    if(boxaDefaultHost) await globalThis.boxaLab.checkHostDefault(m,G.id);
    else await globalThis.boxaLab.beforeSend(m,G.id,h.projectId,Lt.instanceId,Lt.model);
    const selection=d.current?.getSendContext()?.selectedModelSelection;
    if(!dt() || An() || !K(m,"orchestration:operate") ||
       (boxaDefaultHost && globalThis.boxaLab.unsafeMode(Lt.instanceId,Ae,xt,boxaAuto,E,m,G?.id,h?.projectId)) ||
       (!ot && (selection?.instanceId!==Lt.instanceId || selection?.model!==Lt.model))){
      throw Error("Vlákno, agent nebo zpráva se změnily. Zkontroluj zprávu a odešli ji znovu.");
    }
  } catch(boxaError) {
    k.current=!1;
    I(Zt,boxaError?.message || "Boxa není připravena. Zpráva nebyla odeslána.");
    return;
  }
}
""" + SEND[len("k.current=!0;"):]


def asset(stem, data):
    return "assets/boxa-" + stem + "-" + hashlib.sha256(data).hexdigest()[:16] + ".js"


def build(client, html, preferences=None):
    data = (client / CHAT).read_bytes()
    if hashlib.sha256(data).hexdigest() != CHAT_SHA or html.count(HEAD) != 1:
        raise RuntimeError("Unknown T3 Lab frontend. Review the send hook before upgrading.")
    if hashlib.sha256((client / TERMINAL_MODULE).read_bytes()).hexdigest() != TERMINAL_SHA:
        raise RuntimeError("Unknown T3 Lab terminal API. Review the terminal hook before upgrading.")
    text = data.decode()
    if (text.count(MODE) != 1 or text.count(SELECTED) != 1
            or text.index(MODE) >= text.index(SELECTED)
            or re.search(r"\bFi\b",text.split(MODE)[1].split(SELECTED)[0])):
        raise RuntimeError("Review the T3 permission selection order.")
    patches = {
        USAGE: USAGE + "boxaUsage=Z.useMemo(()=>globalThis.boxaLab?.displayContext(Qs,il,tt)??il,[Qs,il,tt]),",
        "n[808]!==il||": "n[808]!==boxaUsage||",
        "n[808]=il,": "n[808]=boxaUsage,",
        CONTEXT: "contextWindow:boxaUsage},taskList:D0",
        CACHE_ROW: 'M=t[39];if(n.boxaCache&&globalThis.boxaLab?.CacheStatus)'
                   'M=(0,$.jsxs)($.Fragment,{children:[M,(0,$.jsx)(globalThis.boxaLab.CacheStatus,'
                   '{React:Z,jsx:$.jsx,cache:n.boxaCache})]});let N;return t[40]!==v||t[41]!==M',
        'let S=' + TONE + ',C=r===null?g:': 'let S=n.boxaTone??(' + TONE + '),C=r===null?g:',
        TOOLTIP: '{used:i}),E;if(n.boxaTone&&n.boxaWindow!==r)T+=" · stupnice Boxy"'
                 '+(n.boxaWindow?" · okno modelu "+GP(n.boxaWindow,h):"");t[4]===T?',
        BAR: 'i===`boxaGreen`?`bg-emerald-500`:' + BAR,
        VALUE: 'i===`boxaGreen`?`text-success-foreground`:' + VALUE,
        MODE: "",
        # Keep the HOST choice in page memory. T is the environment-scoped
        # thread key. Both the header and the composer use the D_ callback.
        SELECTED: SELECTED + "boxaChoice=globalThis.boxaLab?.useHostChoice("
                  "Z,ss,ro?.id,T,Qs,xr,ec?.supportedRuntimeModes),"
                  "Fi=globalThis.boxaLab?.mode(ss,ro?.id,Qs,xr,Ft,"
                  "qr?Xr?.runtimeMode:void 0,Pi,boxaChoice?.auto)??'approval-required',",
        "handleRuntimeModeChangeStable:D_,": "handleRuntimeModeChangeStable:boxaNativeMode,",
        "scheduleComposerFocus:ef}),P_=A_,":
            # As in Q9, cancel a held send and refocus on a permission change.
            # Do not persist the host choice through T3's shared draft setter.
            "scheduleComposerFocus:ef}),D_=Z.useCallback(next=>{"
            "if(!boxaChoice?.choose)return boxaNativeMode(next);"
            "if(next!==Fi){hl(sg);boxaChoice.choose(next);ef()}"
            "},[boxaChoice?.choose,boxaNativeMode,Fi,sg,ef]),P_=A_,",
        # Bind the send check to the current HOST choice or local default.
        # This prop stays inside useComposerSend and never goes over the wire.
        "phase:sc,runtimeMode:Fi,sendEnvMode:pm":
            "phase:sc,runtimeMode:Fi,boxaAuto:boxaChoice?.auto,sendEnvMode:pm",
        SEND_CACHE: SEND_CACHE.replace("155", "156"),
        SEND_KEY: "t[114]!==tt||t[155]!==e.boxaAuto?(t[155]=e.boxaAuto,nt=KT(k,P,",
        SEND_CALL: "Me,Ze,he,Le,be,e.boxaAuto),t[27]=we,",
        SEND_ARGS: SEND_ARGS.replace(",et){", ",et,boxaAuto){"),
        # T3 normally offers the union of provider modes for multi-model sends.
        "y3(pi?.snapshot.supportedRuntimeModes,h,U)":
            'h?.length?["approval-required"]:y3(pi?.snapshot.supportedRuntimeModes,h,U)',
        "y3(ec?.supportedRuntimeModes,xr,ls)":
            'xr?.length?["approval-required"]:y3(ec?.supportedRuntimeModes,xr,ls)',
        PROVIDERS: "ls=globalThis.boxaLab?.useProviders(Z,ss,ro?.id," + PROVIDERS[3:] + ")??" + PROVIDERS[3:],
        BANNER: "fd=ec?.boxaSleeping||S5(ec,dd)?ec:null",
        NOTICE: 'p=n?.boxaSleeping?(0,$.jsx)("div",{role:"status",style:{margin:"6px auto",'
                'padding:"5px 12px",fontSize:"12px",borderRadius:"8px",background:"#193e36",'
                'color:"#c8f4e3"},children:n.message}):' + NOTICE[2:],
        TERMINAL_VIEW: TERMINAL_VIEW + 'let boxaRefresh=Jo(Xl.refreshProviders,{reportFailure:!1});'
                       'globalThis.boxaLab?.useTerminal(Z,!m&&!Hu&&b&&Yu.mode==="local-exec"&&a===Ku,'
                       'Ku,ro?.id,Xr,x,boxaRefresh);',
        # The pinned As export is T3's terminal environment.
        'zx as D4}from"./PierreEntryIcon-DWjsIoyw.js";':
            'zx as D4,As as boxaTerminal}from"./PierreEntryIcon-DWjsIoyw.js";',
        # Zw uses the same script runner for Project scripts and chat arrows.
        # Keep T3's writer and its permissions. Only delay the chat action.
        SCRIPT:
            'return async(b,x)=>{if(!e()||!t||!n||!r)return;'
            'let boxaView=b.id==="chat-code-block"&&globalThis.boxaLab?.commandView(f,n.id);'
            'if(boxaView&&(!await globalThis.boxaLab.prepareCommand(boxaView)||!e()'
            '||globalThis.boxaLab.commandView(f,n.id)!==boxaView))return;'
            'x?.rememberAsLastInvoked',
        SCRIPT_WRITE:
            'if(boxaView&&(!await globalThis.boxaLab.waitForPrompt(boxaView,k.value,_l,boxaTerminal.observe)'
            '||!e()||globalThis.boxaLab.commandView(f,n.id)!==boxaView)){'
            '_(t,"Terminál není připravený nebo se změnil. Příkaz se neodeslal.");return}'
            + SCRIPT_WRITE,
        TERMINAL_NEW: 'if(!globalThis.boxaLab?.embeddedTerminal(e,()=>{' + TERMINAL_NEW
                      + '})){' + TERMINAL_NEW + '}',
        SEND: GATE,
    }
    for old, new in patches.items():
        if text.count(old) != 1:
            raise RuntimeError("T3 Lab hook no longer matches the release: " + old[:38])
        text = text.replace(old, new)
    chat = text.encode()
    wake = (HERE / "wake.js").read_bytes()
    if preferences is not None:
        public = {key: preferences[key] for key in ("boxaRuntimeMode", "showBranch",
                  "showUsageLimits", "showContextWindow", "showRemaining", "keepComposerContext",
                  "claudeContextDisplayLimit")}
        if preferences.get("offerHost") and preferences.get("hostComposerMode") == "auto":
            public["hostComposerMode"] = "auto"
        wake = wake.replace(b"/*LAB_DEFAULTS*/{}", json.dumps(public).encode())
    sidebar = (HERE / "boxa-lab.js").read_bytes()
    chat_file = asset("chat", chat)
    wake_file = asset("wake", wake)
    sidebar_file = asset("lab", sidebar)
    # Map the original absolute module URL before the first module is loaded.
    # This includes dynamic and relative imports, without stale cache entries.
    mapping = json.dumps({"imports": {"/" + CHAT: "/" + chat_file}})
    tags = (f'<script type="importmap">{mapping}</script>'
            f'<script src="/{wake_file}"></script>'
            f'<script defer src="/{sidebar_file}"></script>').encode()
    return [(wake_file, wake), (sidebar_file, sidebar), (chat_file, chat),
            ("index.html", html.replace(HEAD, tags + HEAD))]
