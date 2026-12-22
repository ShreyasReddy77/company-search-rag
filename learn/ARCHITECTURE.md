# Architecture

Planned shape (22 Dec 2026, nothing built yet). Updated every slice.

```mermaid
flowchart LR
    V["Visitor<br/>signs in as an employee"] --> AUTH["Neon Auth<br/>15-minute token"]
    AUTH --> API["FastAPI<br/>verifies token"]
    API --> ACC["Access check<br/>lock 1: app code"]
    ACC --> S["Hybrid search<br/>filters inside the query"]
    S <--> DB[("Neon Postgres<br/>lock 2: row level security")]
    S --> RR["Rerank"]
    RR --> ANS["Answer with citations<br/>or refusal"]
    API -.-> LOG["Audit log"]
    RR -.-> LLM["llm.py<br/>cache, pacing, Rs 0 cap"]
    ANS -.-> LLM
```
