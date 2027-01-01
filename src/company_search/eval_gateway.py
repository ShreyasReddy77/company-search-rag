"""The gateway of everything that runs on the laptop, and of the final run on GitHub: its own key and its spending cap. Apart from
`llm.py`, so that raising the cap changes no file of the setup, and a run that stopped at it goes on without buying anything
again."""

from company_search.llm import Gateway
from company_search.settings import setting

# The live site has its own key and its own cap: the pot for visitors' questions, in llm.py.
SPENDING_CAP_RUPEES = 260.0


def gateway_from_settings(database_url: str) -> Gateway:
    return Gateway(
        database_url,
        setting("CLOUDFLARE_ACCOUNT_ID"),
        setting("CLOUDFLARE_API_TOKEN"),
        setting("AICREDITS_API_KEY"),
        spending_cap=SPENDING_CAP_RUPEES,
    )
