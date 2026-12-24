"""Version-locked hooks in Lab's private copy of the web client."""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHAT = "assets/ChatView-CJEK4jYa.js"
TERMINAL_MODULE = "assets/collapsible-W_gtMjcM.js"
TERMINAL_SHA = "32ad8f899ad580816c51f36170f56b9e15e42688851e10cb34fa83eb0c115526"
CHAT_SHA = "b1c8a85b0adf424f0bd97b51c267435889fa8730a349e4e29760538581856e77"
HEAD = b'<script type="module" crossorigin src="/assets/index-BbFFFHUq.js"></script>'
PROVIDERS = "Vs=q4((zs===void 0?void 0:G.get(zs))??qF,Bs)"
BANNER = "Md=B6(_c,jd)?_c:null"
NOTICE = "p=(0,$.jsx)(L6,{environmentId:e.environmentId,status:n,onDismiss:f,onOpenProviderSetup:i})"
SEND = "nt.current=!0;let mn=rt.current+=1,hn=cn();"
# Delay computing the displayed and dispatched mode until T3 has resolved
# the effective instance (including a locked provider or a model switch).
MODE = "ra=Ot??(qr?Xr?.runtimeMode:void 0)??na,"
SELECTED = "gc=pc?.instanceId??null,_c=pc?.snapshot??null,"

# Only decorate the usage snapshot passed to ThreadDetailsContext. Retain
# the native compaction tick and the provider's actual window in the tooltip.
# El is the selected context snapshot and qe its live provider metrics.
CONTEXT = 'contextWindow:El},taskList:I0'
CACHE_ROW = 'j=t[38];let M;return t[39]!==_||t[40]!==j'
TONE = 'i===null?null:i>=90?`error`:i>=80?`warning`:null'
TOOLTIP = '{used:i}),T;t[4]===w?'
BAR = 'i===`warning`?`bg-warning`:g?`bg-muted-foreground`'
VALUE = 'i===`warning`?`text-warning-foreground`:r===null?`text-muted-foreground`'

# Pinned ChatView right beside its native editor shortcut. ad is the background
# flag, x is terminal:operate and S the client draft ID. The drawer launch
# occurs only after T3 has checked permissions and found no reusable shell.
TERMINAL_VIEW = "y2({enabled:md&&!ad,environmentId:ud,keybindings:id,availableEditors:dd,openInCwd:Bs});"
TERMINAL_NEW = "N.launchTerminal({place:e=>O(c,e,{open:!0})})?.result,km(c)"

# T3 v0.1.16 useComposerSend. nt is its own send-in-flight ref. Et is the
# chosen model, f the resolved Project, c the thread (also for drafts), n
# the environment, r the scoped thread key. pn checks for edits/uploads
# and $e verifies the route.
# The gate runs before clearing a draft, declining approvals or dispatch.
GATE = r"""
nt.current=!0;
if(!globalThis.boxaLab || globalThis.boxaLab.unsafeMode(
    Et.instanceId,C,ft,boxaAuto,r,n,f?.id,c?.projectId)){
  nt.current=!1;
  Oe(Bt,ft!==null ? "Pro více agentů vyber Supervised." :
    "Zkontroluj oprávnění. Pro HOST vyber Supervised nebo znovu ručně zvol Auto.");
  return;
}
const boxaDefaultHost=C==="auto" && boxaAuto?.automatic && /^(codex|claudeAgent)-host$/.test(Et.instanceId);
if(ft===null && (boxaDefaultHost || /^(codex|claudeAgent)-p[a-f0-9]{20}$/.test(Et.instanceId))){
  try {
    if(!$e()) throw Error("Vlákno se změnilo. Zpráva nebyla odeslána.");
    if(boxaDefaultHost) await globalThis.boxaLab.checkHostDefault(n,f.id);
    else await globalThis.boxaLab.beforeSend(n,f.id,c.projectId,Et.instanceId,Et.model);
    const selection=A.current?.getSendContext()?.selectedModelSelection;
    if(!$e() || pn() || !ln(n,"orchestration:operate") ||
       (boxaDefaultHost && globalThis.boxaLab.unsafeMode(Et.instanceId,C,ft,boxaAuto,r,n,f?.id,c?.projectId)) ||
       (!K && (selection?.instanceId!==Et.instanceId || selection?.model!==Et.model))){
      throw Error("Vlákno, agent nebo zpráva se změnily. Zkontroluj zprávu a odešli ji znovu.");
    }
  } catch(boxaError) {
    nt.current=!1;
    Oe(Bt,boxaError?.message || "Boxa není připravena. Zpráva nebyla odeslána.");
    return;
  }
}
let mn=rt.current+=1,hn=cn();
"""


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
            or re.search(r"\bra\b",text.split(MODE)[1].split(SELECTED)[0])):
        raise RuntimeError("Review the T3 permission selection order.")
    patches = {
        CONTEXT: 'contextWindow:globalThis.boxaLab?.displayContext(gc,El,qe)??El},taskList:I0',
        CACHE_ROW: 'j=t[38];if(n.boxaCache&&globalThis.boxaLab?.CacheStatus)'
                   'j=(0,$.jsxs)($.Fragment,{children:[j,(0,$.jsx)(globalThis.boxaLab.CacheStatus,'
                   '{React:Z,jsx:$.jsx,cache:n.boxaCache})]});let M;return t[39]!==_||t[40]!==j',
        'let x=' + TONE + ',S=r===null?g:': 'let x=n.boxaTone??(' + TONE + '),S=r===null?g:',
        TOOLTIP: '{used:i}),T;if(n.boxaTone&&n.boxaWindow!==r)w+=" · stupnice Boxy"'
                 '+(n.boxaWindow?" · okno modelu "+Lw(n.boxaWindow,h):"");t[4]===w?',
        BAR: 'i===`boxaGreen`?`bg-emerald-500`:' + BAR,
        VALUE: 'i===`boxaGreen`?`text-success-foreground`:' + VALUE,
        MODE: "",
        # Keep the HOST choice in page memory. E is the environment-scoped
        # thread key. Both the header and the composer use the n1 callback.
        SELECTED: SELECTED + "boxaChoice=globalThis.boxaLab?.useHostChoice("
                  "Z,zs,Io?.id,E,gc,Or,_c?.supportedRuntimeModes),"
                  "ra=globalThis.boxaLab?.mode(zs,Io?.id,gc,Or,Ot,"
                  "qr?Xr?.runtimeMode:void 0,na,boxaChoice?.auto)??'approval-required',",
        "handleRuntimeModeChangeStable:n1,": "handleRuntimeModeChangeStable:boxaNativeMode,",
        "scheduleComposerFocus:Of}),s1=i1,":
            # As in K8, cancel a held send and refocus on a permission change.
            # Do not persist the host choice through T3's shared draft setter.
            "scheduleComposerFocus:Of}),n1=Z.useCallback(next=>{"
            "if(!boxaChoice?.choose)return boxaNativeMode(next);"
            "if(next!==ra){tv(qg);boxaChoice.choose(next);Of()}"
            "},[boxaChoice?.choose,boxaNativeMode,ra,qg,Of]),s1=i1,",
        # Bind the send check to the current HOST choice or local default.
        # This prop stays inside useComposerSend and never goes over the wire.
        "phase:Sc,runtimeMode:ra,sendEnvMode:sh":
            "phase:Sc,runtimeMode:ra,boxaAuto:boxaChoice?.auto,sendEnvMode:sh",
        "phase:S,runtimeMode:C,sendEnvMode:w":
            "phase:S,runtimeMode:C,boxaAuto,sendEnvMode:w",
        # T3 normally offers the union of provider modes for multi-model sends.
        "a_(Ur?.snapshot.supportedRuntimeModes,m,H)":
            'm?.length?["approval-required"]:a_(Ur?.snapshot.supportedRuntimeModes,m,H)',
        "a_(_c?.supportedRuntimeModes,Or,Vs)":
            'Or?.length?["approval-required"]:a_(_c?.supportedRuntimeModes,Or,Vs)',
        PROVIDERS: "Vs=globalThis.boxaLab?.useProviders(Z,zs,Io?.id," + PROVIDERS[3:] + ")??" + PROVIDERS[3:],
        BANNER: "Md=_c?.boxaSleeping||B6(_c,jd)?_c:null",
        NOTICE: 'p=n?.boxaSleeping?(0,$.jsx)("div",{role:"status",style:{margin:"6px auto",'
                'padding:"5px 12px",fontSize:"12px",borderRadius:"8px",background:"#193e36",'
                'color:"#c8f4e3"},children:n.message}):' + NOTICE[2:],
        TERMINAL_VIEW: TERMINAL_VIEW + 'let boxaRefresh=Zr(H.refreshProviders,{reportFailure:!1});'
                       'globalThis.boxaLab?.useTerminal(Z,!g&&!ad&&x&&pd.mode==="local-exec"&&i===ud,'
                       'ud,Io?.id,Xr,S,boxaRefresh);',
        # The pinned rc export is T3's terminal environment.
        'zy as xg}from"./collapsible-W_gtMjcM.js";':
            'zy as xg,rc as boxaTerminal}from"./collapsible-W_gtMjcM.js";',
        # Hx uses the same script runner for Project scripts and chat arrows.
        # Keep T3's writer and its permissions. Only delay the chat action.
        'if(!C()||!s||!l||!o)return;t?.rememberAsLastInvoked':
            'if(!C()||!s||!l||!o)return;'
            'let boxaView=e.id==="chat-code-block"&&globalThis.boxaLab?.commandView(c,l.id);'
            'if(boxaView&&(!await globalThis.boxaLab.prepareCommand(boxaView)||!C()'
            '||globalThis.boxaLab.commandView(c,l.id)!==boxaView))return;'
            't?.rememberAsLastInvoked',
        'let w=await N.writeToTerminal(b,':
            'if(boxaView&&(!await globalThis.boxaLab.waitForPrompt(boxaView,S.value,Ei,boxaTerminal.observe)'
            '||!C()||globalThis.boxaLab.commandView(c,l.id)!==boxaView)){'
            'y(s,"Terminál není připravený nebo se změnil. Příkaz se neodeslal.");return}'
            'let w=await N.writeToTerminal(b,',
        TERMINAL_NEW: 'if(!globalThis.boxaLab?.embeddedTerminal(c,()=>{' + TERMINAL_NEW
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
