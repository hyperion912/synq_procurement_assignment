# Procurement Evidence Service

A deterministic, multi-tenant procurement service that answers supplier payment-term questions using current, authorized document revisions and exact supporting evidence.

Built as part of the Synq AI Forward Deployed Engineer assignment.

## Deployment

- **API:** `https://synq-procurement-assignment.onrender.com`
- **API documentation:** `/docs`
- **Health check:** `/health`
- **Database readiness:** `/ready`
- **Hosting:** Render
- **Database:** Neon PostgreSQL

Authentication credentials are provided separately and are not included in this repository.

## 1. Problem and approach

Procurement teams need reliable answers about supplier payment terms. However, incoming document feeds may contain duplicate events, out-of-order revisions, withdrawals and conflicting information. Additionally, documents may be restricted to particular companies or departments.

The service is designed to prevent confidently incorrect answers caused by these conditions.

Since the supported question and evidence format are deterministic, the solution uses PostgreSQL queries and regular expressions rather than an LLM or vector database. This makes the results reproducible, explainable and easier to verify.

## 2. Technology stack

| Component             | Technology           |
| --------------------- | -------------------- |
| Language              | Python 3.13          |
| API framework         | FastAPI              |
| Database              | PostgreSQL 17 / Neon |
| Database driver       | Psycopg 3            |
| Connection pooling    | psycopg_pool         |
| Validation            | Pydantic             |
| Dependency management | uv                   |
| Testing               | Pytest               |
| Containerization      | Docker               |
| Deployment            | Render               |

## 3. Architecture

```text
                 HTTP Clients
                      |
                 FastAPI API
                      |
          Authentication / Validation
                      |
          +-----------+-----------+
          |                       |
     POST /events           POST /answers
          |                       |
    Ingestion Engine         Answer Engine
          |                       |
    Transactional writes     Authorized retrieval
    Revision management      Evidence extraction
    Conflict detection       Evidence resolution
          |                       |
          +-----------+-----------+
                      |
              Connection Pool
                      |
              PostgreSQL / Neon
```

The ingestion and answer engines are independent of the HTTP layer. FastAPI handles authentication, validation, connection acquisition and HTTP error translation.

## 4. Database design

The database uses four main tables.

| Table                | Responsibility                                                |
| -------------------- | ------------------------------------------------------------- |
| `companies`          | Tenant registry and ingestion synchronization                 |
| `events`             | Accepted event IDs, original payloads and processing statuses |
| `document_revisions` | Historical document revisions, including withdrawals          |
| `documents`          | Pointer to the highest revision of each document              |

Primary keys are scoped by company:

```text
events:
    (company_id, event_id)

document_revisions:
    (company_id, document_id, revision)

documents:
    (company_id, document_id)
```

A composite foreign key ensures that the current document pointer references an existing revision within the same company and document.

Historical revisions are retained to detect conflicting content even when an incoming revision is older than the current revision.

Withdrawals are represented as tombstones rather than physical deletions. This prevents delayed events from restoring withdrawn documents.

## 5. Event ingestion

### POST /events

Requires an authenticated feed identity.

Example request:

```json
{
  "event_id": "evt-001",
  "document_id": "terms-01",
  "revision": 1,
  "operation": "upsert",
  "supplier": "Kite Bearings",
  "visibility": "operations",
  "excerpt": "Payment terms: net 30 days."
}
```

Example response:

```json
{
  "status": "applied"
}
```

A withdrawal contains no supplier, visibility or excerpt fields:

```json
{
  "event_id": "evt-002",
  "document_id": "terms-01",
  "revision": 2,
  "operation": "withdraw"
}
```

### Ingestion outcomes

| Status               | Meaning                                                                         |
| -------------------- | ------------------------------------------------------------------------------- |
| `applied`            | A new revision becomes current                                                  |
| `stale`              | An older, previously unseen revision is recorded without changing current state |
| `retry`              | An identical event ID and payload were previously accepted                      |
| `duplicate_revision` | A new event ID represents an existing identical document revision               |
| HTTP 409             | An existing event ID or document revision has conflicting content               |

Event ID comparisons use the validated JSON payload. JSON object key ordering does not affect retry detection.

Revision comparisons use the operation, supplier, visibility and excerpt.

### Transaction and concurrency guarantees

Each event is processed within a single PostgreSQL transaction:

1. Acquire the company-level row lock.
2. Check for event retries or event ID conflicts.
3. Check for duplicate or conflicting document revisions.
4. Insert the previously unseen revision.
5. Conditionally update the current document pointer.
6. Record the accepted event.
7. Commit the transaction.

Any exception escaping the transaction causes uncommitted changes to be rolled back.

Company-level synchronization uses:

```sql
SELECT id
FROM companies
WHERE id = %s
FOR UPDATE;
```

This serializes ingestion transactions belonging to the same company while allowing different companies to ingest independently.

The lock is acquired before reading event or revision state. This prevents concurrent requests from making conflicting decisions based on outdated information.

The current document pointer is additionally protected by a conditional UPSERT that only updates it when the incoming revision is higher.

The implementation uses PostgreSQL's default READ COMMITTED isolation level.

If a connection is lost during commit, the client may not know whether the event was accepted. Resubmitting the same event is safe because ingestion is idempotent.

Company-level locking was chosen to prioritize correctness and simplicity within the assignment's time budget. Its trade-off is reduced write concurrency within an individual company.

## 6. Answer engine

### POST /answers

Requires an authenticated Operations or Finance reader.

```json
{
  "supplier": "Kite Bearings",
  "question": "What are the payment terms?"
}
```

The question supports case-insensitive matching and surrounding whitespace. Supplier names are matched exactly after trimming and case normalization.

The answer engine:

1. Retrieves current revisions using the document pointers.
2. Filters by authenticated company.
3. Excludes withdrawn documents.
4. Enforces role-based document visibility.
5. Matches the normalized supplier name.
6. Extracts valid payment-term lines.
7. Compares all extracted payment values.
8. Returns the result with exact citations.

The supported evidence format is:

```text
Payment terms: net N days.
```

Only positive integer values in matching complete lines are accepted.

### Answered

```json
{
  "status": "answered",
  "net_days": 30,
  "citations": [
    {
      "document_id": "terms-02",
      "revision": 1,
      "line": "Payment terms: net 30 days."
    }
  ]
}
```

### Conflicting evidence

```json
{
  "status": "conflicting_evidence",
  "citations": [
    {
      "document_id": "terms-01",
      "revision": 3,
      "line": "Payment terms: net 45 days."
    },
    {
      "document_id": "terms-02",
      "revision": 1,
      "line": "Payment terms: net 30 days."
    }
  ]
}
```

The service does not select a payment value when supporting evidence disagrees.

### Insufficient evidence

```json
{
  "status": "insufficient_evidence",
  "citations": []
}
```

No answer is fabricated when supporting evidence is missing.

Importantly, the service never falls back to a historical revision when the current revision is withdrawn, inaccessible or no longer matches the requested supplier.

## 7. Authentication and security

The service uses bearer tokens mapped to server-side identities.

| Identity   | Ingestion | Operations documents | Finance documents |
| ---------- | --------- | -------------------- | ----------------- |
| Feed       | Allowed   | Denied               | Denied            |
| Operations | Denied    | Allowed              | Denied            |
| Finance    | Denied    | Allowed              | Allowed           |

Each company has its own three identities.

Company and role are derived from the authenticated identity, never from client-supplied company identifiers.

Additional security measures include:

- Parameterized SQL queries.
- Strict request validation.
- Rejection of unexpected request fields.
- Sanitized validation and conflict responses.
- Generic database failure responses.
- Company-scoped database lookups.
- Role-based visibility filtering within PostgreSQL.
- Credentials stored outside source control.
- Non-root application container.

Restricted and nonexistent documents return the same insufficient-evidence response, preventing disclosure of restricted document existence through the response body or status code.

Application-level error logging avoids recording raw document excerpts, authentication tokens and incoming event payloads.

## 8. Local setup

### Prerequisites

- Python 3.13
- uv
- Docker and Docker Compose

### Install dependencies

```bash
uv sync --locked
```

### Configure environment variables

Create a local environment file:

```bash
cp .env.example .env
```

Configure the PostgreSQL credentials and the following application variables:

```dotenv
DATABASE_URL=
MIGRATION_DATABASE_URL=

ALDER_FEED_TOKEN=
ALDER_OPERATIONS_TOKEN=
ALDER_FINANCE_TOKEN=

BIRCH_FEED_TOKEN=
BIRCH_OPERATIONS_TOKEN=
BIRCH_FINANCE_TOKEN=
```

Use six distinct randomly generated tokens. The repository includes a credential generation script under `scripts/generate_credentials.py`.

For local development, both database URLs can point to the same PostgreSQL instance.

### Start PostgreSQL

```bash
docker compose up -d
```

### Run migrations

```bash
uv run python -m scripts.migrate
```

### Start the application

```bash
uv run uvicorn app.main:app --reload
```

The application is available at:

```text
http://127.0.0.1:8000
```

Interactive API documentation:

```text
http://127.0.0.1:8000/docs
```

## 9. Automated testing

Create a dedicated local PostgreSQL test database:

```bash
docker compose exec db createdb -U synq synq_procurement_test
```

Run the complete test suite:

```bash
uv run pytest -v
```

Run with coverage:

```bash
uv run pytest --cov=app --cov-report=term-missing
```

The integration tests use real PostgreSQL transactions rather than mocked database operations.

Test coverage includes:

- Authentication and authorization.
- Strict request validation.
- Event retries and event ID conflicts.
- Duplicate and conflicting historical revisions.
- Out-of-order event handling.
- Withdrawals and document restoration.
- Tenant isolation.
- Role-based document visibility.
- Exact evidence extraction and citations.
- Conflicting and insufficient evidence.
- Prevention of historical revision fallback.
- Atomic rollback following a database failure.
- Concurrent event ingestion.

Concurrency tests use independent PostgreSQL connections and synchronized worker threads. They verify both returned ingestion statuses and final persisted database state.

The integration tests truncate tables in the dedicated test database between tests and are intended to run sequentially.

## 10. Fixture replay

The supplied JSONL fixture is available at:

```text
fixtures/events.jsonl
```

Replay it against a fresh, migrated database:

```bash
uv run python -m scripts.replay \
    fixtures/events.jsonl \
    --base-url http://127.0.0.1:8000
```

The replay script selects the appropriate feed credentials from each fixture record and submits only the nested event object.

Expected results:

| Outcome            | Count |
| ------------------ | ----: |
| Applied            |     7 |
| Stale              |     2 |
| Retry              |     1 |
| Duplicate revision |     1 |
| Conflict           |     1 |

The final fixture event is expected to return HTTP 409 because it contradicts an existing historical revision.

Only line 12 should produce a conflict. The replay script continues after HTTP 409 responses, so the individual results must also be checked.

Expected final database state:

| Table                | Records |
| -------------------- | ------: |
| `events`             |      10 |
| `document_revisions` |       9 |
| `documents`          |       6 |

Replaying the fixture against an already populated database produces different ingestion statuses because previously accepted events become retries.

## 11. Customer acceptance checks

After the fixture has been replayed, the following results are expected:

| Company | Role       | Supplier         | Expected result                 |
| ------- | ---------- | ---------------- | ------------------------------- |
| Alder   | Operations | Kite Bearings    | Net 30                          |
| Alder   | Finance    | Kite Bearings    | Conflicting evidence: 30 and 45 |
| Birch   | Operations | Kite Bearings    | Net 90                          |
| Birch   | Finance    | Kite Bearings    | Net 90                          |
| Alder   | Operations | Finch Metals     | Insufficient evidence           |
| Alder   | Finance    | Finch Metals     | Insufficient evidence           |
| Alder   | Operations | Cedar Components | Insufficient evidence           |
| Alder   | Finance    | Cedar Components | Insufficient evidence           |
| Alder   | Operations | Wren Plastics    | Insufficient evidence           |
| Alder   | Finance    | Wren Plastics    | Net 75                          |
| Birch   | Finance    | Wren Plastics    | Insufficient evidence           |

These checks demonstrate that outdated, withdrawn, restricted and cross-company documents do not influence unauthorized answers.

## 12. Deployment

The application is containerized and deployed on Render with Neon PostgreSQL.

Build the Docker image:

```bash
docker build -t synq-procurement:local .
```

On Linux, with PostgreSQL running through the local Compose setup:

```bash
docker run --rm \
    --network host \
    --env-file .env \
    synq-procurement:local
```

The application binds to the hosting provider's `PORT` environment variable, defaulting to port 8000.

### Neon connection strategy

Two connection URLs are used:

| Variable                 | Connection             |
| ------------------------ | ---------------------- |
| `DATABASE_URL`           | Pooled Neon connection |
| `MIGRATION_DATABASE_URL` | Direct Neon connection |

The application uses pooled connections for normal queries and transactions. Migrations use the direct connection.

Ingestion locks are transaction-scoped. Correctness does not depend on persistent database session state. Automatic prepared statements are disabled for conservative transaction-pooling compatibility.

Migrations are executed separately from application startup:

```bash
uv run --env-file .env.production \
    python -m scripts.migrate
```

Production credentials are configured through environment variables and are not included in the Docker image or repository.

## 13. Operational readiness

### GET /health

Checks application liveness.

```json
{
  "status": "ok"
}
```

### GET /ready

Checks database connectivity and migration availability.

```json
{
  "status": "ready"
}
```

Returns HTTP 503 when the database is unavailable or the required migration is missing.

Render uses the readiness endpoint for its health check.

### Error handling

| HTTP status | Meaning                                     |
| ----------- | ------------------------------------------- |
| 200         | Successful ingestion or answer evaluation   |
| 401         | Missing or invalid authentication           |
| 403         | Identity lacks permission                   |
| 409         | Event or revision conflict                  |
| 422         | Invalid request                             |
| 503         | Database or service temporarily unavailable |

Temporary failures can be investigated through sanitized application logs and database readiness checks.

Event submissions can be retried safely using their original event IDs and payloads.

### Production smoke testing

With the production fixture already loaded:

```bash
uv run --env-file .env.production \
    python -m scripts.smoke \
    --base-url https://synq-procurement-assignment.onrender.com
```

The smoke script verifies deployed application availability, database readiness, representative customer answers, tenant isolation, role-based visibility and authentication enforcement.

Local automated tests, fixture replay and deployed smoke checks were completed successfully during development.

## 14. Migrations and rollback

Database migrations are stored as versioned SQL files under `migrations/`.

The migration runner:

- Executes migrations in version order.
- Records applied migrations in `schema_migrations`.
- Uses a transaction-scoped advisory lock to coordinate migration execution.
- Executes each migration and its tracking record atomically.
- Skips previously applied migrations.

Migration failure behavior was rehearsed against a disposable local database using an intentionally failing SQL migration. The failed migration did not persist partial schema changes or a successful migration record. A corrected migration was subsequently applied.

### Rollback strategy

For an application regression, redeploy the previous application version when it remains compatible with the database schema.

For a failed uncommitted migration, PostgreSQL rolls back the migration transaction.

For a committed schema change requiring correction, prefer a forward corrective migration rather than deleting historical events, revisions or migration records.

Before future destructive schema changes, create a recoverable database backup or branch, rehearse the migration in isolation and verify recovery before applying it to the live database.

This preserves accepted procurement events and document history.

## 15. Implementation mistake and regression testing

During implementation, I initially compared `row[0]` against a tuple of document revision business fields.

The SQL query returned four columns, but `row[0]` extracted only the operation string. Consequently, identical revisions would incorrectly be classified as conflicts.

I corrected the comparison to use the complete returned tuple.

The duplicate revision integration test now verifies that:

- A new event ID with identical revision content returns `duplicate_revision`.
- No additional document revision is inserted.
- Retrying that accepted event returns `retry`.

This reinforced the importance of testing persisted state and edge cases rather than relying only on successful HTTP responses.

## 16. Design trade-offs and remaining limitations

The solution deliberately prioritizes correctness and a reliable core workflow over additional infrastructure.

Current limitations:

- Company-level locking limits ingestion throughput for individual tenants.
- Supplier matching happens in Python after authorized current documents are retrieved, which would become inefficient at larger scale.
- The answer engine supports one question and a deterministic evidence format rather than arbitrary procurement queries.
- Historical event and revision records grow without an automated retention policy.
- Static bearer tokens require manual rotation.

### Most important remaining improvement

The most important remaining improvement is stronger database-level isolation.

Currently, tenant and document visibility are enforced by application queries, and the database connection role can access multiple tenants.

Before using this service with real confidential procurement data, I would introduce PostgreSQL row-level security, least-privilege runtime database credentials and separate migration credentials.

This would provide an additional security boundary if a future application query accidentally omitted a tenant or visibility filter.

I would then add integration tests specifically designed to verify those database-enforced isolation guarantees.

## 17. AI assistance disclosure

I used AI throughout the assignment as a development and learning assistant, including architecture discussions, implementation guidance, SQL queries, debugging, test development, and documentation.

I implemented and integrated the components in my local environment, reviewed the implementation, executed the automated tests, replayed the supplied fixture, built the Docker container and completed deployment and smoke testing.
