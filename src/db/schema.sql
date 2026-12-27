PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('patient','secretaire','medecin')));
CREATE TABLE IF NOT EXISTS web_sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patients (id INTEGER PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id), full_name TEXT NOT NULL, phone TEXT NOT NULL, birth_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS doctors (id INTEGER PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id), full_name TEXT NOT NULL, specialty TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS slots (id INTEGER PRIMARY KEY, doctor_id INTEGER NOT NULL REFERENCES doctors(id), start_at TEXT NOT NULL, is_booked INTEGER NOT NULL DEFAULT 0 CHECK(is_booked IN (0,1)), UNIQUE(doctor_id, start_at));
CREATE TABLE IF NOT EXISTS appointments (id INTEGER PRIMARY KEY, slot_id INTEGER NOT NULL REFERENCES slots(id), patient_id INTEGER NOT NULL REFERENCES patients(id), status TEXT NOT NULL CHECK(status IN ('active','cancelled')), reason TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_appointment_per_slot ON appointments(slot_id) WHERE status='active';
CREATE TABLE IF NOT EXISTS medical_records (id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER NOT NULL REFERENCES doctors(id), date TEXT NOT NULL, content TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER NOT NULL REFERENCES doctors(id), motif TEXT NOT NULL, examens_json TEXT NOT NULL, suivi TEXT, created_at TEXT NOT NULL, request_key TEXT);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY, at TEXT NOT NULL, user_id INTEGER, role TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, allowed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    deleted_at TEXT,
    context_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS conversations_owner_state_updated
    ON conversations(user_id, deleted_at, archived_at, updated_at);
CREATE TABLE IF NOT EXISTS conversation_messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS conversation_messages_order
    ON conversation_messages(conversation_id, id);
