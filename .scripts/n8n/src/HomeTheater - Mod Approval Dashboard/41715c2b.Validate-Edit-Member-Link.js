// @id: 41715c2b-bc53-4124-90e3-18cd3339d114

/**
 * @param {number} httpStatus
 * @param {string} error
 */
function failEdit(httpStatus, error) {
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
        isProtected: false,
        reviewedBy: 'moderator',
        updatedAt: '',
      },
    },
  ];
}

function main() {
  const req = $('Verify Links Mod Session').first()?.json ?? {};
  const row = $('Fetch Link for Edit').first()?.json ?? {};
  const jfResp = $('Fetch Jellyfin User for Edit').first()?.json ?? {};

  if (!row || !row.discord_user_id) {
    return failEdit(404, 'Member link not found.');
  }

  const jfStatus = Number(jfResp.statusCode || 0);
  const jfBody = jfResp.body && typeof jfResp.body === 'object' ? jfResp.body : {};
  const jfIsAdmin = jfStatus === 200 && Boolean(jfBody.Policy?.IsAdministrator);
  const nextProtected = Boolean(req.protectedFlag);

  if (jfIsAdmin && !nextProtected) {
    return failEdit(
      403,
      'Cannot remove Protected status from a Jellyfin administrator account.'
    );
  }

  return [
    {
      json: {
        ok: true,
        httpStatus: 200,
        error: '',
        discordUserId: String(row.discord_user_id || '').trim(),
        discordUsername: String(row.discord_username || '').trim().toLowerCase(),
        jellyfinUserId: String(jfBody.Id || row.jellyfin_user_id || '').trim(),
        jellyfinUsername: String(jfBody.Name || row.jellyfin_username || '').trim(),
        isProtected: nextProtected,
        reviewedBy: String(req.reviewedBy || 'moderator'),
        updatedAt: new Date().toISOString(),
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();