"""What the live site runs: the API under `/api`, with its settings from the environment."""

import time

# For a day, to find out why a new instance sometimes needs 8 to 20 seconds: the times of its start, in every reply.
_loading_at = time.time()

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.middleware import Middleware
from starlette.routing import Mount
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from company_search.api import create_app
from company_search.llm import live_gateway
from company_search.settings import secret_setting, setting

_loaded_at = time.time()


class StartTimes:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        received_at = time.time()

        async def send_with_times(message: Message) -> None:
            if message["type"] == "http.response.start":
                times = (_loading_at, _loaded_at, _ready_at, received_at, time.time())
                MutableHeaders(scope=message)["X-Start-Times"] = " ".join(f"{one:.3f}" for one in times)
            await send(message)

        await self._app(scope, receive, send_with_times)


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
    ],
    middleware=[Middleware(StartTimes)],
)
_ready_at = time.time()
