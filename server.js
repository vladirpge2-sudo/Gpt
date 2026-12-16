import { JsonFileStore } from './src/bridge/store.js';
import { BridgeCore } from './src/bridge/core.js';
import { OpenAIConnector } from './src/bridge/connectors/openai.js';
import { DotzConnector } from './src/bridge/connectors/dotz.js';
import { OperationalGateway, OperationalConnector, OPS } from './src/bridge/connectors/operations.js';
import { IncluiaConnector } from './src/bridge/connectors/incluia.js';
import { AcademicGateway } from './src/academic/oai.js';
import { GitHubCodeExecutor } from './src/code/github-executor.js';
import { createBridgeServer, seedDefaults } from './src/app.js';

const store = await JsonFileStore.open(process.env.BRIDGE_DATA_FILE ?? './data/bridge.json');
const opsGateway = new OperationalGateway();
const core = new BridgeCore({ store, connectors: [new OpenAIConnector(), new DotzConnector(), new IncluiaConnector(), ...Object.keys(OPS).map(target=>new OperationalConnector(target,opsGateway))], maxHops: Number(process.env.BRIDGE_MAX_HOPS ?? 2) });
await core.initialize(); await seedDefaults(store);
const academic = new AcademicGateway({ store }); const codeExecutor = new GitHubCodeExecutor({ store });
const server = createBridgeServer({ core, academic, codeExecutor });
const port = Number(process.env.PORT ?? 3000); server.listen(port, '0.0.0.0', () => console.log(`Chat Dótz ouvindo na porta ${port}`));
