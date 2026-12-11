begin;
create extension if not exists pgcrypto;
create extension if not exists vector;

create schema if not exists bridge;
revoke all on schema bridge from public, anon;
grant usage on schema bridge to authenticated, service_role;

create table if not exists bridge.assistant_identities (
  id text primary key, label text not null, provider text not null, created_at timestamptz not null default now()
);
create table if not exists bridge.connectors (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  assistant_id text references bridge.assistant_identities(id), kind text not null, status text not null default 'inactive',
  secret_ref text, permissions jsonb not null default '{}'::jsonb, revoked_at timestamptz, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  unique(owner_id, assistant_id, kind)
);
create table if not exists bridge.connector_permissions (
  id uuid primary key default gen_random_uuid(), connector_id uuid not null references bridge.connectors(id) on delete cascade,
  capability text not null, allowed boolean not null default false, constraints jsonb not null default '{}'::jsonb, updated_at timestamptz not null default now(), unique(connector_id, capability)
);
create table if not exists bridge.capabilities (
  id uuid primary key default gen_random_uuid(), connector_id uuid not null references bridge.connectors(id) on delete cascade,
  name text not null, description text not null, input_schema jsonb not null default '{}'::jsonb, output_schema jsonb not null default '{}'::jsonb,
  limits jsonb not null default '{}'::jsonb, available boolean not null default true, unique(connector_id, name)
);
create table if not exists bridge.threads (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  project_id uuid, origin_assistant text not null, title text, created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create table if not exists bridge.messages (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  thread_id uuid not null references bridge.threads(id) on delete cascade, author text not null, content text not null,
  correlation_id uuid not null default gen_random_uuid(), handoff_id uuid, attachments jsonb not null default '[]'::jsonb,
  superseded boolean not null default false, created_at timestamptz not null default now()
);
create table if not exists bridge.context_snapshots (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  thread_id uuid not null references bridge.threads(id) on delete cascade, handoff_id uuid, version integer not null default 1,
  payload jsonb not null, created_at timestamptz not null default now()
);
create table if not exists bridge.handoffs (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  thread_id uuid not null references bridge.threads(id) on delete cascade, origin_assistant text not null, target_assistant text not null,
  state text not null check(state in ('calling','working','completed','failed','cancelled')),
  correlation_id uuid not null, idempotency_key text not null, hop_count integer not null default 0 check(hop_count between 0 and 3),
  provider_request_id text, error_code text, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  unique(owner_id, idempotency_key)
);
alter table bridge.messages drop constraint if exists messages_handoff_id_fkey;
alter table bridge.messages add constraint messages_handoff_id_fkey foreign key(handoff_id) references bridge.handoffs(id) on delete set null;
alter table bridge.context_snapshots drop constraint if exists context_snapshots_handoff_id_fkey;
alter table bridge.context_snapshots add constraint context_snapshots_handoff_id_fkey foreign key(handoff_id) references bridge.handoffs(id) on delete set null;
create table if not exists bridge.memories (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade, thread_id uuid references bridge.threads(id) on delete cascade,
  content text not null, content_hash text not null, source text not null, author text not null, scope text not null check(scope in ('conversation','project','global')),
  permission text not null default 'private', version integer not null default 1, status text not null default 'active', supersedes uuid references bridge.memories(id),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create unique index if not exists memories_active_dedup on bridge.memories(owner_id,content_hash) where status='active';
create table if not exists bridge.tasks (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade, thread_id uuid references bridge.threads(id) on delete cascade,
  title text not null, details text, status text not null default 'open', version integer not null default 1, created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create table if not exists bridge.files (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade, thread_id uuid references bridge.threads(id) on delete cascade,
  storage_path text not null, name text not null, mime_type text, checksum text not null, rights text, created_at timestamptz not null default now(), deleted_at timestamptz
);
create table if not exists bridge.workflow_templates (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  name text not null, definition jsonb not null, status text not null default 'suggested', approved_at timestamptz, version integer not null default 1, created_at timestamptz not null default now()
);
create table if not exists bridge.workflow_runs (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade, template_id uuid not null references bridge.workflow_templates(id),
  state text not null, input jsonb, output jsonb, created_at timestamptz not null default now(), completed_at timestamptz
);
create table if not exists bridge.audit_events (
  id bigint generated always as identity primary key, owner_id uuid not null references auth.users(id) on delete cascade,
  thread_id uuid references bridge.threads(id) on delete set null, event_type text not null, actor text not null, correlation_id uuid,
  metadata jsonb not null default '{}'::jsonb, created_at timestamptz not null default now()
);
create table if not exists bridge.failed_events (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  kind text not null, correlation_id uuid, payload jsonb not null default '{}'::jsonb, attempts integer not null default 0,
  next_attempt_at timestamptz, last_error_code text, resolved_at timestamptz, created_at timestamptz not null default now()
);
create table if not exists bridge.knowledge_items (
  id uuid primary key default gen_random_uuid(), owner_id uuid not null references auth.users(id) on delete cascade,
  source text not null, author text, subject text, content text not null, version integer not null default 1, rights text, confidence numeric,
  entities jsonb not null default '[]'::jsonb, provenance jsonb not null default '{}'::jsonb, embedding vector(1536), search_vector tsvector generated always as (to_tsvector('portuguese',coalesce(subject,'')||' '||content)) stored,
  valid_from timestamptz not null default now(), superseded_at timestamptz
);
create index if not exists knowledge_search_idx on bridge.knowledge_items using gin(search_vector);
create index if not exists knowledge_embedding_idx on bridge.knowledge_items using hnsw(embedding vector_cosine_ops);
create table if not exists bridge.academic_sources (
  id uuid primary key default gen_random_uuid(), institution text not null, repository text not null, base_url text not null unique, protocol text not null,
  collections jsonb not null default '[]'::jsonb, metadata_formats jsonb not null default '[]'::jsonb, license text, access_policy text, rate_limit jsonb,
  last_processed_at timestamptz, checkpoint jsonb, collected_count bigint not null default 0, health text not null default 'unverified', last_failure text, fallback_strategy jsonb
);
create table if not exists bridge.academic_records (
  id uuid primary key default gen_random_uuid(), dedup_key text not null unique, title text, authors jsonb not null default '[]'::jsonb, abstract text,
  doi text, handle text, isbn text, issn text, institution text, published_at date, rights text, full_text_status text not null default 'metadata_only',
  sources jsonb not null default '[]'::jsonb, metadata jsonb not null default '{}'::jsonb, search_vector tsvector generated always as (to_tsvector('portuguese',coalesce(title,'')||' '||coalesce(abstract,''))) stored,
  embedding vector(1536), deleted_at timestamptz, created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists academic_records_search_idx on bridge.academic_records using gin(search_vector);

do $$ declare t text; begin
  foreach t in array array['assistant_identities','connectors','connector_permissions','capabilities','threads','messages','context_snapshots','handoffs','memories','tasks','files','workflow_templates','workflow_runs','audit_events','failed_events','knowledge_items','academic_sources','academic_records'] loop
    execute format('alter table bridge.%I enable row level security',t);
  end loop;
end $$;
create or replace function bridge.owns_connector(_connector uuid) returns boolean language sql stable security definer set search_path='' as $$select exists(select 1 from bridge.connectors where id=_connector and owner_id=auth.uid() and revoked_at is null)$$;

do $$ declare t text; begin
  foreach t in array array['connectors','threads','messages','context_snapshots','handoffs','memories','tasks','files','workflow_templates','workflow_runs','audit_events','failed_events','knowledge_items'] loop
    execute format('drop policy if exists owner_all on bridge.%I',t);
    execute format('create policy owner_all on bridge.%I for all to authenticated using (owner_id=auth.uid()) with check (owner_id=auth.uid())',t);
  end loop;
end $$;
drop policy if exists connector_owner_permissions on bridge.connector_permissions;
create policy connector_owner_permissions on bridge.connector_permissions for all to authenticated using (bridge.owns_connector(connector_id)) with check (bridge.owns_connector(connector_id));
drop policy if exists connector_owner_capabilities on bridge.capabilities;
create policy connector_owner_capabilities on bridge.capabilities for select to authenticated using (bridge.owns_connector(connector_id));
drop policy if exists authenticated_read_assistants on bridge.assistant_identities;
create policy authenticated_read_assistants on bridge.assistant_identities for select to authenticated using (true);
drop policy if exists authenticated_read_academic_sources on bridge.academic_sources;
create policy authenticated_read_academic_sources on bridge.academic_sources for select to authenticated using (true);
drop policy if exists authenticated_read_academic_records on bridge.academic_records;
create policy authenticated_read_academic_records on bridge.academic_records for select to authenticated using (deleted_at is null);

revoke all on all tables in schema bridge from public, anon;
grant select,insert,update,delete on all tables in schema bridge to authenticated;
grant usage,select on all sequences in schema bridge to authenticated;
insert into bridge.assistant_identities(id,label,provider) values ('chatgpt','ChatGPT','openai'),('dotz','Dótz','openai-chatgpt-dot') on conflict(id) do update set label=excluded.label;
commit;
