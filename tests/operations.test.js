import test from 'node:test';
import assert from 'node:assert/strict';
import { BridgeCore,detectSummon } from '../src/bridge/core.js';
import { MemoryStore } from '../src/bridge/store.js';
import { OPS,OperationalConnector,OperationalGateway,PREFIX } from '../src/bridge/connectors/operations.js';
function fixture({priv=true,token='synthetic'}={}){
 const calls=[],comments=[];
 const gateway=new OperationalGateway({token,repository:'owner/private',issue:1,ownerId:'owner',trustedLogin:'worker',requestLogin:'sender',
 fetchImpl:async(url,opt)=>{calls.push([url,opt]);let payload;
 if(url.endsWith('/repos/owner/private'))payload={private:priv,full_name:'owner/private'};
 else if(opt.method==='POST'){payload={id:comments.length+1,user:{login:'sender'},body:JSON.parse(opt.body).body};comments.push(payload)}
 else payload=comments;
 return{ok:true,status:200,json:async()=>payload}}});
 const core=new BridgeCore({store:new MemoryStore(),connectors:Object.keys(OPS).map(x=>new OperationalConnector(x,gateway))});
 const send=(target='cwc',extra={})=>core.sendMessage({userId:'owner',originAssistant:'chatgpt',content:'@'+target+' status',...extra});
 const receipt=(r,over={},author='worker')=>comments.push({user:{login:author},body:PREFIX+JSON.stringify({...JSON.parse(comments[0].body.slice(PREFIX.length)),kind:'receipt',status:'PASS',evidence:'Synthetic metadata only',checkedAt:new Date().toISOString(),...over})});
 return{gateway,core,send,calls,comments,receipt}
}
test('six targets distinct, including test/native and Luna',()=>{for(const id of Object.keys(OPS))assert.equal(detectSummon('@'+id+' status'),id)});
test('no configuration, external account, arbitrary SQL or free text cannot send',async()=>{
 const a=fixture({token:''});await assert.rejects(a.send(),/configurado/);assert.equal(a.calls.length,0);
 const b=fixture();await assert.rejects(b.send('github',{userId:'other'}),/escopo/);
 await assert.rejects(b.send('supabase_native',{content:'@supabase_native DELETE students'}),/status ou diagnóstico/);assert.equal(b.calls.length,0);
});
test('public repo rejected before comment',async()=>{const f=fixture({priv:false});const r=await f.send();assert.equal(r.state,'failed');assert.equal(f.comments.length,0)});
test('operational request is structured, isolated, no private context',async()=>{
 const f=fixture();await f.core.saveMemory({userId:'owner',content:'PRIVATE secret'});
 const r=await f.send('supabase_test');assert.equal(r.state,'working');assert.equal(f.comments.length,1);
 const p=JSON.parse(f.comments[0].body.slice(PREFIX.length));assert.equal(p.operation,'health_metadata');assert.equal(p.target,'supabase_test');assert.doesNotMatch(f.comments[0].body,/PRIVATE|secret|owner/);
 assert.equal((await f.core.syncOperational({userId:'owner',handoffId:r.handoff.id})).state,'working');
});
test('forged self callback, wrong account, wrong author or correlation rejected; valid receipt delivered once',async()=>{
 const f=fixture();const r=await f.send('lovable');const handoffId=r.handoff.id;
 await assert.rejects(f.core.reportResult({userId:'owner',handoffId,correlationId:r.handoff.correlationId,content:'fake',real:true}),/validado/);
 await assert.rejects(f.core.syncOperational({userId:'other',handoffId}),/indisponível/);
 f.receipt(r,{},'attacker');f.receipt(r,{correlationId:'wrong'});
 assert.equal((await f.core.syncOperational({userId:'owner',handoffId})).state,'working');
 f.receipt(r);const results=await Promise.all([f.core.syncOperational({userId:'owner',handoffId}),f.core.syncOperational({userId:'owner',handoffId})]);
 assert.equal(results[0].handoff.operationalStatus,'PASS');assert.equal(results[0].handoff.real,true);
 assert.equal((await f.core.store.list('messages',x=>x.handoffId===handoffId)).length,1);
});
test('blocked receipt is not successful connection',async()=>{const f=fixture();const r=await f.send('luna');f.receipt(r,{status:'BLOCKED',evidence:'No runtime credential'});const x=await f.core.syncOperational({userId:'owner',handoffId:r.handoff.id});assert.equal(x.handoff.real,false);assert.equal(x.handoff.operationalStatus,'BLOCKED')});
test('same account/thread replay is deduplicated concurrently',async()=>{const f=fixture();const t=await f.core.ensureThread({userId:'owner',originAssistant:'chatgpt'});const [a,b]=await Promise.all([f.send('github',{threadId:t.id,requestKey:'one'}),f.send('github',{threadId:t.id,requestKey:'one'})]);assert.equal(a.handoff.id,b.handoff.id);assert.equal(f.comments.length,1)});
test('unrelated user cannot revoke operational route',async()=>{const f=fixture();await assert.rejects(f.core.revokeConnector('cwc','other'),/escopo/);assert.equal(f.gateway.configured(),true)});
test('uncertain delivery retains same correlation and does not re-send',async()=>{
 const f=fixture();const original=f.gateway.fetch;let posts=0;
 f.gateway.fetch=async(url,opt)=>{if(opt.method==='POST'){posts++;await original(url,opt);throw new Error('connection reset after acceptance')}return original(url,opt)};
 const t=await f.core.ensureThread({userId:'owner',originAssistant:'chatgpt'});
 const a=await f.send('cwc',{threadId:t.id,requestKey:'uncertain'});
 assert.equal(a.state,'working');assert.equal(a.handoff.deliveryState,'uncertain');
 const b=await f.send('cwc',{threadId:t.id,requestKey:'uncertain'});assert.equal(b.handoff.id,a.handoff.id);assert.equal(posts,1);
 f.receipt(a);assert.equal((await f.core.syncOperational({userId:'owner',handoffId:a.handoff.id})).handoff.operationalStatus,'PASS');
});
