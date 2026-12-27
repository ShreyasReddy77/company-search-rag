"""Counts the answers of a day, 10 for one visitor and 50 for all of them. Hides that both counts go up in one step or not at
all, however many ask at the same moment."""

import math
from datetime import UTC, datetime, time, timedelta

import psycopg

ANSWERS_PER_VISITOR = 10
ANSWERS_FOR_ALL = 50
# Its row in `answer_counts`; a visitor's ID is never empty.
EVERYBODY = ""


class CapReachedError(Exception):
    """Nothing was counted, as long as the caller's transaction ends with this error."""


def count_answer(connection: psycopg.Connection, visitor_id: str, now: datetime) -> None:
    """Call it before the first model call, in a transaction of its own: until that ends, everybody else's count waits."""
    day = now.astimezone(UTC).date()
    # One statement, so that Postgres looks at each count and raises it while nobody else can.
    [(visitor_counted, all_counted)] = connection.execute(
        """
        WITH visitor AS (
            INSERT INTO answer_counts AS saved VALUES (%(day)s, %(visitor_id)s, 1)
            ON CONFLICT (day, visitor_id) DO UPDATE SET answers = saved.answers + 1 WHERE saved.answers < %(per_visitor)s
            RETURNING 1
        ), everybody AS (
            INSERT INTO answer_counts AS saved SELECT %(day)s, %(everybody)s, 1 FROM visitor
            ON CONFLICT (day, visitor_id) DO UPDATE SET answers = saved.answers + 1 WHERE saved.answers < %(for_all)s
            RETURNING 1
        )
        SELECT EXISTS (SELECT 1 FROM visitor), EXISTS (SELECT 1 FROM everybody)
        """,
        {
            "day": day,
            "visitor_id": visitor_id,
            "everybody": EVERYBODY,
            "per_visitor": ANSWERS_PER_VISITOR,
            "for_all": ANSWERS_FOR_ALL,
        },
    ).fetchall()
    if not visitor_counted:
        raise CapReachedError(
            f"You have used your {ANSWERS_PER_VISITOR} answers for today. A question to both employees uses two."
            " Please come back tomorrow."
        )
    if not all_counted:
        raise CapReachedError(
            f"Today's {ANSWERS_FOR_ALL} answers for all visitors are used up. Please come back tomorrow."
        )
    # Around midnight, a question of the day before may still hold its row and wait for ours: it is skipped, not waited for.
    connection.execute(
        "DELETE FROM answer_counts WHERE (day, visitor_id) IN"
        " (SELECT day, visitor_id FROM answer_counts WHERE day < %s FOR UPDATE SKIP LOCKED)",
        (day,),
    )


def seconds_until_tomorrow(now: datetime) -> int:
    """Until 00:00 UTC, when our caps and Cloudflare's free day start again."""
    today = now.astimezone(UTC)
    midnight = datetime.combine(today.date() + timedelta(days=1), time(), UTC)
    return math.ceil((midnight - today).total_seconds())
