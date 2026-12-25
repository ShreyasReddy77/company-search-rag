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
6. The other four values from Neon and sign-in (`APP_DATABASE_URL`, `GATEWAY_DATABASE_URL`, `COOKIE_SECRET`, `SIGN_IN_SECRET`) are
   described in `.env.example`; Claude fills them in. Both addresses there are the pooled ones, with `-pooler`: one question uses about two
   connections, and without the pooler the free database soon has none left.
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
2. This copies the first four settings of the live site, and not the owner's `DATABASE_URL` (section 6 adds the others):

   ```powershell
   cd C:\Company-Search
   Get-Content .env | Where-Object { $_ -match '^(APP_DATABASE_URL|NEON_AUTH_BASE_URL|COOKIE_SECRET|SIGN_IN_SECRET)=' } | ForEach-Object { $_.TrimEnd() } | Set-Clipboard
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

**Langfuse** (traces of the model calls, without any text): free account at https://cloud.langfuse.com, no card. Create a project, then in its settings
an API key, and paste its three values after the `LANGFUSE_` names in `.env`.

## 6. Vercel: the settings for asking questions (for #9)

Do this when Claude says that `.env` and the database are ready, and **before** Claude pushes. The site does not start if one of these settings is missing.
It takes about five minutes.

1. **Look at the live key first.** At https://aicredits.in, open the list of API keys and find `company-search-live`. Its budget must be **Rs 50**, and it must
   **not** say daily or monthly: with a period it would fill up again. If the key does not exist, create it like this and paste it after
   `AICREDITS_LIVE_API_KEY=` in `.env`. It is a different key from `company-search`, which is only for the laptop.
2. In PowerShell. This shows the names of the settings that are ready, never their values:

   ```powershell
   cd C:\Company-Search
   $names = '^(GATEWAY_DATABASE_URL|CLOUDFLARE_ACCOUNT_ID|CLOUDFLARE_API_TOKEN|AICREDITS_LIVE_API_KEY|LANGFUSE_PUBLIC_KEY|LANGFUSE_SECRET_KEY|LANGFUSE_BASE_URL)=.'
   (Get-Content .env) -match $names -replace '=.*'
   ```

   You must see **seven names**. If one is missing, stop and tell Claude which one.
3. In the same window. This copies the seven settings, without spaces after a value, which Vercel might keep; nothing is shown:

   ```powershell
   (Get-Content .env) -match $names -replace '\s+$' | Set-Clipboard
   ```

4. In the browser, at https://vercel.com, open the project `company-search-rag`, then **Settings**, then **Environment Variables**.
5. Click into the first name field and paste (Ctrl+V). Seven rows appear, each with its name and its value. Leave the type on **Secret**.
6. Tick **Production** only. "Preview" and "Development" stay empty.
7. Check that `DATABASE_URL` and `AICREDITS_API_KEY` are **not** among the rows. If one is, delete that row: the first is the owner's address, the second the
   laptop's key.
8. Click **Save**. The list below now has eleven settings: the four of section 4 and these seven.
9. Copy any other text, and clear the history under Win+V if you use it, so that the secrets leave the clipboard.
10. Don't redeploy. Type `resume` and say that the Vercel settings are done. Claude then pushes, and Vercel builds the site by itself.

If the site shows an error after the push: in Vercel, open **Deployments**, find the last one that worked, open its menu (three dots) and choose **Instant Rollback**.
Then tell Claude.
