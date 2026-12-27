# HomeTheater

My Home Theater structure and workflow. This is a part of the
[Chris1320/SelfHosted](https://github.com/Chris1320/SelfHosted) project.

## Discord onboarding and verification

Member onboarding for the Thirio Home Theater Discord server runs through four n8n workflows synced under [`.scripts/n8n/`](.scripts/n8n/README.md):

- `HomeTheater - Registration Portal` handles Discord OAuth2 sign-in, checks guild membership and username availability, encrypts submitted passwords with AES-256-GCM, saves pending requests, and notifies mods in `behind-the-scenes > #logs`. Existing `Watcher` members can also sign in here to self-link their Jellyfin account 1:1.
- `HomeTheater - Mod Approval Dashboard` provides an HTTP Basic Auth queue where moderators approve or deny requests and a **Linked Members** tab for manual 1:1 Discord/Jellyfin linking and unlinking. Approvals create the Jellyfin account (shared with Seerr), apply user policies, assign the `Watcher` role, save the member link, wipe the stored password, and mention the member in `Resources > #welcome`.
- `HomeTheater - Member Reconciliation` runs every 15 minutes (and manually) to disable Jellyfin accounts and revoke sessions when linked members leave or lose `Watcher`, remove `Watcher` when a Jellyfin account is disabled or deleted, and restore active status when both sides recover.
- `HomeTheater - Error Notifier` catches unhandled production failures via `errorWorkflow` and posts alerts to `behind-the-scenes > #server-updates`. It stays live in n8n only because its config holds the Discord webhook URL token.

See [.doc/discord-onboarding.md](.doc/discord-onboarding.md) for the flow diagram, UUID webhook endpoints, Data Table schema, security model, permissions checklist, and local sync commands.
