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

## 3. Neon: database and sign-in (now, for #5)

Names in the console may differ a little.

1. Open the `company-search` project at https://console.neon.tech. Open **Auth** and turn it on. If it is not offered in
   Singapore, stop and tell Claude.
2. Leave sign-up **on** for now and email verification **off**. Claude says when to close sign-up.
3. In PowerShell:

   ```powershell
   cd C:\Company-Search
   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
   notepad .env
   ```

4. `NEON_AUTH_BASE_URL`: the address on the Auth page. It ends in `/auth`.
5. `DATABASE_URL`: click **Connect**, turn connection pooling **off**, copy the address. It must not contain `-pooler`.
6. Save. Type `resume` and say the Neon step is done. Paste neither value in the chat.

**Making the five accounts again** (only after `SIGN_IN_SECRET` changed, or an account was deleted in Neon):

1. In Neon, open **Auth**, delete the five users and turn sign-up **on**.
2. In Neon's SQL editor, run `UPDATE employees SET auth_user_id = NULL;`
3. In PowerShell, run `uv run --env-file .env python -m company_search.prepare_site`. If it says to wait, wait and run it again.
4. When it says sign-up is still open, turn sign-up **off** and run it once more.

Do not add Neon through Vercel's marketplace: that would give the live site the owner's address, which skips lock 2.

## 4. Keys (needed only when the pilot starts, after Tally's final test run)

Add them to the same `.env` (`notepad .env`):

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

Vercel (second half of #5) and Langfuse are set up when they are needed.
