# Setup: the steps only you can do

All free except the prepaid model credit in step 5; none should ask for a card. If a page asks for one or offers a paid plan, stop and tell Claude. Never paste a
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
6. The other three values from Neon and sign-in (`APP_DATABASE_URL`, `COOKIE_SECRET`, `SIGN_IN_SECRET`) are described in
   `.env.example`; Claude filled them in.
7. Save. Type `resume` and say the Neon step is done. Paste neither value in the chat.

**Making the five accounts again** (only after `SIGN_IN_SECRET` changed, or an account was deleted in Neon):

1. In Neon, open **Auth**, delete the five users and turn sign-up **on**.
2. In Neon's SQL editor, run `UPDATE employees SET auth_user_id = NULL;`
3. In PowerShell, run `uv run --env-file .env python -m company_search.prepare_site`. If it says to wait, wait and run it again.
4. When it says sign-up is still open, turn sign-up **off** and run it once more.

Do not add Neon through Vercel's marketplace: that would give the live site the owner's address, which skips lock 2.

## 4. Vercel: the live site (for #5, after Claude has pushed)

Hobby plan, no card. Names on the pages may differ a little.

1. At https://vercel.com/new, import `company-search-rag` from GitHub. Leave the root folder as it is. If it asks for a
   framework preset, choose **Services**. Add no settings yet. Click **Deploy**. The page will show an error until step 4.
2. This copies the four settings of the live site, and not the owner's `DATABASE_URL`:

   ```powershell
   cd C:\Company-Search
   Get-Content .env | Where-Object { $_ -match '^(APP_DATABASE_URL|NEON_AUTH_BASE_URL|COOKIE_SECRET|SIGN_IN_SECRET)=' } | Set-Clipboard
   ```

3. In the project, open **Settings**, then **Environment Variables**. Click into the first name field and paste: all four
   appear. Leave the type on **Secret**, tick **Production** only, save. Then copy any other text, and clear the history
   under Win+V if you use it, so the secrets leave the clipboard.
4. Open **Deployments**, the newest one, **Redeploy**.
5. Tell Claude the site's address: the one under **Domains** on the project's front page. A single deployment's own address
   asks for a Vercel login.

## 5. Keys (needed only when the pilot starts, #7)

Add them to the same `.env` (`notepad .env`):

- **Cloudflare:** free account at https://dash.cloudflare.com, no card. Copy the account ID, then create an API token
  that can only use Workers AI.
- **aicredits.in:** same account as Tally. Top up Rs 100 by UPI; don't save a card or turn on automatic top-up. Create a second
  key named `company-search` with a budget of Rs 350, the most this project may ever spend (the code stops at its own, lower cap), and paste it after `AICREDITS_API_KEY=`. If your `.env` still has the
  `MUNITO_API_KEY` and `GEMINI_API_KEY` lines, replace them with this one.

Then add the same three values as repository secrets, for the eval workflow:

```powershell
gh secret set CLOUDFLARE_ACCOUNT_ID
gh secret set CLOUDFLARE_API_TOKEN
gh secret set AICREDITS_API_KEY
```

Langfuse is set up when it is needed.
