CREATE TABLE companies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

INSERT INTO companies (id, name)
VALUES
    ('alder', 'Alder'),
    ('birch', 'Birch');


CREATE TABLE events (
    company_id TEXT NOT NULL REFERENCES companies(id),
    event_id TEXT NOT NULL CHECK (event_id <> ''),
    payload JSONB NOT NULL,
    original_status TEXT NOT NULL CHECK (
        original_status IN (
            'applied',
            'stale',
            'duplicate_revision'
        )
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (company_id, event_id)
);


CREATE TABLE document_revisions(
  company_id TEXT NOT NULL REFERENCES companies(id),
  document_id TEXT NOT NULL CHECK (document_id <> ''),
  revision BIGINT NOT NULL CHECK (revision > 0),
  operation TEXT NOT NULL CHECK (
    operation IN (
      'upsert',
      'withdraw'
    )
  ),
  supplier TEXT,
  visibility TEXT CHECK (
    visibility IN (
      'operations',
      'finance'
    )
  ),
  excerpt TEXT,

  PRIMARY KEY (company_id, document_id, revision),

  CHECK (
    (
        operation = 'upsert'
        AND supplier IS NOT NULL
        AND visibility IS NOT NULL
        AND excerpt IS NOT NULL
    )
    OR
    (
        operation = 'withdraw'
        AND supplier IS NULL
        AND visibility IS NULL
        AND excerpt IS NULL
    )
  )
);

CREATE TABLE documents(
  company_id TEXT NOT NULL REFERENCES companies(id),
  document_id TEXT NOT NULL CHECK (document_id <> ''),
  current_revision BIGINT NOT NULL CHECK (current_revision > 0),

  PRIMARY KEY (company_id, document_id),

  FOREIGN KEY (company_id, document_id, current_revision)
    REFERENCES document_revisions(company_id, document_id, revision)
);


