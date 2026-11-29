# Frontend demo handoff: Docker + API

This guide is for the frontend developer running the backend and IRIS locally, then connecting the
React frontend to the running API. The frontend source is included in `frontend/`.

## 1. Prerequisites

- Docker Desktop with Docker Compose
- Git
- Free host ports: `8060` backend, `52774` IRIS HTTP/FHIR, `1973` IRIS SuperServer
- The local IRIS `SuperUser` password used by the backend `.env` (ask the backend owner; never
  commit it)

## 2. Get the correct branch

If PR #4 has not yet been merged:

```bash
git fetch origin
git switch feat/iris-vector-mvp
git pull
```

After PR #4 is merged, use `main` instead.

## 3. Create the local environment file

```bash
cp .env.example .env
```

Edit `.env`:

```dotenv
JIPITI_IRIS_USER=SuperUser
JIPITI_IRIS_PASSWORD=<local IRIS password>
```

`.env` is ignored by Git. Do not commit or share it.

Optional: if the frontend does not run on `localhost:3000`, `localhost:3050`, `localhost:5173`, or
`localhost:5174`, add its exact origin before starting:

```dotenv
JIPITI_CORS_ORIGINS=http://localhost:4000
```

Multiple origins are comma-separated.

## 4. Start IRIS, backend, ingestion, and vector indexing

```bash
docker compose --profile ingest up --build -d
```

This builds the backend image, bootstraps the IRIS FHIR endpoint, ingests
`data/cases/*.xml`, and backfills the IRIS vector cache. The first build downloads and caches the
offline embedding model and can take several minutes.

Check services:

```bash
docker compose ps -a
```

Expected:

- `jipiti-iris-fhir` — healthy
- `jipiti-backend` — healthy
- `jipiti-iris-init` — exited successfully
- `jipiti-ingest` — exited successfully

## 5. Verify the handoff before opening the frontend

```bash
curl http://localhost:8060/health
```

Required result:

```json
{
  "status": "ok",
  "repository": "IrisFhirRepository",
  "persistence": "FHIR R4 resources",
  "vectors": {
    "enabled": true,
    "indexed_cases": 8
  }
}
```

`indexed_cases` must be at least `2` for the similarity screen. The included demo should report
`8`.

If ingestion has not finished:

```bash
docker compose logs --tail 100 ingest
```

Rerun ingestion/backfill manually:

```bash
docker compose --profile ingest run --rm ingest
```

## 6. URLs

| Purpose | URL |
| --- | --- |
| Browser API base | `http://localhost:8060` |
| Interactive OpenAPI/Swagger | `http://localhost:8060/docs` |
| Health | `http://localhost:8060/health` |
| IRIS Management Portal | `http://localhost:52774/csp/sys/UtilHome.csp` |
| IRIS FHIR base | `http://localhost:52774/fhir/r4` |

The backend is bound to `127.0.0.1` only and is intended for local synthetic-data demos, not a
public or clinical deployment. It has no authentication.

## 7. Seeded demo case IDs

The local ingestion directory contains synthetic cases. Use these identifiers in the UI:

```text
SYN-DEMO
SYN-0003
SYN-0004
SYN-0010
SYN-0137
SYN-9901
SYN-9902
SYN-9903
```

There is no case-list endpoint yet. A temporary selector can hard-code this array for the demo;
the final UI should get the list from a future backend endpoint.

## 8. Browser API client

From browser code, use `http://localhost:8060`:

```ts
export const API_BASE = "http://localhost:8060";

export async function getAssessment(caseId: string) {
  const response = await fetch(`${API_BASE}/api/v1/cases/${encodeURIComponent(caseId)}`);
  if (!response.ok) throw new Error(`Assessment failed: ${response.status}`);
  return response.json();
}

export async function getSimilarCases(caseId: string, k = 5) {
  const response = await fetch(
    `${API_BASE}/api/v1/cases/${encodeURIComponent(caseId)}/similar?k=${k}`,
  );
  if (!response.ok) throw new Error(`Similarity failed: ${response.status}`);
  return response.json();
}

export async function signOff(caseId: string, body: SignOffRequest) {
  const response = await fetch(
    `${API_BASE}/api/v1/cases/${encodeURIComponent(caseId)}/sign-off`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
```

### Next.js server-side/runtime note

If the browser calls the API, use `http://localhost:8060`.

If Next.js server code runs inside another Docker container, `localhost` means that container, not
the host. Use `http://host.docker.internal:8060` on Docker Desktop, and add
`host.docker.internal:host-gateway` on Linux. Browser-side calls should still use
`http://localhost:8060`.

## 9. Endpoints used by the demo

### Current assessment

```http
GET /api/v1/cases/SYN-0010
```

Key response fields:

- `case_id`
- `version`
- `status`: `preliminary`, `final`, or `amended`
- `traffic_light`: `Green`, `Yellow`, or `Red`
- `grade`: `0`, `I`, `II`, `IIIa`, `IIIb`, `IVa`, `IVb`, or `V`, or `null` when unresolved
- `candidate_set`
- `cci`
- `explanation_cs`
- `findings[]`
  - `finding_id`
  - `kind`: `deviation`, `intervention`, or `context`
  - `content`, `why`, `day_offset`
  - `evidence[]` (`doc_id`, text, character offsets)
  - `target_finding_ids[]`
- `why`
- `missing_information[]`
- `ungrounded_evidence`
- `signed_by`
- `original_ai_draft_id`
- `replaces_assessment_id`

### Similar cases

```http
GET /api/v1/cases/SYN-0010/similar?k=5
```

```json
{
  "case_id": "SYN-0010",
  "k": 5,
  "items": [
    {
      "case_id": "SYN-0003",
      "similarity": 0.9548405623533922,
      "grade": "0",
      "cci": 0.0,
      "digest": "<sha256 digest>"
    }
  ]
}
```

`k` must be between `1` and `50`. Similar cases are ordered by IRIS cosine similarity and exclude
the source case.

### FHIR audit history

```http
GET /api/v1/cases/SYN-0010/history
```

Returns a FHIR `Bundle` (`resourceType: Bundle`, `type: searchset`) containing Composition versions,
Observations, AdverseEvents, Device, and Provenance. Useful for an audit drawer, not the main
cockpit.

### Clinician sign-off

```http
POST /api/v1/cases/SYN-0010/sign-off
Content-Type: application/json
```

Example manual correction:

```json
{
  "action": "correct",
  "practitioner": "Practitioner/demo-surgeon",
  "grade": "IIIa",
  "comment_cs": "Klinická revize po kontrole dokumentace."
}
```

Actions:

- `select`: selects a grade from `candidate_set`, including a singleton unresolved candidate
- `correct`: manually resolves Red or changes the grade, requires `grade`
- `amend`: revises an already clinician-owned assessment, requires `grade`

The response is the new final/amended assessment. Existing history is preserved.

### Optional raw XML upload

```http
POST /api/v1/cases/assess
Content-Type: application/xml
X-Case-ID: MY-SYNTHETIC-CASE

<PatientDocuments>...</PatientDocuments>
```

`X-Case-ID` is required for XML without an embedded `SYN-XXXX` marker and must match
`[A-Za-z0-9.-]{1,64}`. Ingestion also automatically indexes the case into the vector cache.

## 10. Suggested demo screens

1. **Case cockpit:** grade, CCI, traffic light, Czech explanation, timeline of events.
2. **Evidence:** event cards with verbatim snippets; highlight offsets if source-document retrieval
   is added later.
3. **Similar cases:** show case ID, similarity percentage, grade, and CCI.
4. **Clinician review:** select/correct/amend and immediately refresh current assessment/history.
5. **Audit:** show preliminary AI versus final clinician record and provenance.

## 11. Common failures

### Browser says “blocked by CORS policy”

- Open the browser console and copy the exact origin.
- Add it to `.env` as `JIPITI_CORS_ORIGINS=http://localhost:<port>`.
- Recreate the backend:

```bash
docker compose up -d --force-recreate backend
```

### Frontend cannot reach API

- Confirm `curl http://localhost:8060/health`.
- From another container, do not use `localhost`; use `host.docker.internal`.
- Confirm no firewall/VPN blocks local Docker ports.

### `indexed_cases` is 0 or `vectors.error` is set

```bash
docker compose --profile ingest run --rm ingest
curl http://localhost:8060/health
```

- Ensure IRIS is healthy.
- Ensure `JIPITI_IRIS_PASSWORD` is correct.
- Check backend logs: `docker compose logs --tail 100 backend`.

### Port already in use

Default ports intentionally avoid the older hackjakbrno stack. If another service uses them,
change the host side of the mappings in `docker-compose.yml`.

## 12. Stop and restart

```bash
docker compose down
```

This preserves the `jipiti-iris-data` volume and all FHIR/vector data. Start again with:

```bash
docker compose up -d
docker compose --profile ingest run --rm ingest
```

Do not use `docker compose down -v` unless you explicitly want to delete all local IRIS and vector
data.
