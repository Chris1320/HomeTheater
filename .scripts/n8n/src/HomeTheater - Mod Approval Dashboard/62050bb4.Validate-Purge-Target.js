// @id: 62050bb4-b2f6-460c-bd43-03273e714180

/**
 * @param {number} httpStatus
 * @param {string} error
 */
function failPurge(httpStatus, error) {
  return [
    {
      json: {
        ok: false,
        httpStatus,
        error,
        discordUserId: '',
        discordUsername: '',
        jellyfinUserId: '',
        jellyfinUsername: '',
        deleteJellyfin: false,
        deleteSeerr: false,
        deleteRequests: false,
        reviewedBy: 'moderator',
      },
    },
  ];
}

function main() {
  const req = $('Verify Links Mod Session').first()?.json ?? {};
  const row = $('Fetch Link for Purge').first()?.json ?? {};
  const jfResp = $('Fetch Jellyfin User for Purge').first()?.json ?? {};

  if (!row || !row.discord_user_id) {
    return failPurge(404, 'Member link not found.');
  }
  if (Boolean(row.protected)) {
    return failPurge(403, 'Cannot purge a protected account.');
  }

  const jfStatus = Number(jfResp.statusCode || 0);
  const jfBody = jfResp.body && typeof jfResp.body === 'object' ? jfResp.body : {};
  if (jfStatus === 200 && Boolean(jfBody.Policy?.IsAdministrator)) {
    return failPurge(403, 'Cannot purge a Jellyfin administrator account.');
  }

  const linkDisabled = String(row.status || '').toLowerCase() === 'disabled';
  const jfDisabled = jfStatus === 200 && Boolean(jfBody.Policy?.IsDisabled);
  const jfMissing = jfStatus === 404;
  if (!linkDisabled && !jfDisabled && !jfMissing) {
    return failPurge(409, 'Only disabled accounts can be purged. Disable the account first.');
  }

  const discordUserId = String(row.discord_user_id || '').trim();
  const discordUsername = String(row.discord_username || '').trim().toLowerCase();
  const jellyfinUserId = String(jfBody.Id || row.jellyfin_user_id || '').trim();
  const jellyfinUsername = String(jfBody.Name || row.jellyfin_username || '').trim();
  const confirm = String(req.confirmUsername || '').trim().toLowerCase();

  if (
    !confirm ||
    (confirm !== discordUsername && confirm !== jellyfinUsername.toLowerCase())
  ) {
    return failPurge(400, 'Confirmation username does not match.');
  }

  return [
    {
      json: {
        ok: true,
        httpStatus: 200,
        error: '',
        discordUserId,
        discordUsername,
        jellyfinUserId,
        jellyfinUsername,
        deleteJellyfin: Boolean(req.deleteJellyfin && jfStatus === 200 && jfBody.Id),
        deleteSeerr: Boolean(req.deleteSeerr && jellyfinUserId),
        deleteRequests: Boolean(req.deleteRequests),
        reviewedBy: String(req.reviewedBy || 'moderator'),
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();