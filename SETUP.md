# Setup: the steps only you can do

All free; none should ask for a card. If a page asks for one or offers a paid plan, stop and tell Claude. Never paste a
key into a chat, a commit or a screenshot.

## 1. GitHub repo

```powershell
cd C:\Company-Search
gh repo create company-search-rag --public --source . --push
```

## 2. Matt Pocock skills

In Claude Code, inside `C:\Company-Search`, run `/setup-matt-pocock-skills`. Domain docs live in `learn/`, as in Tally.

## 3. Keys (needed only when the pilot starts, after Tally's final test run)

```powershell
Copy-Item .env.example .env
notepad .env
```

- **Cloudflare:** free account at https://dash.cloudflare.com, no card. Copy the account ID, then create an API token
  that can only use Workers AI.
- **Munito:** same account as Tally (never a second one). Create a second key named `company-search`.
- **Gemini:** same no-billing `tally` project in https://aistudio.google.com. Create a second key there.

Then add the same four values as repository secrets, for the eval workflow:

```powershell
gh secret set CLOUDFLARE_ACCOUNT_ID
gh secret set CLOUDFLARE_API_TOKEN
gh secret set MUNITO_API_KEY
gh secret set GEMINI_API_KEY
```

Neon, Vercel and Langfuse are set up by the tickets that need them.
