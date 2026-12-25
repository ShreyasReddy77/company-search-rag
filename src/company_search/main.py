"""What the live site runs: the API under `/api`, with its settings from the environment."""

from starlette.applications import Starlette
from starlette.routing import Mount

from company_search.api import create_app
from company_search.llm import live_gateway
from company_search.settings import secret_setting, setting

app = Starlette(
    routes=[
        Mount(
            "/api",
            create_app(
                setting("APP_DATABASE_URL"),
                setting("NEON_AUTH_BASE_URL"),
                secret_setting("COOKIE_SECRET"),
                secret_setting("SIGN_IN_SECRET"),
                live_gateway(),
            ),
        )
    ]
)
