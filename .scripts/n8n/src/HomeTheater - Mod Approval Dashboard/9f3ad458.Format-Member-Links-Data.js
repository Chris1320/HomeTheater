// @id: 9f3ad458-09be-4083-a975-6c8f5b3826d2

function main() {
  const linkItems = $('Fetch All Member Links').all();
  const jfResp = $('Fetch All Jellyfin Users (Mod)').first()?.json ?? {};
  const dcResp = $('Fetch Discord Guild Members').first()?.json ?? {};

  /** @type {Array<Record<string, any>>} */
  const links = [];
  /** @type {Set<string>} */
  const linkedDiscordIds = new Set();
  /** @type {Set<string>} */
  const linkedJellyfinIds = new Set();

  for (const item of linkItems) {
    const r = item?.json;
    if (!r || !r.discord_user_id) continue;
    const dId = String(r.discord_user_id);
    const jId = String(r.jellyfin_user_id || '');
    linkedDiscordIds.add(dId);
    if (jId) linkedJellyfinIds.add(jId.toLowerCase());
    links.push({
      id: r.id,
      discord_user_id: dId,
      discord_username: String(r.discord_username || ''),
      discord_display_name: String(r.discord_display_name || ''),
      jellyfin_user_id: jId,
      jellyfin_username: String(r.jellyfin_username || ''),
      status: String(r.status || 'active'),
      linked_via: String(r.linked_via || ''),
      linked_by: String(r.linked_by || ''),
      protected: Boolean(r.protected),
      linked_at: String(r.linked_at || ''),
      last_synced_at: String(r.last_synced_at || ''),
    });
  }

  /** @type {Array<Record<string, any>>} */
  const jellyfinUsers = [];
  const jfBody = jfResp.body !== undefined ? jfResp.body : jfResp;
  const jfList = Array.isArray(jfBody) ? jfBody : Array.isArray(jfBody?.Items) ? jfBody.Items : [];
  if (Number(jfResp.statusCode || 200) === 200) {
    for (const u of jfList) {
      if (!u || !u.Id) continue;
      const id = String(u.Id);
      jellyfinUsers.push({
        id,
        name: String(u.Name || ''),
        isAdmin: Boolean(u.Policy?.IsAdministrator),
        isDisabled: Boolean(u.Policy?.IsDisabled),
        linked: linkedJellyfinIds.has(id.toLowerCase()),
      });
    }
    jellyfinUsers.sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
  }

  /** @type {Array<Record<string, any>>} */
  const discordMembers = [];
  let discordMembersWarning = '';
  const dcStatus = Number(dcResp.statusCode || 0);
  const dcBody = dcResp.body !== undefined ? dcResp.body : dcResp;
  if (dcStatus === 200 && Array.isArray(dcBody)) {
    for (const m of dcBody) {
      const u = m?.user;
      if (!u || !u.id || u.bot) continue;
      const id = String(u.id);
      const username = String(u.username || '').toLowerCase();
      const displayName = String(m.nick || u.global_name || username).trim();
      const avatarUrl = u.avatar
        ? 'https://cdn.discordapp.com/avatars/' + id + '/' + String(u.avatar) + '.png?size=128'
        : '';
      discordMembers.push({
        id,
        username,
        displayName,
        avatarUrl,
        linked: linkedDiscordIds.has(id),
      });
    }
    discordMembers.sort((a, b) => a.displayName.toLowerCase().localeCompare(b.displayName.toLowerCase()));
  } else {
    discordMembersWarning =
      'Discord member list unavailable (HTTP ' +
      dcStatus +
      '). Enable Server Members Intent in Discord Developer Portal > Bot to populate the dropdown, or paste a Discord User ID manually.';
  }

  return [
    {
      json: {
        ok: true,
        links,
        jellyfinUsers,
        discordMembers,
        discordMembersWarning,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();