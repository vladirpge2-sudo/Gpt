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

### Consulta do acervo da Luna

`GET /api/incluia/academic/search?q=educação+inclusiva&limit=8` consulta a mesma RPC que a Luna, separada da API municipal. Habilite `BRIDGE_SHARED_ACADEMIC_ENABLED=true` somente em uma instância cuja configuração de Supabase Auth aponte para o mesmo projeto IncluIA do acervo; use a chave pública desse projeto e o token da própria sessão. Não exige chave administrativa. Use temas gerais, nunca texto de prontuário ou informação identificável. A resposta contém metadados verificados, não texto integral, e diferencia resultado vazio, recuperação parcial, lote rejeitado e indisponibilidade. Esta rota não grava no catálogo e não ativa chamada automática de agentes.
