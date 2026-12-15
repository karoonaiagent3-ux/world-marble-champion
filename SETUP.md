# One-time setup (all free, no payment method)

Target accounts: YouTube @WorldMarbleChampion · Facebook Page "World Marble Champion" (id 61597433498146) · approver karoonaiagent7@yahoo.com

Do **not** add a payment method to GitHub or Google: without one, GitHub stops Actions at the free allowance instead of billing.

## How the pieces talk
GitHub Actions (this private repo) renders 3 episodes a day and publishes them as a **private release** `batch-YYYY-MM-DD`
of this private repo (only people with repo access can download it). Google Apps Script (runs under your Google account,
computer off) reads that release with a GitHub token, emails the approval batch at 15:00 Bangkok, and publishes approved
clips to YouTube and the Facebook Page. No Google Cloud project, OAuth client or Drive folder is needed.

## 1. GitHub (done by Claude)
Repo `karoonaiagent3-ux/world-marble-champion` (private), workflow `wmc-daily` (cron 12:15 Bangkok).
Needs no secrets: it uses the built-in `GITHUB_TOKEN`.

## 2. GitHub token for Apps Script (you)
github.com → Settings → Developer settings → Fine-grained tokens → Generate:
name `wmc-apps-script`, expiry 1 year, **Only select repositories** → `world-marble-champion`,
permissions **Contents: Read and write** (needed to read releases and to request a re-render). Copy the token.

## 3. Apps Script `WMC Agents` (Claude pastes the code; you click Allow)
Script properties (Project Settings → Script properties):
| key | value |
|---|---|
| GITHUB_REPO | karoonaiagent3-ux/world-marble-champion |
| GITHUB_TOKEN | token from step 2 (you paste) |
| FB_PAGE_ID | Page id |
| FB_PAGE_TOKEN | long-lived Page token from step 4 (you paste) |
Then run `setup` once: it fills APPROVER_EMAIL, PREP_MINUTES=60, DRY_RUN=true, FB_SCHEDULING=fallback, creates the
`WMC Ledger` sheet and installs the triggers. Google asks for permission once (Gmail, Sheets, YouTube, external requests).
When asked which YouTube account, pick the **World Marble Champion** channel.

## 3b. YouTube channel (brand account)
Apps Script's own authorization always uses the owner's personal channel, so YouTube uses a separate OAuth client:
Google Cloud project `wmc-youtube-517809` (YouTube Data API v3 + YouTube Analytics API enabled, consent screen
"WMC Publisher", External, In production, unverified) → Web client "WMC Apps Script" with redirect URI
`https://script.google.com/macros/d/<SCRIPT_ID>/usercallback`. Script properties `YT_CLIENT_ID`, `YT_CLIENT_SECRET`;
run `ytAuthorize`, open the logged URL, pick the **World Marble Champion** channel. `checkConnections` must show it.

## 4. Facebook Page token (Meta app "WMC Publisher", Development mode)
Graph API Explorer → app WMC Publisher → User token with `pages_show_list`, `pages_read_engagement`,
`pages_manage_posts`, `read_insights` → Access Token Tool → extend to long-lived → `GET /me/accounts` → copy the Page
`access_token` and `id`. Page admins can use their own Page in Development mode without App Review.

## 5. Before going live (needs your OK: touches public accounts)
* One private/scheduled test upload per platform, deleted before it goes public; set `FB_SCHEDULING=native` only if the
  Facebook scheduled Reel is accepted.
* Reply to one dry-run approval email from the Yahoo address; check the ledger records the decision.
* Then set `DRY_RUN=false`.

## Not automated (by design)
Free-text `REVISE` notes are logged and the slot is skipped; a re-render is requested and needs a fresh approval.
