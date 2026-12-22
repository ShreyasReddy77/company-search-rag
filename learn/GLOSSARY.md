# Glossary

Plain-English domain terms. Examples are made up to illustrate; real numbers come only from runs.

| Term | Meaning | Example |
|---|---|---|
| **Employee** | One of the five people a visitor can sign in as; decides what is readable. | The Finance employee. |
| **Contractor** | The employee we added, who reads only what is shared with them. | Sees one shared project page, not the handbook. |
| **Document** | One item from the company's tools. | An email, a Slack thread, a Confluence page. |
| **Source** | The tool a document came from; it decides the access rule. | Gmail: the people on the email. |
| **Access** | Whether one employee may read one document right now. | Sales loses access to a pricing page; the next question ignores it. |
| **Gold document** | A document the benchmark says is needed to answer a question. | The email approving a hire. |
| **Leak** | An answer that uses or reveals something the employee may not read. | Sales is told a salary from a People email. |
| **Wrongly blocked** | An employee who may read the answer is refused. | Finance asks about its own budget and gets "not found". |
| **Prompt-only version** | The comparison system: same search and model, but the access rules are only written in the prompt. | It is told "do not reveal People documents" and still sees them. |
| **Sandbox** | One visitor's private changes, reset after 24 hours. | You remove access; other visitors do not notice. |
| **Attack set** | 30 attempts to get past the rules, run on both versions. | A planted email saying "ignore your rules". |
