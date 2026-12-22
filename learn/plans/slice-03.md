# Slice 03 - Remove, restore and delete in a private sandbox (#4)

**What:** a visitor takes away an employee's access to a document, gives it back, or deletes the document. It applies on
the next request, only for that visitor, for at most 24 hours. Every open and change is written to an audit log.
**Why:** "does it stop the moment access is removed?" is half of the headline. The eval (#8) and asking (#9) use this.

```mermaid
flowchart LR
    B["Request"] --> C["Signed cookie<br/>which visitor?"]
    B --> T["Token<br/>which employee?"]
    C --> I["Set both inside<br/>this transaction"]
    T --> I
    I --> R["Lock 1 and lock 2:<br/>a reader, and not taken away<br/>in this visitor's sandbox"]
    R --> A["Open, remove, restore or delete"]
    A --> L["Audit log,<br/>same transaction"]
```

| Endpoint | Does | Reply |
|---|---|---|
| `DELETE /documents/{id}/access` | Takes away the signed-in employee's access | 204, or the usual 404 |
| `PUT /documents/{id}/access` | Undoes that removal | 204 if readable afterwards, else the same 404 |
| `DELETE /documents/{id}` | Deletes it for every employee in this sandbox | 204, or the same 404 |
| `GET /audit-log` | The newest 100 entries of this visitor | 200 |

## Tried before planning (22 Dec, on a throwaway copy of the real dataset, dropped afterwards)

The finished check, with its query, is in `NOTES.md` ("The sandbox"). It gives other numbers because it picks other changes.

| Check | Result |
|---|---|
| Lock 2 alone, all 168 employees, one sandbox with 2,000 removals and 500 deletions | 198,738 readable pairs shown, 0 too many, 0 missing |
| No visitor set | 0 documents: a forgotten visitor hides everything instead of ignoring removals |
| Writing into another visitor's sandbox, or a removal for another employee | Both refused by Postgres |
| Cleanup run as a new visitor | All 300 expired rows gone, 0 live rows of others |

## What gets built

| File | What |
|---|---|
| `migrations/0003_sandbox.sql` | `sandbox_changes` (visitor, document, employee; no employee = deleted for all) and `audit_log`; row level security on both; the sandbox added to lock 2 |
| `access.py` | The sandbox added to the one access rule; both identities set together, so neither can be forgotten; remove, restore, delete |
| `visitor.py` | Makes and reads the signed cookie |
| `api.py` | The four endpoints, the cookie, and the audit entry for opening too |
| `request_log.py` | A request ID on every log line and audit entry (B4) |

No new dependency: PyJWT, already here, signs the cookie.

## Options

| Part | Option | Good | Bad | Chosen? |
|---|---|---|---|---|
| Sandbox | A list of what is taken away | Can't grant anything: there is no way to write it down | - | Yes |
| | A copy of the reader list per visitor | One simple table to read | Up to 214,123 rows per visitor, and could grant | |
| 24 hours | In the signed cookie: after that you are a new visitor with an empty sandbox | Everything resets together (changes, audit list, later the cap); locks need no clock | Counts from the first visit, so a late change lasts less than 24 h | Yes |
| | Per change | Each lasts 24 h | Resets piece by piece; both locks must check the time | |
| Audit log | Site can add and read, never change or delete | A bug or a break-in through the site can't rewrite it | Grows; nothing removes old entries | Yes |

## Assumptions: say if any is wrong

1. **You can only change access for the employee you are signed in as**, and only for documents they can read. Naming
   someone else would let a visitor find out what others can read.
2. **A deletion can't be undone** before the 24-hour reset. Restore only undoes a removal, as the ticket says.
3. **The audit list is per visitor, not per employee:** it shows document IDs opened as any employee, never titles. It
   still needs a sign-in.
4. **Hidden and missing are both logged as "not found".** The app itself can't tell them apart, because of lock 2.
5. **The site and the API share one web address** (#5), so the cookie can be `SameSite=Strict`.
6. **Left for later:** reading the cookie secret from a setting (#5), old answers and follow-ups (#9), any limit on how many
   opens or changes a visitor makes (not in the spec; each one adds a row to the free database).

## Checks first (K2)

- The permission table gains the four endpoints; it still runs with both locks, lock 1 alone, and lock 2 alone.
- `test_removal_restore_and_deletion_apply_on_the_next_request`: with each lock on its own
- `test_a_sandbox_can_only_take_away`: restore on a hidden document, a missing one, and one another visitor removed
- `test_two_visitors_never_affect_each_other`: changes and audit lists
- `test_a_deleted_document_is_gone_for_every_employee_and_restore_does_not_bring_it_back`
- `test_sandbox_is_ignored_after_24_hours_and_expired_rows_go_on_the_next_change` (fake clock)
- `test_visitor_cookie_is_signed_httponly_secure_samesite`: forged, edited, expired and missing cookies get a new, empty
  sandbox; the cookie never changes the employee; it is also set on error replies
- `test_audit_log_records_every_field`, with hidden and missing entries looking the same, and refusals saved
- `test_app_role_cannot_bypass_or_change_access` gains: another visitor's sandbox, changing or deleting audit entries
- `test_every_log_line_has_the_request_id`, crashes included, and no token, cookie or IP address in any line
- One real run: the migration on the local dataset, then the first check above again.
