# Architecture

Updated every slice. Built so far (22 Dec 2026): the dataset command and its tables, the token check, both locks, opening a
document, the visitor's sandbox, the audit log, signing in and a plain page for two
employees, live on Vercel and Neon. Also built, but only tested with fake models and not on the site yet: search, reranking and the
model gateway. The rest is planned.

```mermaid
flowchart LR
    V["Visitor<br/>signs in as an employee"] --> API["FastAPI<br/>verifies token"]
    API -->|"password stays on the server"| AUTH["Neon Auth<br/>15-minute token"]
    V -->|"signed cookie"| API
    API --> ACC["Access check and sandbox<br/>lock 1: app code"]
    ACC --> S["Hybrid search<br/>filters inside the query"]
    S -.->|"question as a vector"| LLM
    S <--> DB[("Neon Postgres<br/>lock 2: row level security")]
    BENCH["Benchmark files<br/>+ access_rules.yaml"] -->|"load_dataset, once"| DB
    DB -->|"documents"| PASS["passages command<br/>splits, later adds vectors"]
    PASS -->|"passages"| DB
    PASS -.-> LLM
    S -->|"best 50 passages"| RR["Rerank to 10"]
    RR --> ANS["Answer with citations<br/>or refusal"]
    API -.-> LOG["Audit log"]
    RR -.-> LLM["llm.py, the gateway<br/>cache, pacing, both limits"]
    ANS -.-> LLM
    LLM <-->|"log, cache, what was used"| DB
```
