# Architecture

Updated every slice. Built so far (1 Jan 2027): the dataset command and its tables, the token check, both locks, opening a
document, the visitor's sandbox, the audit log, signing in and the page Waterline with its saved answers, the button that takes
access away, its panels and the box for own questions, live on Vercel and Neon. Also built and run with the real models: search, reranking, the model gateway, answers, and the eval with its prompt-only
version. Asking, with conversations, the caps and the pot, is live too. So is a visitor's own note, since 30 Dec (#15). That a note can
start from a PDF, with three samples and suggested questions, is built and live. The final run on GitHub was done once, on 1 Jan 2027, from the release `final-run-data`, and its report is saved. The scores on
the home page and the results page are built from that report (#12).

```mermaid
flowchart LR
    V["Visitor<br/>signs in as an employee"] --> API["FastAPI<br/>verifies token"]
    API -->|"password stays on the server"| AUTH["Neon Auth<br/>15-minute token"]
    V -->|"signed cookie"| API
    API --> ACC["Access check and sandbox<br/>lock 1: app code"]
    ACC --> S["Hybrid search<br/>filters inside the query"]
    API -->|"a question"| CAPS["Pot and daily caps<br/>looked at and counted<br/>before the first model call"]
    CAPS --> S
    PDF["A PDF, or one of three samples<br/>read in the visitor's browser,<br/>the file is never sent"] -->|"its text, which the visitor can change"| V
    API -->|"a note of the visitor's own:<br/>text and readers"| NOTE["Own note<br/>counted against its daily caps,<br/>then split and embedded"]
    NOTE -.->|"its passages as vectors"| LLM
    NOTE -->|"add_note in Postgres: document, readers<br/>and passages, all or nothing,<br/>only for this visitor, until the sandbox ends"| DB
    NOTE --> CLEAN["Clean-up, with each saved note or answered question<br/>deletes ended conversations and notes, and<br/>the saved model replies to their visitors' questions"]
    CONV --> CLEAN
    CLEAN --> DB
    API -.->|"after a sign-in: warm-up,<br/>both searches, no model"| S
    CONV["Conversation<br/>every used document checked again,<br/>on saving and on each read"] <--> DB
    CONV -->|"earlier questions, and answers<br/>that are still readable;<br/>nothing for a question that stands alone"| ANS
    ANS --> CONV
    S -.->|"question as a vector,<br/>beside the keyword search"| LLM
    S <--> DB[("Neon Postgres<br/>lock 2: row level security")]
    BENCH["Benchmark files<br/>+ access_rules.yaml"] -->|"load_dataset, once"| DB
    DB -->|"documents"| PASS["passages command<br/>splits, adds vectors"]
    PASS -->|"passages"| DB
    PASS -.-> LLM
    EVAL["run_eval, on the laptop,<br/>the final run on GitHub<br/>asks both versions"] --> S
    REL[("Release final-run-data<br/>dataset with vectors, calls so far")] --> TMP[("Throwaway Postgres on GitHub<br/>instead of Neon, for the final run")]
    TMP <--> EVAL
    TMP <-->|"eval_state: costs and replies,<br/>from one run to the next"| STATE[("State<br/>calls and records")]
    EVAL --> PO["Prompt-only version<br/>same search, reads everything,<br/>rules only in the prompt"]
    PO --> RR
    MAKE["starter_answers, on the laptop<br/>make, read, load"] --> S
    MAKE -->|"saved answers of the starter questions, with what<br/>Behind the answer shows (held-back documents too),<br/>shown only while every used document is readable"| DB
    EVAL -->|"one record per answer"| RUNS[("runs/*.jsonl")]
    RUNS -->|"regrade: a new file"| RUNS
    HAND["practice-by-hand.yaml"] --> REP
    RUNS -->|"the final run's two files"| SEALED["sealed_report<br/>right, safe and fast,<br/>and a list of answers to read"]
    READ["sealed-by-hand.yaml<br/>read by a person"] --> SEALED
    SEALED -->|"its saved report"| NUMBERS["page_results, on the laptop<br/>no model, no database"]
    RUNS -->|"the attacks and both pilots"| NUMBERS
    NUMBERS -->|"web/app/results.json,<br/>built into the page"| SCORES["Scores on the home page,<br/>and the results page"]
    RUNS --> REP["report<br/>leaks, wrongly blocked, GO or STOP"]
    S -->|"best 50 passages"| RR["Rerank<br/>its order and the searches' count the same,<br/>best 10 stay"]
    RR --> WHOLE["First 4 documents whole,<br/>read again behind both locks"]
    WHOLE --> ANS["Answer with citations<br/>or refusal"]
    EVID["practice_evidence.yaml<br/>the words behind each fact"] --> MEAS["measure_evidence<br/>is the answer given to the model?"]
    S --> MEAS
    API -.-> LOG["Audit log<br/>the page lists the visitor's own"]
    RR -.-> LLM["llm.py, the gateway<br/>cache, pacing, both limits,<br/>one clock per answer: stops it at 20 s on the site"]
    ANS -.-> LLM
    LLM <-->|"log, cache, what was used;<br/>on the site with a database user of its own"| DB
    LLM -.->|"beside the answer; the request<br/>ends when they are sent"| TRACE["Langfuse<br/>a trace per model call, no text"]
```
