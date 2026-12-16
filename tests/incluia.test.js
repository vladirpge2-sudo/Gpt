import test from 'node:test';
import assert from 'node:assert/strict';
import { IncluiaConnector } from '../src/bridge/connectors/incluia.js';

test('conector IncluIA usa a API bidirecional existente e tokens separados', async () => {
  const calls=[]; const fetchImpl=async(url,options)=>{calls.push({url:String(url),options});return{ok:true,status:200,json:async()=>String(url).includes('/import')?{created:1}:{category:'escolas',items:[{id:'e1'}],next_cursor:null}}};
  const connector=new IncluiaConnector({baseUrl:'https://incluia.example/',readToken:'r'.repeat(32),writeToken:'w'.repeat(32),fetchImpl});
  const read=await connector.listCategory('escolas');const write=await connector.importBatch({version:1,records:[{entity:'schools',external_id:'1',data:{name:'Escola teste'}}]});
  assert.equal(read.items[0].id,'e1');assert.equal(write.created,1);assert.equal(calls[0].options.headers.authorization,`Bearer ${'r'.repeat(32)}`);assert.equal(calls[1].options.headers.authorization,`Bearer ${'w'.repeat(32)}`);
});
test('conector IncluIA rejeita categorias e entidades fora do contrato antes da rede',async()=>{const connector=new IncluiaConnector({baseUrl:'https://incluia.example',readToken:'r'.repeat(32),writeToken:'w'.repeat(32),fetchImpl:async()=>{throw new Error('não deveria chamar')}});await assert.rejects(()=>connector.listCategory('mipl'),/não autorizada/);await assert.rejects(()=>connector.importBatch({records:[{entity:'pei'}]}),/fora do contrato/)});
