# Architecture

Updated every slice. Built so far (22 Dec 2026): the dataset command and its tables, the token check, both locks, opening a
document, the visitor's sandbox, the audit log, signing in and a plain page for two
employees, live on Vercel and Neon. The rest is planned.

```mermaid
flowchart LR
    V["Visitor<br/>signs in as an employee"] --> API["FastAPI<br/>verifies token"]
    API -->|"password stays on the server"| AUTH["Neon Auth<br/>15-minute token"]
    V -->|"signed cookie"| API
    API --> ACC["Access check and sandbox<br/>lock 1: app code"]
    ACC --> S["Hybrid search<br/>filters inside the query"]
    S <--> DB[("Neon Postgres<br/>lock 2: row level security")]
    BENCH["Benchmark files<br/>+ access_rules.yaml"] -->|"load_dataset, once"| DB
    S --> RR["Rerank"]
    RR --> ANS["Answer with citations<br/>or refusal"]
    API -.-> LOG["Audit log"]
    RR -.-> LLM["llm.py<br/>cache, pacing, spending cap"]
    ANS -.-> LLM
```
