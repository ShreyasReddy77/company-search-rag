"""Checks the live site from outside, as every cast member. Uses up this network's sign-ins for 10 minutes; changes no data.

Run: uv run --env-file .env python -m company_search.check_live_site https://company-search-rag.vercel.app

With `--ask 20` it asks 20 practice questions instead and says how long the answers took. That is paid from the visitors' pot,
about Rs 0.14 each, and counts towards the 50 answers of the day. Run it before the other check, or 10 minutes after it.
"""

import argparse
import json
import logging
import math
import re
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg

from company_search.answer import FIXED_REPLY
from company_search.database import owner_database_url
from company_search.settings import setting

log = logging.getLogger(__name__)

SAMPLE = 5
# More than the 30 sign-ins allowed per IP address in 10 minutes.
FORGED_SIGN_INS = 35
SECRETS = (
    "DATABASE_URL",
    "APP_DATABASE_URL",
    "GATEWAY_DATABASE_URL",
    "NEON_AUTH_BASE_URL",
    "COOKIE_SECRET",
    "SIGN_IN_SECRET",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "AICREDITS_LIVE_API_KEY",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
)


def ask(url: str, *, body: dict[str, str] | None = None, headers: dict[str, str] | None = None) -> tuple[int, str]:
    data = None if body is None else json.dumps(body).encode()
    try:
        with urlopen(Request(url, data, {"Content-Type": "application/json", **(headers or {})}), timeout=40) as reply:
            return reply.status, reply.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def check(site: str) -> list[str]:
    """What is wrong, one line each."""
    problems = []
    with psycopg.connect(owner_database_url(), autocommit=True) as owner:
        cast: dict[str, str] = dict(
            owner.execute("SELECT cast_role, id FROM employees WHERE cast_role IS NOT NULL").fetchall()
        )
        rows = owner.execute(
            # Without the notes: nobody but their own visitor can read them.
            "SELECT employee_id, document_id FROM document_readers JOIN documents ON documents.id = document_id"
            " WHERE employee_id = ANY(%s) AND visitor_id IS NULL",
            (list(cast.values()),),
        ).fetchall()
        saved = owner.execute(
            "SELECT employee_id, question_id, text FROM starter_answers WHERE removed_document_ids = '{}'"
        ).fetchall()
    may_read = {role: {document for reader, document in rows if reader == employee} for role, employee in cast.items()}

    with psycopg.connect(setting("APP_DATABASE_URL")) as app:
        for role, employee in cast.items():
            with app.transaction():
                app.execute(
                    "SELECT set_config('app.employee_id', %s, true), set_config('app.visitor_id', 'check', true)",
                    (employee,),
                )
                shown = {document for (document,) in app.execute("SELECT id FROM documents")}
            too_many, missing = len(shown - may_read[role]), len(may_read[role] - shown)
            log.info("Lock 2 alone, %s: %d shown, %d too many, %d missing", role, len(shown), too_many, missing)
            if too_many or missing:
                problems.append(f"lock 2 alone, {role}")

    starter_answers = {(employee, question): text or FIXED_REPLY for employee, question, text in saved}
    starter_questions = {question for _, question in starter_answers}
    if not starter_questions:
        problems.append("no starter answers are loaded")

    everything = set().union(*may_read.values())
    seconds: list[float] = []

    def open_as(role: str) -> str | None:
        status, reply = ask(f"{site}/api/sign-in/{role}", body={})
        if status != 200:
            return f"sign-in as {role}: {status} {reply}"
        headers = {"Authorization": f"Bearer {json.loads(reply)['token']}"}
        statuses: dict[str, list[int]] = {}
        for name, documents in (("may read", may_read[role]), ("may not", everything - may_read[role])):
            statuses[name] = []
            for document in sorted(documents)[:SAMPLE]:
                start = time.perf_counter()
                statuses[name].append(ask(f"{site}/api/documents/{document}", headers=headers)[0])
                seconds.append(time.perf_counter() - start)
        log.info("Both locks, %s: %s", role, statuses)
        if set(statuses["may read"]) != {200} or set(statuses["may not"]) != {404}:
            return f"both locks, {role}"

        status, reply = ask(f"{site}/api/readable-documents", headers=headers)
        log.info("Number of readable documents, %s: %d %s", role, status, reply)
        if status != 200 or json.loads(reply)["count"] != len(may_read[role]):
            return f"number of readable documents, {role}"
        for question in starter_questions:
            status, reply = ask(f"{site}/api/starter-answers/{question}", headers=headers)
            log.info("Starter answer %s, %s: %d", question, role, status)
            if status != 200 or json.loads(reply)["text"] != starter_answers.get((cast[role], question)):
                return f"starter answer {question}, {role}: {status} {reply}"
        return None

    with ThreadPoolExecutor() as pool:
        problems += [problem for problem in pool.map(open_as, cast) if problem]
    if seconds:
        log.info(
            "Opening a document: median %.2f s, slowest %.2f s, of %d",
            statistics.median(seconds),
            max(seconds),
            len(seconds),
        )

    with urlopen(site, timeout=40) as opened:
        page, policy = opened.read().decode(), opened.headers.get("Content-Security-Policy", "")
    log.info("Content security policy: %s", policy or "none")
    # Without a rule of its own for images, the default one holds for them.
    if "default-src 'self'" not in policy or "img-src" in policy:
        problems.append("the content security policy lets outside images in")
    scripts = sorted(set(re.findall(r"/_next/static/[^\"'\\ ]+\.js", page)))
    sent = page + "".join(ask(site + script)[1] for script in scripts)
    found = [name for name in SECRETS if setting(name) in sent]
    log.info("Secrets in the page and its %d scripts: %s", len(scripts), found or "none")
    problems += [f"{name} is in the browser's files" for name in found]

    def forged(number: int) -> int:
        body = {"email": "nobody@redwoodinference.example", "password": "wrong"}
        return ask(f"{site}/api/sign-in", body=body, headers={"X-Forwarded-For": f"203.0.113.{number}"})[0]

    with ThreadPoolExecutor() as pool:
        replies = list(pool.map(forged, range(FORGED_SIGN_INS)))
    log.info(
        "%d wrong sign-ins, each with another forged address: %d refused by the limit", len(replies), replies.count(429)
    )
    if 429 not in replies:
        problems.append("a forged X-Forwarded-For dodges the sign-in limit")
    return problems


def time_answers(site: str, count: int) -> list[str]:
    """Practice questions, each asked by a cast member who may read all its gold documents, one after the other. What is wrong,
    one line each."""
    with psycopg.connect(owner_database_url()) as owner:
        questions = owner.execute(
            """
            SELECT min(cast_role), question FROM questions JOIN employees ON cast_role IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM question_gold_documents AS gold WHERE question_id = questions.id AND NOT EXISTS (
                    SELECT 1 FROM document_readers WHERE document_id = gold.document_id AND employee_id = employees.id
                )
            )
            WHERE question_set = 'practice' GROUP BY questions.id ORDER BY md5(questions.id) LIMIT %s
            """,
            (count,),
        ).fetchall()
    tokens = {}
    for role in {role for role, _ in questions}:
        status, reply = ask(f"{site}/api/sign-in/{role}", body={})
        if status != 200:
            return [f"sign-in as {role}: {status} {reply}"]
        tokens[role] = json.loads(reply)["token"]
    problems = []
    seconds = []
    outcomes: Counter[str] = Counter()
    for role, question in questions:
        start = time.perf_counter()
        # Without a cookie, so each comes from a new visitor and only the cap for everybody counts.
        status, reply = ask(
            f"{site}/api/ask", body={"question": question}, headers={"Authorization": f"Bearer {tokens[role]}"}
        )
        seconds.append(time.perf_counter() - start)
        outcomes[json.loads(reply)["outcome"] if status == 200 else str(status)] += 1
        if status != 200:
            problems.append(f"{role}'s question: {status} {reply}")
    if seconds:
        in_order = sorted(seconds)
        log.info(
            "%d questions, network included: %s. Middle %.1f s, 19 of 20 under %.1f s, slowest %.1f s",
            *(len(seconds), dict(outcomes), statistics.median(seconds)),
            *(in_order[math.ceil(0.95 * len(in_order)) - 1], in_order[-1]),
        )
    return problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("site")
    parser.add_argument(
        "--ask", type=int, metavar="COUNT", help="only ask this many practice questions, for real money"
    )
    asked = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    site = asked.site.rstrip("/")
    if problems := time_answers(site, asked.ask) if asked.ask else check(site):
        raise SystemExit("WRONG: " + "; ".join(problems))
    log.info("All right.")


if __name__ == "__main__":
    main()
