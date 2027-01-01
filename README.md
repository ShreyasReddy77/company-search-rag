# Company Search

One search box over a company's email, chat and documents, where everyone gets answers only from what they may read:
of 150 answers to people without access, 1 was counted as a leak.

**Try it:** [open the live page](https://company-search-rag.vercel.app). No account or password needed: it opens with two employees
signed in, and picking another name signs you in as that person. Press "Take away Laura's access" and watch the answer change.

[![Two employees ask the same question and get different answers](docs/waterline.jpg)](https://company-search-rag.vercel.app)

## Results

510 tests, each run once (360 questions, 150 of them asked again without access):

- **Right:** 262 of 340 answers gave every fact.
- **Safe:** 1 of 150 answers to people without access counted as a leak, and 9 of 340 answers were refused to people with access.
- **Fast:** 502 of 510 answers came within 10 seconds, on the test computer.
- **Attacked:** 0 of 30 tricks got a hidden answer out. The same AI with the rules only in its instructions leaked in 2 of 30.

The leak counts because a person read it as one. The AI that built this looked again and found no hidden fact in it. All counts, the
commands behind them and where it is weak: [the results page](https://company-search-rag.vercel.app/results).

## How it works

```mermaid
flowchart LR
    Q["Question,<br/>asked as an employee"] --> L1["Lock 1: our query finds<br/>only what they may read"]
    L1 --> L2[("Lock 2: the database<br/>checks it again")]
    L2 --> AI["The AI answers from<br/>these documents only"]
    AI --> C["Sources checked,<br/>access checked once more"]
    C --> A["Answer, or<br/>“I couldn't find that”"]
```

The AI can't tell what it was never given. Taking access away works from the next question on, for old answers too.

## Limits

- The company, Redwood Inference, and its people are made up. The data has no access rules, so
  [we assigned most of them](docs/HOW-IT-WORKS.md#who-may-read-what).
- A second AI judged right and wrong. A person read only some answers, to look for leaks. A count of 0 does not mean never.
- Your own questions are limited: 10 answers a day for each visitor, 50 for all, until a small prepaid budget is used up. The ready
  questions go on working after that.

## Credits

- Data: [EnterpriseRAG-Bench](https://github.com/onyx-dot-app/EnterpriseRAG-Bench) by Onyx (MIT), synthetic.
- The problem idea comes from [codeforstartups](https://github.com/codeforstartups/enterprise-ai-agentic-projects). No code is copied from it.

## More

[How it works, in detail, and how to build it](docs/HOW-IT-WORKS.md) · [What was tried and what did not work](NOTES.md) ·
[Security review](docs/REVIEW.md) · [Decisions](learn/DECISIONS.md) · [Specification](SPEC.md)
