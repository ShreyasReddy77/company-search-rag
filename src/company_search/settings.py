"""Reads settings from the environment. A missing one stops the program with its name (B3)."""

import os

from company_search.visitor import MIN_SECRET_BYTES


def setting(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set.")
    return value


def secret_setting(name: str) -> str:
    value = setting(name)
    if len(value.encode()) < MIN_SECRET_BYTES:
        raise SystemExit(f"{name} must be at least {MIN_SECRET_BYTES} bytes.")
    return value
