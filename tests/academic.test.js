import test from 'node:test';
import assert from 'node:assert/strict';
import { AcademicGateway, dedupKey, parseIdentify, parseMetadataFormats, parseRecords } from '../src/academic/oai.js';
import { MemoryStore } from '../src/bridge/store.js';

const identify=`<?xml version="1.0"?><OAI-PMH><Identify><repositoryName>Universidade Pública</repositoryName><baseURL>https://repo.example/oai</baseURL><protocolVersion>2.0</protocolVersion><earliestDatestamp>2000-01-01</earliestDatestamp><deletedRecord>persistent</deletedRecord><granularity>YYYY-MM-DD</granularity></Identify></OAI-PMH>`;
const formats=`<OAI-PMH><ListMetadataFormats><metadataFormat><metadataPrefix>oai_dc</metadataPrefix><schema>dc.xsd</schema><metadataNamespace>dc</metadataNamespace></metadataFormat></ListMetadataFormats></OAI-PMH>`;
const page1=`<OAI-PMH><ListRecords><record><header><identifier>oai:repo:1</identifier><datestamp>2026-12-10</datestamp></header><metadata><oai_dc:dc><dc:title>Inteligência artificial na educação inclusiva</dc:title><dc:creator>Maria Autora</dc:creator><dc:subject>educação especial</dc:subject><dc:description>Pesquisa sobre AEE.</dc:description><dc:identifier>https://doi.org/10.1234/ABC.1</dc:identifier><dc:rights>CC BY</dc:rights></oai_dc:dc></metadata></record><resumptionToken>opaque-token-1</resumptionToken></ListRecords></OAI-PMH>`;
const page2=`<OAI-PMH><ListRecords><record><header><identifier>oai:repo:2</identifier><datestamp>2026-12-11</datestamp></header><metadata><oai_dc:dc><dc:title>Mesmo trabalho em outra coleção</dc:title><dc:creator>Maria Autora</dc:creator><dc:identifier>doi:10.1234/ABC.1</dc:identifier></oai_dc:dc></metadata></record><resumptionToken></resumptionToken></ListRecords></OAI-PMH>`;

test('valida Identify e formatos OAI-PMH', () => { assert.equal(parseIdentify(identify).protocolVersion, '2.0'); assert.equal(parseMetadataFormats(formats)[0].prefix, 'oai_dc'); });
test('normaliza DOI para deduplicação prioritária', () => { const record = parseRecords(page1).records[0]; assert.equal(record.doi, '10.1234/ABC.1'); assert.equal(dedupKey(record), 'doi:10.1234/abc.1'); });
test('coleta incremental usa resumptionToken opaco, checkpoint e dedup', async () => {
  const calls=[]; const fetchImpl=async url=>{calls.push(String(url));const value=String(url);const xml=value.includes('Identify')?identify:value.includes('ListMetadataFormats')?formats:value.includes('ListSets')?'<OAI-PMH><ListSets/></OAI-PMH>':value.includes('resumptionToken=opaque-token-1')?page2:page1;return{ok:true,status:200,text:async()=>xml}};
  const store=new MemoryStore();const gateway=new AcademicGateway({store,fetchImpl});const source={id:'publica',institution:'Universidade Pública',repository:'RI',baseUrl:'https://repo.example/oai'};
  await gateway.validate(source);const result=await gateway.harvest(source,{from:'2026-12-01'});assert.equal(result.pages,2);assert.equal(result.collected,2);assert.equal(result.deduplicated,1);assert.equal((await store.list('academic_records')).length,1);assert.ok(calls.some(call=>call.includes('resumptionToken=opaque-token-1')));assert.ok(!calls.find(call=>call.includes('resumptionToken=opaque-token-1'))?.includes('metadataPrefix'));
});
test('indisponibilidade preserva falha para retomada', async () => { const store=new MemoryStore();const gateway=new AcademicGateway({store,fetchImpl:async()=>({ok:false,status:503,text:async()=>''})});await assert.rejects(()=>gateway.harvest({id:'x',baseUrl:'https://repo.example/oai'}),/503/);assert.equal((await store.list('failed_events'))[0].kind,'academic_harvest'); });
