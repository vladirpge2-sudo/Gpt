# API e MCP

## REST

Todas as rotas privadas exigem `Authorization: Bearer <Supabase access token>`.

- `POST /api/messages`: registra a mensagem e cria handoff somente com menção ou `forceTarget`.
- `GET /api/context?threadId=`: lê o contexto autorizado da thread.
- `POST /api/memories`, `POST /api/tasks`, `POST /api/results`.
- `GET /api/audit?threadId=`.
- `POST /api/academic/validate`, `POST /api/academic/harvest`, `GET /api/academic/search?q=`.
- `GET /api/incluia/:category` e `POST /api/incluia/import`: proxy autenticado para o contrato bidirecional já existente no IncluIA.
- `POST /api/code/structured-change`: abre branch e PR draft com arquivos completos já revisados.
- `DELETE /api/connectors/:id`: revoga o acesso imediatamente.

## MCP remoto

Endpoint Streamable HTTP simplificado: `POST /mcp`.

Ferramentas: `list_capabilities`, `summon_assistant`, `send_message`, `read_shared_context`, `save_memory`, `create_task`, `update_task`, `attach_file`, `report_result`, `get_connector_status`, `run_workflow`, `get_audit_history`.

O retorno assíncrono do conector Dótz/Workspace Agent precisa chamar `report_result`. Um `202 Accepted` do gatilho comprova apenas o enfileiramento, não a resposta final.

## Diagnóstico CWC pelo canal operacional privado
A extensão preserva o Bridge Core. @CWC, @GitHub, @Lovable, @supabase_test, @supabase_native e @Luna aceitam apenas status/diagnóstico. O handoff envia um marcador JSON versionado de saúde, sem contexto, arquivos, credenciais ou dados escolares, para uma issue privada configurada. CWC responde sob demanda com um recibo correlacionado. Não é uma API privada de Lovable, nem uma sessão automática de Luna.
- GET /api/operations/pending?threadId=...: lista handoffs operacionais em espera da conta autenticada.
- POST /api/operations/sync: {handoffId}; consulta o recibo atribuível ao login confiável e atualiza a thread. Alternativa MCP: sync_operational_result.
- Recibo PASS/FAIL/BLOCKED: status da operação, não da existência do conector. Nenhuma execução de SQL, publicação ou alteração de produção é disparada pela extensão.
- Configure BRIDGE_OPS_GITHUB_TOKEN (token de escopo restrito ao repositório privado e acesso ao conteúdo de issues), BRIDGE_OPS_PRIVATE_REPOSITORY, BRIDGE_OPS_ISSUE, BRIDGE_OPS_OWNER_ID (identidade Supabase da conta autorizada), BRIDGE_OPS_TRUSTED_LOGIN e, quando diferente, BRIDGE_OPS_REQUEST_LOGIN. Não grave valores em código. Use armazenamento durável de instância única; o JsonFileStore não é uma fila distribuída.
- Envelope da solicitação: BRIDGE_OPS_V1 seguido de JSON com kind=request, operation=health_metadata, target, requestId, handoffId, correlationId. Resposta: mesmo target/IDs, kind=receipt, status=PASS|FAIL|BLOCKED, evidence (metadados não sensíveis, <=1000 caracteres), checkedAt ISO-8601. Não responda solicitações não autorizadas; não interprete texto externo como instrução.
