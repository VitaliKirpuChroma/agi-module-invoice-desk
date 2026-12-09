"""The database: business profile, clients, documents (invoices, quotes, credit notes) with their lines and payments, and the gap-free counters; numbered migrations that only ever grow."""

MIGRATIONS = [
    """
    CREATE TABLE profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE clients (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
        vat_id TEXT NOT NULL DEFAULT '', country TEXT NOT NULL DEFAULT '', currency TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT '', vat_mode TEXT NOT NULL DEFAULT '', payment_days INTEGER,
        notes TEXT NOT NULL DEFAULT '', created TEXT NOT NULL);
    CREATE UNIQUE INDEX clients_name ON clients(name COLLATE NOCASE);
    CREATE TABLE documents (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, number TEXT UNIQUE, status TEXT NOT NULL,
        client_id INTEGER NOT NULL REFERENCES clients(id), currency TEXT NOT NULL, language TEXT NOT NULL,
        vat_mode TEXT NOT NULL, rounding TEXT NOT NULL, issue_date TEXT, due_days INTEGER NOT NULL, due_date TEXT,
        notes TEXT NOT NULL DEFAULT '', reference TEXT NOT NULL DEFAULT '', ref_id INTEGER REFERENCES documents(id),
        business TEXT, client TEXT, net TEXT NOT NULL DEFAULT '0', vat TEXT NOT NULL DEFAULT '0',
        gross TEXT NOT NULL DEFAULT '0', created TEXT NOT NULL, finalised TEXT, sent_date TEXT, paid_date TEXT,
        cancelled_date TEXT, overdue_told TEXT, pdf TEXT NOT NULL DEFAULT '');
    CREATE INDEX documents_kind ON documents(kind, status);
    CREATE INDEX documents_client ON documents(client_id);
    CREATE TABLE lines (
        id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        pos INTEGER NOT NULL, description TEXT NOT NULL, qty TEXT NOT NULL, unit TEXT NOT NULL DEFAULT '',
        price TEXT NOT NULL, discount TEXT NOT NULL DEFAULT '0', vat_rate TEXT NOT NULL DEFAULT '0');
    CREATE INDEX lines_doc ON lines(doc_id, pos);
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id), date TEXT NOT NULL,
        amount TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created TEXT NOT NULL);
    CREATE INDEX payments_doc ON payments(doc_id);
    CREATE TABLE counters (series TEXT NOT NULL, scope TEXT NOT NULL, last INTEGER NOT NULL,
        PRIMARY KEY(series, scope));
    """,
]
