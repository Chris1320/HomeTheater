// @id: 105c201b-ffc3-45ef-9c86-352f496b2e95

/**
 * @param {number} httpStatus
 * @param {string} error
 */
function failLink(httpStatus, error) {
  return [
    {
      json: {
        ok: false,
        httpStatus,
        error,
        discordUserId: '',
        discordUsername: '',
        discordDisplayName: '',
        jellyfinUserId: '',
        jellyfinUsername: '',
        isProtected: false,
        announceWelcome: false,
        reviewedBy: 'moderator',
        linkedAt: '',
      },
    },
  ];
}

function main() {
  const req = $('Verify Links Mod Session').first()?.json ?? {};
  const existingRows = $('Fetch Existing Links (Link)').all();
  const jfResp = $('Fetch Target Jellyfin User').first()?.json ?? {};
  const dcResp = $('Fetch Target Discord Member').first()?.json ?? {};

  const jfBody = jfResp.body && typeof jfResp.body === 'object' ? jfResp.body : {};
  if (Number(jfResp.statusCode || 0) !== 200 || !jfBody.Id) {
    return failLink(404, 'Jellyfin user not found.');
  }

  const dcBody = dcResp.body && typeof dcResp.body === 'object' ? dcResp.body : {};
  const dcUser = dcBody.user && typeof dcBody.user === 'object' ? dcBody.user : null;
  if (Number(dcResp.statusCode || 0) !== 200 || !dcUser || !dcUser.id || dcUser.bot) {
    return failLink(404, 'Discord member not found in Thirio Home Theater.');
  }

  const discordUserId = String(dcUser.id);
  const jellyfinUserId = String(jfBody.Id);
  const targetJfLower = jellyfinUserId.toLowerCase();

  for (const item of existingRows) {
    const r = item?.json;
    if (!r || (!r.discord_user_id && !r.jellyfin_user_id)) continue;
    if (String(r.discord_user_id || '').trim() === discordUserId) {
      return failLink(
        409,
        'That Discord account is already linked to Jellyfin user "' + String(r.jellyfin_username || '') + '". Unlink it first.'
      );
    }
    if (String(r.jellyfin_user_id || '').trim().toLowerCase() === targetJfLower) {
      return failLink(
        409,
        'That Jellyfin account is already linked to Discord user "@' + String(r.discord_username || '') + '". Unlink it first.'
      );
    }
  }

  const discordUsername = String(dcUser.username || '').trim().toLowerCase();
  const discordDisplayName = String(dcBody.nick || dcUser.global_name || discordUsername).trim();
  const jellyfinUsername = String(jfBody.Name || '').trim();
  const isProtected = Boolean(req.protectedFlag || jfBody.Policy?.IsAdministrator);
  const linkedAt = new Date().toISOString();

  return [
    {
      json: {
        ok: true,
        httpStatus: 200,
        error: '',
        discordUserId,
        discordUsername,
        discordDisplayName,
        jellyfinUserId,
        jellyfinUsername,
        isProtected,
        announceWelcome: Boolean(req.announceWelcome),
        reviewedBy: String(req.reviewedBy || 'moderator'),
        linkedAt,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();