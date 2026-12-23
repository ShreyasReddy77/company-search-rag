"""Runs the same work on many items, several at once. Hides the threads and what happens to the rest after an error."""

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed


def side_by_side[Item](work: Callable[[Item], None], items: Iterable[Item], at_once: int) -> None:
    """After the first error nothing new starts, what is under way finishes, and the error is raised."""
    pool = ThreadPoolExecutor(at_once)
    try:
        for done in as_completed([pool.submit(work, item) for item in items]):
            done.result()
    finally:
        pool.shutdown(cancel_futures=True)
