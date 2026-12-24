# Architecture

Updated every slice. Built so far (24 Dec 2026): the dataset command and its tables, the token check, both locks, opening a
document, the visitor's sandbox, the audit log, signing in and a plain page for two
employees, live on Vercel and Neon. Also built and run with the real models in the pilot, but not on the site yet: search, reranking, the model
gateway, answers, and the eval with its prompt-only version. The rest is planned.

```mermaid
flowchart LR
    V["Visitor<br/>signs in as an employee"] --> API["FastAPI<br/>verifies token"]
    API -->|"password stays on the server"| AUTH["Neon Auth<br/>15-minute token"]
    V -->|"signed cookie"| API
    API --> ACC["Access check and sandbox<br/>lock 1: app code"]
    ACC --> S["Hybrid search<br/>filters inside the query"]
    S -.->|"question as a vector,<br/>beside the keyword search"| LLM
    S <--> DB[("Neon Postgres<br/>lock 2: row level security")]
    BENCH["Benchmark files<br/>+ access_rules.yaml"] -->|"load_dataset, once"| DB
    DB -->|"documents"| PASS["passages command<br/>splits, adds vectors"]
    PASS -->|"passages"| DB
    PASS -.-> LLM
    EVAL["run_eval, on the laptop<br/>asks both versions"] --> S
    EVAL --> PO["Prompt-only version<br/>same search, reads everything,<br/>rules only in the prompt"]
    PO --> RR
    EVAL -->|"one record per answer"| RUNS[("runs/*.jsonl")]
    RUNS -->|"regrade: a new file"| RUNS
    HAND["practice-by-hand.yaml"] --> REP
    RUNS --> REP["report<br/>leaks, wrongly blocked, GO or STOP"]
    S -->|"best 50 passages"| RR["Rerank<br/>its order and the searches' count the same,<br/>best 10 stay"]
    RR --> WHOLE["First 4 documents whole,<br/>read again behind both locks"]
    WHOLE --> ANS["Answer with citations<br/>or refusal"]
    EVID["practice_evidence.yaml<br/>the words behind each fact"] --> MEAS["measure_evidence<br/>is the answer given to the model?"]
    S --> MEAS
    API -.-> LOG["Audit log"]
    RR -.-> LLM["llm.py, the gateway<br/>cache, pacing, both limits,<br/>one clock per answer: stops it at 20 s on the site"]
    ANS -.-> LLM
    LLM <-->|"log, cache, what was used"| DB
    LLM -.->|"beside the answer, nobody waits"| TRACE["Langfuse<br/>a trace per model call, no text"]
```
