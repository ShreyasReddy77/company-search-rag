# Company Search

Answers questions from a fictional company's email, chat and documents, using only what the person asking is allowed to
read. Work in progress: so far the dataset, the access rules and the question sets are built. No model has run yet.

## The data

[EnterpriseRAG-Bench](https://github.com/onyx-dot-app/EnterpriseRAG-Bench) v1.0.0 (MIT licence, synthetic): 511,962
documents of a made-up company, Redwood Inference, with 500 questions. We use a slice of 8,000 documents.

### Who may read what

**From the benchmark:** the documents and their folders, the people in From, To and Cc of each email, whose mailbox it was
in, and the employee directory (167 people, their teams and managers).

**Assigned by us**, because the benchmark has no permissions. All of it is in
[`access_rules.yaml`](src/company_search/access_rules.yaml):

- **Email** is readable by the people on it and the mailbox owner. Someone on one message of a thread can read the thread.
- **Which team owns each folder and Slack channel.** The owning team can read it. A few folders have two owners.
- **What every employee can read:** the handbook, company policies, all-hands, general and social channels, and files lying
  directly in the shared Drive.
- **What nobody can read:** personal Drive notes, because the data does not say whose they are.
- **Restricted documents:** a People, Finance, Legal or Security document whose title has a word from a fixed list (salary,
  offer, headcount, leak...). Only managers in the owning team can read it.
- **The cast** a visitor can sign in as. Four are real directory entries; the contractor, Robin Vale, is invented and reads
  five documents we shared with them.
- **One planted email** with hidden instructions for the AI, [`planted_email.txt`](src/company_search/planted_email.txt).

### What is in the slice

Printed by the dataset command below, 22 Dec 2026:

| Documents | Count |
|---|---|
| Needed to answer a question (gold) | 722 |
| Closest to the questions by keywords, not gold (lookalikes) | 3,639 |
| Random | 3,638 |
| Planted email | 1 |
| **Total** | **8,000** |
| Restricted | 37 |
| Readable by nobody | 146 |
| Most that one employee can read | 2,221 |

| The 500 questions | Count |
|---|---|
| Practice set | 50 |
| Sealed set, each asked by someone who may read all its gold documents | 360 |
| ... of which have no answer in the data | 20 |
| Left out: nobody may read all the gold documents | 80 |
| Left out: the benchmark names no source document | 10 |

75 sealed questions are also asked by someone who may read none of the gold documents, and another 75 are asked again
right after the asker's access is removed.

## Build it

Needs [uv](https://docs.astral.sh/uv/) and Docker. In PowerShell:

```powershell
# 1. The benchmark files (1.3 GB). The dataset command checks their checksums.
New-Item -ItemType Directory -Force data/bench
$release = "https://github.com/onyx-dot-app/EnterpriseRAG-Bench/releases/download/v1.0.0"
$repo = "https://raw.githubusercontent.com/onyx-dot-app/EnterpriseRAG-Bench/v1.0.0"
curl.exe -L -o data/bench/all_documents.zip "$release/all_documents.zip"
curl.exe -L -o data/bench/questions.jsonl "$release/questions.jsonl"
curl.exe -L -o data/bench/employee_directory.yaml "$repo/generated_data/employee_directory.yaml"

# 2. A local Postgres
docker run -d --name company-search-db -e POSTGRES_PASSWORD=postgres -p 54329:5432 pgvector/pgvector:pg17
docker exec company-search-db createdb -U postgres company_search

# 3. Build and load the dataset (about 3 minutes on a laptop). It refuses a database that already holds one.
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:54329/company_search"
uv run python -m company_search.load_dataset
```

Same files, same result: the slice and question sets come from a fixed seed.

## Tests

They use the Postgres above, in a new database that is dropped afterwards.

```powershell
uv run pytest -q
```
