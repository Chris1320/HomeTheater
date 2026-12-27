// @id: 3b723dfc-02af-49d7-8705-4bfe29d2e473

function main() {
  const link = $('Validate Mod Manual Link').first()?.json ?? {};
  const cfg = $('Links Configuration').first()?.json ?? {};
  const roleResp = $('Assign Watcher Role (Manual Link)').first()?.json ?? {};

  const roleStatus = Number(roleResp.statusCode || 0);
  const watcherAssigned = !roleResp.error && roleStatus >= 200 && roleStatus < 300;
  /** @type {string[]} */
  const warnings = [];
  if (!watcherAssigned) {
    warnings.push(
      'Watcher role assign failed (HTTP ' +
        (roleStatus || 'error') +
        '): check bot role hierarchy.'
    );
  }

  const announceWelcome = Boolean(link.announceWelcome);
  const seerrUrl = String(cfg.seerrUrl || '').trim();
  const linksChannelId = String(cfg.linksChannelId || '').trim();
  const linksMention = linksChannelId ? '<#' + linksChannelId + '>' : '#links';
  const welcomeMessage =
    'Welcome <@' +
    String(link.discordUserId || '') +
    '>! Your account has been linked and you have been granted the **Watcher** role with full access to **Thirio Home Theater**.\n' +
    'Sign in to Jellyfin using your Jellyfin username (`' +
    String(link.jellyfinUsername || '') +
    '`).' +
    '\nRequest movies and shows on Seerr (same Jellyfin login, links in ' +
    linksMention +
    ').';

  const warningSuffix =
    warnings.length > 0 ? '\n**Warnings:** ' + warnings.join('; ') : '';
  const logDescription =
    '**Discord:** <@' +
    String(link.discordUserId || '') +
    '> (`@' +
    String(link.discordUsername || '') +
    '`)\n' +
    '**Jellyfin:** `' +
    String(link.jellyfinUsername || '') +
    '` (`' +
    String(link.jellyfinUserId || '') +
    '`)\n' +
    '**Linked By:** ' +
    String(link.reviewedBy || 'moderator') +
    '\n' +
    '**Protected:** ' +
    (link.isProtected ? 'Yes' : 'No') +
    '\n' +
    '**Watcher Role Assigned:** ' +
    (watcherAssigned ? 'Yes' : 'Failed') +
    '\n' +
    '**Announced in #welcome:** ' +
    (announceWelcome ? 'Yes' : 'Skipped') +
    warningSuffix;

  return [
    {
      json: {
        discordUserId: String(link.discordUserId || ''),
        discordUsername: String(link.discordUsername || ''),
        discordDisplayName: String(link.discordDisplayName || ''),
        jellyfinUserId: String(link.jellyfinUserId || ''),
        jellyfinUsername: String(link.jellyfinUsername || ''),
        isProtected: Boolean(link.isProtected),
        reviewedBy: String(link.reviewedBy || 'moderator'),
        linkedAt: String(link.linkedAt || new Date().toISOString()),
        announceWelcome,
        watcherAssigned,
        warnings,
        welcomeMessage,
        logDescription,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();
