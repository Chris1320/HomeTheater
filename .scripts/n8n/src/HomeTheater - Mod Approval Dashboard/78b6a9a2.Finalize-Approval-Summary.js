// @id: 78b6a9a2-1043-44a5-af89-d4025135464c

function main() {
  const prep = $('Prepare Decision & Decrypt').first()?.json ?? {};
  const cfg = $('Configuration').first()?.json ?? {};
  const policyStep = $('Build Jellyfin Policy').first()?.json ?? {};
  const applyResp = $('Apply Jellyfin Policy').first()?.json ?? {};
  const roleResp = $('Assign Watcher Role').first()?.json ?? {};

  /** @type {string[]} */
  const warnings = Array.isArray(policyStep.warnings) ? [...policyStep.warnings] : [];
  if (applyResp && applyResp.error) {
    warnings.push('Policy apply error: ' + String(applyResp.error?.message || applyResp.error));
  }
  if (roleResp && roleResp.error) {
    warnings.push('Watcher role assign failed (check bot role hierarchy): ' + String(roleResp.error?.message || roleResp.error));
  }

  const seerrUrl = String(cfg.seerrUrl || '').trim();
  const linksChannelId = String(cfg.linksChannelId || '').trim();
  const linksMention = linksChannelId ? '<#' + linksChannelId + '>' : '#links';
  const jellyfinPublicNote = 'Sign in to Jellyfin using your Discord username (`' + prep.discordUsername + '`) and the password you set.';
  const seerrNote = seerrUrl ? '\nRequest movies and shows on Seerr (same Jellyfin login, links in ' + linksMention + ').' : '';
  const welcomeMessage =
    'Welcome <@' + prep.discordUserId + '>! You have been approved and granted the **Watcher** role with full access to **Thirio Home Theater**.\n' +
    jellyfinPublicNote +
    seerrNote;

  const warningSuffix = warnings.length > 0 ? '\n**Warnings:** ' + warnings.join('; ') : '';
  const logDescription =
    '**User:** <@' + prep.discordUserId + '> (`@' + prep.discordUsername + '`)\n' +
    '**Approved By:** ' + prep.reviewedBy + '\n' +
    '**Jellyfin User ID:** `' + String(policyStep.jellyfinUserId || '') + '`\n' +
    '**Request ID:** `' + prep.requestUid + '`' +
    warningSuffix;

  return [
    {
      json: {
        ok: true,
        status: 'approved',
        requestUid: String(prep.requestUid || ''),
        discordUserId: String(prep.discordUserId || ''),
        discordUsername: String(prep.discordUsername || ''),
        discordDisplayName: String(prep.discordDisplayName || prep.discordUsername || ''),
        jellyfinUserId: String(policyStep.jellyfinUserId || ''),
        reviewedBy: String(prep.reviewedBy || 'moderator'),
        reviewedAt: String(prep.reviewedAt || new Date().toISOString()),
        reviewReason: warnings.join(' | '),
        warnings,
        welcomeMessage,
        logDescription,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();