import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { MemoryStore } from '../src/bridge/store.js';
import { BridgeCore } from '../src/bridge/core.js';
import { MockConnector } from '../src/bridge/connectors/mock.js';
import { AcademicGateway } from '../src/academic/oai.js';
import { createBridgeServer } from '../src/app.js';
import { handleMcp, mcpTools } from '../src/mcp.js';

async function serverFixture(){process.env.NODE_ENV='test';const store=new MemoryStore();const core=new BridgeCore({store,connectors:[new MockConnector('chatgpt'),new MockConnector('dotz')]});await core.initialize();const academic=new AcademicGateway({store,fetchImpl:fetch});const codeExecutor={status:()=>({available:false}),executeStructuredChange:async()=>({})};const server=createBridgeServer({core,academic,codeExecutor});server.listen(0,'127.0.0.1');await once(server,'listening');return{server,base:`http://127.0.0.1:${server.address().port}`,core}}
test('MCP publica as doze ferramentas obrigatórias', async()=>{const {core}=await serverFixture().then(async x=>{x.server.close();return x});const list=await handleMcp(core,{jsonrpc:'2.0',id:1,method:'tools/list'});assert.equal(list.result.tools.length,12);assert.deepEqual(mcpTools.map(x=>x.name),['list_capabilities','summon_assistant','send_message','read_shared_context','save_memory','create_task','update_task','attach_file','report_result','get_connector_status','run_workflow','get_audit_history'])});
test('API exige autenticação e botão/forceTarget chama o outro',async()=>{const {server,base}=await serverFixture();try{const denied=await fetch(`${base}/api/context?threadId=x`);assert.equal(denied.status,401);const response=await fetch(`${base}/api/messages`,{method:'POST',headers:{authorization:'Bearer test:mary','content-type':'application/json'},body:JSON.stringify({originAssistant:'chatgpt',content:'continuar',forceTarget:'dotz'})});const data=await response.json();assert.equal(response.status,200);assert.equal(data.state,'completed')}finally{server.close()}});
test('interface funciona como PWA responsiva no celular e navegador',async()=>{const {server,base}=await serverFixture();try{const html=await fetch(base).then(r=>r.text());const css=await fetch(`${base}/styles.css`).then(r=>r.text());const manifest=await fetch(`${base}/manifest.webmanifest`).then(r=>r.json());assert.match(html,/viewport-fit=cover/);assert.match(html,/Chamar o outro/);assert.match(css,/@media\(max-width:780px\)/);assert.equal(manifest.display,'standalone')}finally{server.close()}});
