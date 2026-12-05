PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS processed_webhooks (wamid TEXT PRIMARY KEY, received_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS processed_statuses (status_id TEXT, status TEXT, PRIMARY KEY (status_id, status));
CREATE TABLE IF NOT EXISTS messages (
  wamid TEXT PRIMARY KEY, incident_id TEXT, chat_id TEXT, chat_type TEXT, sender_id TEXT,
  sender_name TEXT, sender_role TEXT, ts TEXT, type TEXT, text_raw TEXT, text_masked TEXT,
  reply_to_wamid TEXT, media_asset_id TEXT, raw_json TEXT);
CREATE INDEX IF NOT EXISTS ix_messages_incident ON messages(incident_id);
CREATE TABLE IF NOT EXISTS media_assets (
  asset_id TEXT PRIMARY KEY, wamid TEXT, provider_media_id TEXT, mime_type TEXT, sha256 TEXT,
  filename TEXT, is_voice INTEGER, local_path TEXT, size_bytes INTEGER, derived_text TEXT,
  derived_by TEXT, derive_status TEXT, purge_after TEXT);
CREATE TABLE IF NOT EXISTS incidents (
  incident_id TEXT PRIMARY KEY, chat_id TEXT, sender_id TEXT, status TEXT, state TEXT,
  expected_slot TEXT, question_wamid TEXT, first_wamid TEXT, flush_at TEXT, entities_json TEXT,
  language TEXT, attempts INTEGER DEFAULT 0, possible_duplicate_of TEXT,
  created_at TEXT, updated_at TEXT, ttl_at TEXT);
CREATE INDEX IF NOT EXISTS ix_incidents_open ON incidents(chat_id, sender_id, status);
CREATE TABLE IF NOT EXISTS state_outputs (incident_id TEXT, state TEXT, output_json TEXT, created_at TEXT,
  PRIMARY KEY (incident_id, state));
CREATE TABLE IF NOT EXISTS decision_records (incident_id TEXT PRIMARY KEY, record_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS pending_actions (
  action_id TEXT PRIMARY KEY, incident_id TEXT, action_type TEXT, args_json TEXT, amount_inr REAL,
  risk_tier TEXT, rule_id TEXT, explanation TEXT, status TEXT, idempotency_key TEXT UNIQUE,
  created_at TEXT, decided_by TEXT, decided_at TEXT, execution_result_json TEXT);
CREATE TABLE IF NOT EXISTS ticket_links (incident_id TEXT, ticket_id TEXT, dedupe_key TEXT, relation TEXT,
  created_at TEXT, PRIMARY KEY (incident_id, ticket_id));
CREATE TABLE IF NOT EXISTS ticket_vectors (ticket_id TEXT PRIMARY KEY, pod TEXT, module TEXT, vec BLOB, created_at TEXT);
CREATE TABLE IF NOT EXISTS outbound_messages (
  idempotency_key TEXT PRIMARY KEY, incident_id TEXT, wamid TEXT, kind TEXT, body_json TEXT,
  status TEXT, attempts INTEGER, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS trace_events (span_id TEXT PRIMARY KEY, trace_id TEXT, parent_id TEXT, step TEXT,
  provider TEXT, model TEXT, method TEXT, ts_start TEXT, ts_end TEXT, latency_ms REAL,
  request_id TEXT, credits REAL, status TEXT, event_json TEXT);
CREATE INDEX IF NOT EXISTS ix_trace ON trace_events(trace_id, ts_start);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, event TEXT,
  ref_id TEXT, payload_json TEXT);
CREATE TABLE IF NOT EXISTS sop_chunks (chunk_id TEXT PRIMARY KEY, sop_id TEXT, title TEXT, section TEXT,
  module TEXT, lang TEXT, text TEXT, content_hash TEXT);
CREATE TABLE IF NOT EXISTS eval_runs (run_id TEXT PRIMARY KEY, arm TEXT, started_at TEXT, metrics_json TEXT);
