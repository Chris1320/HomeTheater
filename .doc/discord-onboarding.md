# Thirio Home Theater Discord onboarding

This document covers the n8n automation that verifies new members on the Thirio Home Theater Discord server (`916943004810498068`), creates their Jellyfin accounts (`https://watch.cheeseless.party`), and grants server access. Because Seerr (`https://request.cheeseless.party`) authenticates against Jellyfin, one account works for both apps.

## End-to-end flow

```mermaid
flowchart TD
  A["New member opens link in #verify"] --> B["GET Registration Portal"]
  B --> C["Continue with Discord (OAuth2)"]
  C --> D["OAuth Callback: check guild, Watcher role, pending rows, Jellyfin users"]
  D -->|Eligible| E["Member sets password and submits request"]
  D -->|Already Watcher, pending, or invalid| F["Redirect back with status notice"]
  E --> G["Encrypt password (AES-256-GCM) and save pending row"]
  G --> H["Post embed in behind-the-scenes #logs"]
  H --> I["Mod reviews in Approval Dashboard (HTTP Basic Auth)"]
  I -->|Approve| J["Create Jellyfin user and apply policy"]
  J --> K["Assign Watcher role and wipe encrypted password"]
  K --> L["Mention in #welcome and log in #logs"]
  I -->|Deny| M["Wipe encrypted password, mark denied, log in #logs"]
  G -.->|Unhandled prod error| N["HomeTheater - Error Notifier (#server-updates)"]
  J -.->|Unhandled prod error| N
```

1. An invited member reads `Resources > #verify` and clicks the link to the Registration Portal.
2. The member clicks **Continue with Discord**, granting `identify` and `guilds.members.read`.
3. n8n exchanges the OAuth2 code, confirms the user belongs to Thirio Home Theater, rejects anyone who already has the `Watcher` role (`916946624603885569`), rejects duplicate pending requests, and checks Jellyfin for an existing account matching the Discord username.
4. Eligible members return to the portal with a signed 15-minute session token and pick a password. Their Jellyfin username stays locked to their verified Discord username.
5. n8n validates the password, encrypts it with AES-256-GCM, writes a `pending` row to the `HomeTheater - Verification Requests` Data Table, and posts a notification embed in `behind-the-scenes > #logs`.
6. A moderator opens the Mod Approval Dashboard (protected by HTTP Basic Auth) and clicks Approve or Deny.
7. On approval, n8n decrypts the password, creates the Jellyfin user, applies non-admin library and playback policies, uploads the user's Discord avatar on a best-effort side branch (downloads the `cdn.discordapp.com` image at `?size=256`, base64-encodes it, and sends raw base64 to `POST /Users/{id}/Images/Primary`; skips default Discord avatars and CDN errors), assigns the `Watcher` role, wipes `password_encrypted` to `""`, mentions the member in `Resources > #welcome`, and logs the approval in `#logs`. On denial, n8n wipes `password_encrypted`, marks the row `denied`, and logs the denial in `#logs`.
8. Unhandled production errors in either workflow fire `HomeTheater - Error Notifier`, which posts a failure embed to `behind-the-scenes > #server-updates`.

## Workflows and webhook endpoints

All five workflows live in n8n under project `Chris Tayao <me@chrisfromnowhere.me>` in folder `HomeTheater`, tagged `space > personal` and `status > wip`.

| Workflow | n8n ID | Local file | Purpose |
| --- | --- | --- | --- |
| `HomeTheater - Registration Portal` | `2LR4BbMET4d5Kivg` | [HomeTheater - Registration Portal.json](../.scripts/n8n/workflows/HomeTheater%20-%20Registration%20Portal.json) | Serves the onboarding HTML page, runs Discord OAuth2 verification, encrypts passwords, saves pending rows, and notifies `#logs`. |
| `HomeTheater - Mod Approval Dashboard` | `VMNzMrCAclCdImWP` | [HomeTheater - Mod Approval Dashboard.json](../.scripts/n8n/workflows/HomeTheater%20-%20Mod%20Approval%20Dashboard.json) | Serves the Basic Auth review UI, creates Jellyfin users with policies, assigns `Watcher`, wipes passwords, and posts to `#welcome` and `#logs`. |
| `HomeTheater - Member Reconciliation` | `Hd9G995bl5Ml3Buo` | [HomeTheater - Member Reconciliation.json](../.scripts/n8n/workflows/HomeTheater%20-%20Member%20Reconciliation.json) | Runs every 15 minutes (and manually) to sync `HomeTheater - Member Links` with Discord membership/`Watcher` and Jellyfin user state/sessions. |
| `HomeTheater - Announce New Media to Discord` | `z5TK88tG5M2vhqSB` | [HomeTheater - Announce New Media to Discord.json](../.scripts/n8n/workflows/HomeTheater%20-%20Announce%20New%20Media%20to%20Discord.json) | Receives Jellyfin `ItemAdded` webhooks, verifies library/path via Jellyfin API, and posts role-mention embeds to the 6 category channels. |
| `HomeTheater - Error Notifier` | `lsnj13ecrmOi5Mgx` | [HomeTheater - Error Notifier.json](../.scripts/n8n/workflows/HomeTheater%20-%20Error%20Notifier.json) | Catches unhandled production errors via `errorWorkflow` and posts embeds to `behind-the-scenes > #server-updates`. Reads its Discord webhook URL from `[Personal] HomeTheater Secrets`. |

### Default UUID webhook paths

Do not replace webhook paths with custom slugs. Each webhook node uses its default `webhookId` UUID on `https://automation.chrisfromnowhere.me`.

| Workflow | Node | Method | Auth | Path |
| --- | --- | --- | --- | --- |
| Registration Portal | `GET Registration Portal` | `GET` | None | `/webhook/11a6b223-0bc0-4a74-8e6d-9ae488adea72` |
| Registration Portal | `GET OAuth Login` | `GET` | None | `/webhook/90d1cecf-4541-47d6-beb1-c6874e7cccc1` |
| Registration Portal | `GET OAuth Callback` | `GET` | None | `/webhook/69454c0d-44af-4185-88b9-e9062f80d0bb` |
| Registration Portal | `POST Submit Request` | `POST` | None | `/webhook/dad74c19-3f3f-4253-9922-a710f09d8234` |
| Registration Portal | `POST Link Jellyfin Account` | `POST` | Link session token | `/webhook/7c4f8a12-9b3e-4d51-a8e2-6f1c3b90d4e7` |
| Mod Approval Dashboard | `GET Mod Dashboard` | `GET` | Basic Auth | `/webhook/0714e92b-1e73-4bba-8391-834ceef60cdc` |
| Mod Approval Dashboard | `POST Verification Requests` | `POST` | Mod session token | `/webhook/32b744ea-d870-4924-a3ce-69d42fe899cb` |
| Mod Approval Dashboard | `POST Review Decision` | `POST` | Mod session token | `/webhook/3d38a0e4-1ecc-47ba-babb-627ebec72ee7` |
| Mod Approval Dashboard | `POST Member Links Data` | `POST` | Mod session token | `/webhook/5e9b2d41-6a7c-4f18-9d03-2c8e4a17b5f9` |
| Mod Approval Dashboard | `POST Manage Member Link` | `POST` | Mod session token | `/webhook/8a3d6f20-4c1b-4e92-b7a5-1d9e3c68f2a4` |
| Announce New Media | `Webhook` | `POST` | `ServerId` + Jellyfin API check | `/webhook/2ee3314b-a950-4fec-b96e-46404f47cf4a` |

Post the `GET Registration Portal` URL in `Resources > #verify`.

## Data table schema

Pending and historical requests are stored in n8n Data Table `HomeTheater - Verification Requests` (`bAvtTX8b60Rvpp6W`).

| Column | Lifecycle |
| --- | --- |
| `request_uid` | Generated on submission (`req_<base36ts>_<hex>`). |
| `discord_username` | Lowercase Discord handle from OAuth2; locked as the Jellyfin username and used as AES-GCM AAD. |
| `discord_user_id` | Discord snowflake ID used for duplicate checks, role assignment, and mentions. |
| `discord_display_name` | Server nickname, global name, or username fallback. |
| `discord_avatar_url` | Discord CDN avatar URL when present, else `""`. |
| `note` | Optional user note for moderators (max 300 chars). |
| `password_encrypted` | `v1:<iv>:<tag>:<ciphertext>` while `pending`; wiped to `""` immediately on approve or deny. |
| `status` | `pending`, `approved`, or `denied`. |
| `jellyfin_user_id` | Populated on approval after `POST /Users/New`. |
| `reviewed_by` | Reviewer username read from the verified `ht_mod_v1` session token (extracted from the Basic Auth header when the dashboard loads, defaulting to `moderator`). |
| `review_reason` | Denial reason entered by the mod, or provisioning warnings on approval. |
| `reviewed_at` | ISO-8601 timestamp recorded when the request is approved or denied. |

### `HomeTheater - Member Links` (`zkpFil6PrSJ1GDaw`)

Stores the live 1:1 connection between Discord accounts and Jellyfin accounts. New approvals insert/upsert rows automatically, existing `Watcher` members can self-link through the Registration Portal, and moderators can manually link or unlink accounts in the **Linked Members** tab of the Mod Approval Dashboard. Both `discord_user_id` and `jellyfin_user_id` (case-insensitive) must be unique across the table.

| Column | Purpose |
| --- | --- |
| `discord_user_id` | Immutable Discord snowflake ID (upsert match key). |
| `discord_username` | Lowercase Discord handle cached for display. |
| `discord_display_name` | Server nickname, global name, or username fallback. |
| `jellyfin_user_id` | Immutable Jellyfin user ID. |
| `jellyfin_username` | Jellyfin username cached for display. |
| `status` | `active` (reserved for future sync/disable states). |
| `linked_via` | `approval`, `self_link`, or `mod_manual`. |
| `linked_by` | Reviewer name, `self`, or moderator Basic Auth username. |
| `protected` | Boolean flag automatically set `true` for Jellyfin administrators. |
| `linked_at` | ISO-8601 timestamp when the link was created. |
| `last_synced_at` | ISO-8601 timestamp reserved for future reconciliation runs. |

### Self-linking and manual mod linking

- **Self-link (existing `Watcher` members).** When a member who already holds `Watcher` signs in through the Registration Portal, n8n checks `HomeTheater - Member Links`. If unlinked, it mints a 15-minute `ht_link_v1` token and shows the link form. Submitting verifies ownership via Jellyfin's `POST /Users/AuthenticateByName`, checks strict 1:1 uniqueness, saves the link (`linked_via: self_link`), immediately calls `POST /Sessions/Logout` on the temporary Jellyfin session, and logs the event in `#logs`. The Jellyfin password is never stored.
- **Auto-link on approval.** Approving a request in the Mod Approval Dashboard upserts a `linked_via: approval` row after wiping the encrypted password.
- **Manual mod link/edit/unlink.** The **Linked Members** tab lets moderators pair any unlinked Discord member and unlinked Jellyfin account (`linked_via: mod_manual`), mark accounts `Protected` (auto-checked for Jellyfin admins), or unlink an existing pair. Manual linking assigns the `Watcher` role in Discord and posts a `#welcome` announcement (using `#links` wording with no direct Jellyfin or Seerr URLs); the **Link Member** modal includes a checkbox (on by default) to skip the `#welcome` post when linking quietly. Clicking **Edit** on a linked member card (`action: set_protected` on `POST Manage Member Link`) toggles `protected` on existing links while blocking unprotect on Jellyfin admins both in the UI and server-side (`403`). Unlinking removes only the Data Table row; it does not delete the Jellyfin account or revoke Discord roles.
- **Purge disabled accounts (manual only).** On disabled, non-protected cards in **Linked Members**, moderators can click **Purge Data** (`action: purge` on `POST Manage Member Link`). The backend enforces five guardrails: the link row must exist (`404`), must not be `protected` (`403`), must not be a Jellyfin admin (`403`), must be disabled or missing in Jellyfin (`409`), and must match the typed confirmation username (`400`). The modal always deletes the `HomeTheater - Member Links` row, includes checkboxes (all three on by default) to delete the Jellyfin user account (`DELETE /Users/{id}`), delete the matching Seerr user account (`DELETE /api/v1/user/{id}` when `seerr_api_key` is set and the user is not a Seerr admin), and delete past rows in `HomeTheater - Verification Requests`, and logs the purge result to `#logs`. Seerr deletion runs best-effort, so a Seerr outage or unconfigured API key does not block the purge.

## Member reconciliation

`HomeTheater - Member Reconciliation` (`Hd9G995bl5Ml3Buo`) runs every 15 minutes (`Every 15 Minutes`) and on demand (`Manual Reconciliation`). It compares `HomeTheater - Member Links` (`zkpFil6PrSJ1GDaw`) against Discord guild members (`GET /guilds/{id}/members?limit=1000`), Jellyfin users (`GET /Users`), active Jellyfin sessions (`GET /Sessions`), and (when `seerr_api_key` is set) Seerr users (`GET /api/v1/user?take=500&skip=0`) plus `GET /api/v1/settings/main`.

- **Discord left or lost `Watcher`:** Disables the Jellyfin account (`IsDisabled: true`), stops active playback sessions (`POST /Sessions/{id}/Playing/Stop`), revokes active devices (`DELETE /Devices?id={deviceId}`), strips Seerr permissions to `0` (`POST /api/v1/user/{id}/settings/permissions`), marks the link row `disabled`, and logs to `#logs`. Skips rows already `disabled` on both sides unless Seerr still holds non-zero permissions (allowing catch-up revocation).
- **Jellyfin account disabled:** Removes the `Watcher` role in Discord, strips Seerr permissions to `0`, marks the link row `disabled`, and logs to `#logs`.
- **Jellyfin account deleted:** Removes the `Watcher` role if still present, deletes the orphaned row from `HomeTheater - Member Links`, strips Seerr permissions to `0`, and logs to `#logs`.
- **Restored or renamed:** If a previously `disabled` link has both `Watcher` and an enabled Jellyfin account again, sets `status` back to `active`, restores Seerr `defaultPermissions` when the user's Seerr permissions are `0`, and logs `Member Link Restored`. Quietly refreshes cached usernames/display names without logging.
- **Protected and admin accounts:** Rows with `protected: true` or Jellyfin `Policy.IsAdministrator: true` are never disabled, stripped of `Watcher`, or unlinked. Seerr accounts with `id === 1` or `(permissions & 2) !== 0` are never stripped or deleted.
- **Safe API abort and Seerr fallback:** If Jellyfin `/Users` returns non-200/non-array, or Discord guild members returns non-200/non-array/empty, the workflow throws an error instead of touching any accounts, triggering `HomeTheater - Error Notifier` (`#server-updates`). Enabling **Server Members Intent** in **Discord Developer Portal > Bot** is required for this workflow. Seerr calls run best-effort (`onError: continueRegularOutput`) and no-op if `seerr_api_key` is unset or Seerr is unreachable.

## New media announcements

`HomeTheater - Announce New Media to Discord` (`z5TK88tG5M2vhqSB`) receives `ItemAdded` payloads from Jellyfin's Webhook plugin (Generic destination, `Content-Type: text/plain; charset=utf-8` JSON string or parsed JSON object). It verifies `NotificationType === "ItemAdded"` and `ServerId`, skips `Series`, `Season`, `MusicArtist`, and other container types immediately, and polls Jellyfin `GET /Items?ids={id}&fields=Path,Overview,Genres,ProviderIds` using `[Personal] Thirio Jellyfin Header Auth` until metadata and artwork finish scraping.

- **Metadata readiness polling.** `Check Metadata Readiness` checks required fields by type: movies require a primary image, overview, and year; non-podcast episodes require a primary image, overview, series name, season/episode number, and series primary image (when `SeriesId` is set); podcasts, books, audiobooks, and music albums require a title and any primary, series, or album image. Non-podcast `Audio` tracks and missing/deleted items (`404`, `400`, or empty `Items`) exit immediately without waiting. Incomplete items loop through `Wait For Metadata` up to `metadataMaxAttempts` (`6`) spaced by `metadataWaitSeconds` (`30`) seconds, with a wall-clock safety cap using `pollStartedAtMs` before proceeding with whatever metadata is available.
- **Fresh API precedence and snapshot.** `Lock Final Details` (`NoOp`) runs once when polling finishes so `Fetch Item Ancestors` (`GET /Items/{id}/Ancestors`) and `Classify & Build Announcement` read the final poll result instead of loop iteration 0. `Classify & Build Announcement` prefers fields from the fresh Jellyfin `detailItem` over the incoming webhook `payload` for title, year, series name, artist, album, season/episode numbers, overview, genres, and runtime.
- **Episode and podcast batching.** Movies, music albums, books, and audiobooks post straight to Discord via `Send Discord Announcement`. TV episodes, anime episodes, and podcasts upsert into n8n Data Table `HomeTheater - Pending Media Announcements` (`Gg06AEyEgMq5zT5B`), keyed by `item_id` to deduplicate repeat webhooks. A separate 1-minute linear schedule lane (`Every 1 Minute`) groups pending rows by `group_key` (`<category>:<seriesId>`):
  - `Flush Configuration` sets `batchQuietWindowSeconds` (`180`), `batchMaxWaitSeconds` (`900`), and `staleFlushRecoveryMinutes` (`10`).
  - Ready groups are stamped `status: "flushing"` with a unique `batch_id` before sending so newly arriving episodes for the same series are never wiped mid-flush.
  - A single queued episode preserves its original rich single-episode embed. Multiple episodes in one season summarize into a season embed (for example `S02E01 - S02E12 (12 episodes)`) linking to the season ID; multi-season imports summarize one line per season (with Specials after regular seasons, capped at 10 lines plus a remainder summary) linking to the series ID; unnumbered podcast batches list up to 5 titles plus a remainder count.
  - `Filter Sent Batches` passes only HTTP 2xx responses to `Delete Flushed Batch Rows` (deleting by `batch_id`). Failed Discord posts stay in `"flushing"` and auto-recover after `staleFlushRecoveryMinutes`.

| Category | Discord channel | Self-assigned role ID | Allowed `ItemType` values |
| --- | --- | --- | --- |
| Anime | `#anime` (`916952927682301972`) | `1586043024780165281` | `Movie`, `Episode` |
| Movies | `#movies` (`916956975215038494`) | `1586043541426278510` | `Movie` |
| TV Shows | `#tv-shows` (`916958228502417448`) | `1586043723723309188` | `Episode` |
| Books | `#books` (`1141008816549408798`) | `1586043872570515486` | `Book`, `AudioBook` |
| Music | `#music` (`985909880282026054`) | `1586043956255527053` | `MusicAlbum` (skips individual `Audio` tracks) |
| Podcasts | `#podcasts` (`985909816377618452`) | `1586044049167491263` | `Episode`, `Audio`, `AudioBook` |

Role pings (`<@&roleId>`) are placed in the Discord message `content` field outside the embed so Discord triggers notifications. Embeds link to standard Jellyfin Web (`/web/#/details?id=<itemId>`) so cold-start navigation and user selection preserve the target item, and include the truncated overview, runtime/quality/genres/library fields, and primary artwork only when Jellyfin confirms an image tag exists. Grant the `[Personal] HomeTheater` bot **View Channel**, **Send Messages**, and **Embed Links** on all six channels, point the Jellyfin Webhook plugin's `Item Added` Generic destination to the workflow's production `Webhook` URL, and publish the workflow.

## Security model

- **Identity proof.** Discord OAuth2 (`identify` and `guilds.members.read`) confirms server membership and locks the Jellyfin login to the verified Discord handle (`^[a-z0-9._]{2,32}$`, no `..`).
- **Signed tokens.** Because n8n's Code node sandbox does not expose `require('crypto')`, both workflows use pure-JS HMAC-SHA256 tokens signed with `encryption_key`: a 10-minute OAuth CSRF state token (`ht_oauth_state_v1`) and a 15-minute registration session token (`ht_reg_v1`).
- **Encryption at rest.** Submitted passwords are encrypted in pure JS with AES-256-GCM (`v1:<iv>:<tag>:<ciphertext>`), binding `discord_username` as additional authenticated data (AAD). The decryption step only runs inside the Mod Approval Dashboard on approval, and both approve and deny paths overwrite `password_encrypted` with `""`.
- **Key hygiene.** `encryption_key` in `[Personal] HomeTheater Secrets` must be a random 64-character hex string (for example from `node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"`), not a placeholder or the SHA-256 hash of an empty string. Rotating the key invalidates any currently `pending` rows encrypted with the old key.
- **Dashboard protection.** n8n sends `Content-Security-Policy: sandbox` on HTML webhook responses, which places the dashboard page in an opaque `origin: null` so browsers strip HTTP Basic Auth headers from subsequent `fetch()` calls. To keep the sandbox enabled, HTTP Basic Auth gates `GET Mod Dashboard`, which mints a 1-hour HMAC-SHA256 `modToken` (`ht_mod_v1`) injected into the `no-store` HTML response. Both `POST Verification Requests` and `POST Review Decision` verify that `modToken` in the JSON body before reading or mutating any data, and `Sanitize Request List` omits `password_encrypted` before returning JSON to the browser.
- **No direct service URLs in public messages.** `#welcome` and the Registration Portal HTML are visible to members who do not yet hold the `Watcher` role, so approval announcements and public portal screens must not include direct Jellyfin or Seerr URLs. Point approved members to `Resources > #links` instead, which is visible only to `Watcher` members.

## Configuration and permissions

### Discord Developer Portal

Open Discord application `1586070845942669343`, go to **OAuth2 > General > Redirects**, add this exact URL with no trailing slash, and save:

```text
https://automation.chrisfromnowhere.me/webhook/69454c0d-44af-4185-88b9-e9062f80d0bb
```

Add the `/webhook-test/` equivalent only if testing draft webhooks manually.

### Discord server permissions

- The bot behind `[Personal] HomeTheater` must be invited to Thirio Home Theater (`916943004810498068`).
- Grant channel-level overrides for **View Channel**, **Send Messages**, and **Embed Links** on private `behind-the-scenes > #logs` (`1586040209697411312`) and read-only `Resources > #welcome` (`916945740004229160`). Without explicit overrides on private channels, Discord returns `Missing Access`.
- In **Server Settings > Roles**, give the bot's role **Manage Roles** and place it above the `Watcher` role (`916946624603885569`).
- Optional for the Mod Dashboard **Linked Members** dropdown: enable **Server Members Intent** in **Discord Developer Portal > Bot** so `GET /guilds/{id}/members?limit=1000` returns the server roster. Without it, the dashboard displays a warning and accepts a numeric Discord User ID manually.

### n8n credentials

| Credential name | Type | Used for |
| --- | --- | --- |
| `[Personal] HomeTheater Secrets` | `globalConstantsApi` | Stores `encryption_key`, `discord_client_secret`, `discord_error_webhook_url`, `n8n_base_url`, `mod_dashboard_url`, and optional `seerr_api_key` (from **Seerr > Settings > General**). |
| `[Personal] HomeTheater` | `discordBotApi` | Sends channel messages/embeds and assigns the `Watcher` role. |
| `[Personal] Thirio Jellyfin Header Auth` | `httpHeaderAuth` | Calls Jellyfin `/Users`, `/Users/New`, `/Library/VirtualFolders`, and `/Users/{id}/Policy`. |
| `[Personal] HomeTheater Approval Flow` | `httpBasicAuth` | Protects `GET Mod Dashboard` (which mints the 1-hour `ht_mod_v1` token for API calls). |

### Workflow `Configuration` node fields

- **Registration Portal (`Configuration`):** `discordClientId`, `discordGuildId`, `watcherRoleId`, `logsChannelId`, `jellyfinUrl`, `minPwLength` (`10`), and `requireSpecialChar` (`false`). Base n8n and Mod Dashboard URLs come from `n8n_base_url` (with origin fallback from the incoming webhook URL) and `mod_dashboard_url` in `[Personal] HomeTheater Secrets`.
- **Mod Approval Dashboard (`Configuration`):** `discordGuildId`, `watcherRoleId`, `logsChannelId`, `welcomeChannelId`, `jellyfinUrl`, `seerrUrl`, `jellyfinEnableAllFolders` (`true`), `jellyfinAllowedLibraries` (names or ItemId GUIDs when `jellyfinEnableAllFolders` is `false`), `jellyfinEnableRemoteAccess` (`true`), `jellyfinEnableContentDownloading` (`false`), `jellyfinEnableTranscoding` (`false`), and `jellyfinMaxActiveSessions` (`2`).
- **Mod Approval Dashboard (`Links Configuration`):** `discordGuildId`, `watcherRoleId`, `welcomeChannelId`, `logsChannelId`, `jellyfinUrl`, and `seerrUrl`.
- **Member Reconciliation (`Configuration`):** `discordGuildId`, `watcherRoleId`, `logsChannelId`, `jellyfinUrl`, and `seerrUrl`.

## Error handling and quirks

- **Error notifier.** `HomeTheater - Error Notifier` (`lsnj13ecrmOi5Mgx`) is published and linked via `settings.errorWorkflow` on the HomeTheater workflows. It reads `discord_error_webhook_url` and `n8n_base_url` from `[Personal] HomeTheater Secrets`, formats the workflow name, failed node, execution mode, links, truncated error message, and optional stack trace into an embed posted to `behind-the-scenes > #server-updates`, and retries up to 3 times. It skips posting when `discord_error_webhook_url` is unset.
- **Continue-on-error nodes.** Error workflows only run on unhandled production failures. The Discord notification nodes (`Notify Mods in #logs`, `Announce in #welcome`, `Log Approval in #logs`, `Log Denial in #logs`) use `onError: continueRegularOutput`, so a Discord permission issue does not drop a saved request or block Jellyfin provisioning, and will not fire `HomeTheater - Error Notifier`.
- **Embed color formats.** n8n's Discord v2 node expects `#RRGGBB` hex strings (`#FFA500`, `#10B981`, `#E74C3C`), not decimal strings. Sending decimal strings returns `The parameter Color is not properly formatted`. Raw HTTP POST calls to Discord webhooks (as used in `HomeTheater - Error Notifier`) expect decimal integers (`15158332`).

## Local workflow sync

Tracked workflow JSONs and dissected code nodes live under [`.scripts/n8n/`](../.scripts/n8n/README.md).

```bash
cd .scripts/n8n
bun run pull 2LR4BbMET4d5Kivg
bun run pull VMNzMrCAclCdImWP
bun run type-check:js
bun run push "HomeTheater - Registration Portal"
bun run push "HomeTheater - Mod Approval Dashboard"
```

After pushing or editing a workflow, publish the new draft in n8n so the production webhook endpoints pick up the changes. Before committing workflow JSONs, confirm `"pinData": {}` is empty and no hardcoded tokens or secrets were added to node parameters.
