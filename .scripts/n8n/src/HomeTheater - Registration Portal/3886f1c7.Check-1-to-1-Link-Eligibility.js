// @id: 3886f1c7-bf4e-44ee-a349-4334802b5c93

function main() {
  const authResp = $('Authenticate Jellyfin Account').first()?.json ?? {};
  const reqInfo = $('Validate Link Session').first()?.json ?? {};
  const linkItems = $('Fetch All Member Links (Self)').all();

  const statusCode = Number(authResp.statusCode || 0);
  const body = authResp.body && typeof authResp.body === 'object' ? authResp.body : {};
  const jfUser = body.User && typeof body.User === 'object' ? body.User : null;
  const jfUserId = String(jfUser?.Id || '').trim();
  const jfUsername = String(jfUser?.Name || '').trim();

  if (statusCode !== 200 || !jfUser || !jfUserId) {
    return [
      {
        json: {
          ok: false,
          httpStatus: 401,
          error: 'Invalid Jellyfin username or password.',
          discordUserId: '',
          discordUsername: '',
          discordDisplayName: '',
          jellyfinUserId: '',
          jellyfinUsername: '',
          isProtected: false,
          linkedAt: '',
          accessToken: '',
        },
      },
    ];
  }

  const discordUserId = String(reqInfo.discordUserId || '').trim();
  const targetJfIdLower = jfUserId.toLowerCase();

  for (const item of linkItems) {
    const r = item?.json;
    if (!r || (!r.discord_user_id && !r.jellyfin_user_id)) continue;
    if (String(r.discord_user_id || '').trim() === discordUserId) {
      return [
        {
          json: {
            ok: false,
            httpStatus: 409,
            error: 'Your Discord account is already linked to Jellyfin user "' + String(r.jellyfin_username || '') + '".',
            discordUserId: '',
            discordUsername: '',
            discordDisplayName: '',
            jellyfinUserId: '',
            jellyfinUsername: '',
            isProtected: false,
            linkedAt: '',
            accessToken: '',
          },
        },
      ];
    }
    if (String(r.jellyfin_user_id || '').trim().toLowerCase() === targetJfIdLower) {
      return [
        {
          json: {
            ok: false,
            httpStatus: 409,
            error: 'That Jellyfin account is already linked to another Discord account.',
            discordUserId: '',
            discordUsername: '',
            discordDisplayName: '',
            jellyfinUserId: '',
            jellyfinUsername: '',
            isProtected: false,
            linkedAt: '',
            accessToken: '',
          },
        },
      ];
    }
  }

  return [
    {
      json: {
        ok: true,
        httpStatus: 200,
        error: '',
        discordUserId,
        discordUsername: String(reqInfo.discordUsername || ''),
        discordDisplayName: String(reqInfo.discordDisplayName || reqInfo.discordUsername || ''),
        jellyfinUserId: jfUserId,
        jellyfinUsername: jfUsername,
        isProtected: Boolean(jfUser.Policy?.IsAdministrator),
        linkedAt: new Date().toISOString(),
        accessToken: String(body.AccessToken || ''),
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();