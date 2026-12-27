// Execute the upstream mode decisions only, offline with synthetic callers.
// No MCP clients, accounts, API requests, model calls or production state.
import { readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const digests = {
  'modes-0.1.16.ts':'9e9e79732b675344248e9a9facc7e359f1c013442b925f8fc0526ab852c4e5d1',
  'modes-0.1.18.ts':'54d07e3cd3f83c0d80a45e4e0669b9ed155761fa3fe41f2ac1a30fb4221d140d',
  'access-0.1.16.ts':'284b88fa46dc4e93356ecf2552e8d9496b78201918976f32019f72d9039356de',
  'access-0.1.18.ts':'197d4de32eb50688788a539335853d69454549e806dce6cce4f88994c5ac343f'
};
function source(name,start,end) {
  const b=readFileSync('/test/'+name);
  assert.equal(createHash('sha256').update(b).digest('hex'),digests[name]);
  const s=b.toString(), i=s.indexOf(start), j=s.indexOf(end,i);
  assert(i>=0 && j>i);
  return s.slice(i,j);
}
// Minimal eager effect carrier. The real local-only functions select the
// mode and error code. This fixture never supplies a linked client.
const fixture = `
class OrchestratorMcpFailure {constructor(fields) {Object.assign(this,fields)}}
function result(ok,value){return {ok,value,pipe(...ops){return ops.reduce((r,op)=>op(r),this)}}}
const Effect={
  succeed:v=>result(true,v),fail:v=>result(false,v),
  andThen:r=>a=>a.ok?r:a, asVoid:a=>a.ok?result(true):a,
  mapError:f=>a=>a.ok?a:result(false,f(a.value))
};
`;
for (const v of ['0.1.16','0.1.18']) {
  const modes=source('modes-'+v+'.ts','export function runtimeModeRank','const isAgentModePick');
  const limits=source('access-'+v+'.ts','const refusedByLinkAccess','export const assertSendableThread');
  const file='/tmp/decisions-'+v+'.mts';
  writeFileSync(file,fixture+'\n'+modes+'\n'+limits,{flag:'wx'});
  const api=await import(file);
  const sources=['claudeAgent-host','codex-host'];
  const destinations=['claudeAgent-fixture','codex-fixture'];
  let checks=0;
  for(const from of sources) for (const to of destinations){
    const provider={modelSelection:{instanceId:to},supportedRuntimeModes:['approval-required','auto','full-access']};
    const caller={runtimeMode:'auto', interactionMode:'default',providerInstanceId:from};
    for (const mode of ['auto','full-access']){
      const expected=mode==='auto'?'ok':'runtime_mode_escalation_denied';
      const target={id:'synthetic',providerInstanceId:to,runtimeMode:mode,interactionMode:'default'};
      for (const reply of [api.resolveRuntimeMode(caller.runtimeMode,mode,provider),api.assertTargetWithinLimits(caller,target)]) {
        assert.equal(reply.ok?'ok':reply.value.code,expected);
        checks++;
      }
    }
  }
  assert.equal(api.resolveRuntimeMode('auto','inherit').value,'auto');
  assert.equal(api.resolveRuntimeMode('auto','inherit',{supportedRuntimeModes:['approval-required','full-access']}).value,'approval-required');
  assert.equal(api.assertTargetWithinLimits({runtimeMode:'auto',interactionMode:'plan'},{id:'synthetic',runtimeMode:'auto',interactionMode:'default'}).value.code,'interaction_mode_escalation_denied');
  console.log(v, checks+3,'assertions passed. Auto -> Full denied for creation and existing target. Auto -> Auto passes mode checks.');
}

