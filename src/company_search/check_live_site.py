"""Checks the live site from outside, as every cast member. Uses up this network's sign-ins for 10 minutes; changes no data.

Run: uv run --env-file .env python -m company_search.check_live_site https://company-search-rag.vercel.app
"""

import json
import logging
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg

from company_search.database import owner_database_url
from company_search.settings import setting

log = logging.getLogger(__name__)

SAMPLE = 5
# More than the 30 sign-ins allowed per IP address in 10 minutes.
FORGED_SIGN_INS = 35
SECRETS = ("DATABASE_URL", "APP_DATABASE_URL", "NEON_AUTH_BASE_URL", "COOKIE_SECRET", "SIGN_IN_SECRET")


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
            "SELECT employee_id, document_id FROM document_readers WHERE employee_id = ANY(%s)", (list(cast.values()),)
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
        right = set(statuses["may read"]) == {200} and set(statuses["may not"]) == {404}
        return None if right else f"both locks, {role}"

    with ThreadPoolExecutor() as pool:
        problems += [problem for problem in pool.map(open_as, cast) if problem]
    if seconds:
        log.info(
            "Opening a document: median %.2f s, slowest %.2f s, of %d",
            statistics.median(seconds),
            max(seconds),
            len(seconds),
        )

    page = ask(site)[1]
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


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if problems := check(sys.argv[1].rstrip("/")):
        raise SystemExit("WRONG: " + "; ".join(problems))
    log.info("All right.")
