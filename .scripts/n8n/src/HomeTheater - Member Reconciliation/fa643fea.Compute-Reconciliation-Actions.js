// @id: fa643fea-a9ae-409f-8e92-2a8346270766

/**
 * @param {any} id
 * @returns {string}
 */
function normalizeJfId(id) {
  return String(id || '').trim().toLowerCase().replace(/-/g, '');
}

function main() {
  const cfg = $('Configuration').first()?.json ?? {};
  const watcherRoleId = String(cfg.watcherRoleId || '').trim();
  const linkItems = $('Fetch All Member Links').all();
  const rows = linkItems
    .map((item) => item?.json)
    .filter((r) => r && String(r.discord_user_id || '').trim());

  if (rows.length === 0) {
    return [];
  }

  const jfResp = $('Fetch Jellyfin Users').first()?.json ?? {};
  const jfStatus = Number(jfResp.statusCode || 0);
  const jfBody = jfResp.body !== undefined ? jfResp.body : jfResp;
  if (jfStatus !== 200 || !Array.isArray(jfBody)) {
    throw new Error(
      'Aborting reconciliation: Jellyfin /Users returned HTTP ' +
        jfStatus +
        ' or non-array body.'
    );
  }

  const dcResp = $('Fetch Discord Guild Members').first()?.json ?? {};
  const dcStatus = Number(dcResp.statusCode || 0);
  const dcBody = dcResp.body !== undefined ? dcResp.body : dcResp;
  if (dcStatus !== 200 || !Array.isArray(dcBody) || dcBody.length === 0) {
    throw new Error(
      'Aborting reconciliation: Discord guild members returned HTTP ' +
        dcStatus +
        ' (empty or non-array). Ensure Server Members Intent is enabled in Discord Developer Portal > Bot.'
    );
  }

  const sessResp = $('Fetch Jellyfin Sessions').first()?.json ?? {};
  const sessStatus = Number(sessResp.statusCode || 0);
  const sessBody = sessResp.body !== undefined ? sessResp.body : sessResp;
  /** @type {Array<Record<string, any>>} */
  const allSessions = sessStatus === 200 && Array.isArray(sessBody) ? sessBody : [];

  /** @type {Map<string, Record<string, any>>} */
  const seerrMap = new Map();
  try {
    const seerrResp = $('Fetch Seerr Users').first()?.json ?? {};
    const seerrStatus = Number(seerrResp.statusCode || 0);
    const seerrBody = seerrResp.body !== undefined ? seerrResp.body : seerrResp;
    /** @type {Array<Record<string, any>>} */
    const seerrList = Array.isArray(seerrBody?.results)
      ? seerrBody.results
      : Array.isArray(seerrBody)
        ? seerrBody
        : [];
    if (seerrStatus === 200) {
      for (const su of seerrList) {
        const key = normalizeJfId(su?.jellyfinUserId);
        if (key && su && su.id !== undefined) {
          seerrMap.set(key, su);
        }
      }
    }
  } catch {}

  let seerrDefaultPermissions = 0;
  try {
    const settingsResp = $('Fetch Seerr Main Settings').first()?.json ?? {};
    const settingsStatus = Number(settingsResp.statusCode || 0);
    const settingsBody = settingsResp.body !== undefined ? settingsResp.body : settingsResp;
    const rawDef = Number(settingsBody?.defaultPermissions || 0);
    if (settingsStatus === 200 && Number.isFinite(rawDef) && rawDef > 0) {
      seerrDefaultPermissions = rawDef;
    }
  } catch {}

  /** @type {Map<string, Record<string, any>>} */
  const jfMap = new Map();
  for (const u of jfBody) {
    if (u && u.Id) {
      jfMap.set(String(u.Id).toLowerCase(), u);
    }
  }

  /** @type {Map<string, Record<string, any>>} */
  const dcMap = new Map();
  for (const m of dcBody) {
    const u = m?.user;
    if (u && u.id) {
      dcMap.set(String(u.id), m);
    }
  }

  /** @type {Map<string, Array<{ sessionId: string, deviceId: string, isPlaying: boolean }>>} */
  const sessByUser = new Map();
  for (const s of allSessions) {
    const uid = String(s?.UserId || '').toLowerCase();
    if (!uid) continue;
    const list = sessByUser.get(uid) || [];
    list.push({
      sessionId: String(s?.Id || ''),
      deviceId: String(s?.DeviceId || ''),
      isPlaying: Boolean(s?.NowPlayingItem),
    });
    sessByUser.set(uid, list);
  }

  const syncedAt = new Date().toISOString();
  /** @type {Array<{ json: Record<string, any> }>} */
  const actions = [];

  for (const row of rows) {
    const discordUserId = String(row.discord_user_id || '').trim();
    const oldDcUsername = String(row.discord_username || '');
    const oldDcDisplay = String(row.discord_display_name || '');
    const jellyfinUserId = String(row.jellyfin_user_id || '').trim();
    const oldJfUsername = String(row.jellyfin_username || '');
    const linkStatus = String(row.status || 'active').toLowerCase();
    const rowProtected = Boolean(row.protected);

    const dcMember = dcMap.get(discordUserId) || null;
    const dcInGuild = Boolean(dcMember);
    const dcRoles = dcMember && Array.isArray(dcMember.roles)
      ? dcMember.roles.map(String)
      : [];
    const hasWatcher = dcInGuild && dcRoles.includes(watcherRoleId);
    const nextDcUsername = dcMember?.user?.username
      ? String(dcMember.user.username).trim().toLowerCase()
      : oldDcUsername;
    const nextDcDisplay = dcMember
      ? String(dcMember.nick || dcMember.user?.global_name || nextDcUsername).trim()
      : oldDcDisplay;

    const jfKey = jellyfinUserId.toLowerCase();
    const jfNorm = normalizeJfId(jellyfinUserId);
    const jfUser = jfMap.get(jfKey) || null;
    const jfExists = Boolean(jfUser);
    const jfPolicy = jfUser?.Policy && typeof jfUser.Policy === 'object' ? jfUser.Policy : {};
    const jfIsAdmin = Boolean(jfPolicy.IsAdministrator);
    const jfDisabled = Boolean(jfPolicy.IsDisabled);
    const nextJfUsername = jfUser?.Name ? String(jfUser.Name).trim() : oldJfUsername;

    const seerrUser = jfNorm ? seerrMap.get(jfNorm) || null : null;
    const seerrUserId =
      seerrUser && Number.isFinite(Number(seerrUser.id)) ? Number(seerrUser.id) : null;
    const seerrPermissions = seerrUser ? Number(seerrUser.permissions || 0) : 0;
    const seerrIsAdmin = Boolean(
      seerrUser && (Number(seerrUser.id) === 1 || (seerrPermissions & 2) !== 0)
    );
    const shouldRevokeSeerr = Boolean(seerrUserId && !seerrIsAdmin && seerrPermissions !== 0);
    const shouldRestoreSeerr = Boolean(
      seerrUserId && !seerrIsAdmin && seerrPermissions === 0 && seerrDefaultPermissions > 0
    );

    const isProtected = rowProtected || jfIsAdmin;
    const nameChanged =
      nextDcUsername !== oldDcUsername ||
      nextDcDisplay !== oldDcDisplay ||
      nextJfUsername !== oldJfUsername ||
      (jfIsAdmin && !rowProtected);

    if (isProtected) {
      if (nameChanged) {
        actions.push({
          json: {
            action: 'sync_status',
            discordUserId,
            discordUsername: nextDcUsername,
            discordDisplayName: nextDcDisplay,
            jellyfinUserId,
            jellyfinUsername: nextJfUsername,
            status: linkStatus,
            isProtected: true,
            shouldRemoveWatcher: false,
            logRestore: false,
            reason: 'Cached profile refreshed (protected/admin account).',
            disabledPolicy: null,
            sessions: [],
            seerrUserId,
            shouldRevokeSeerr: false,
            shouldRestoreSeerr: false,
            seerrDefaultPermissions,
            syncedAt,
          },
        });
      }
      continue;
    }

    if (!jfExists) {
      actions.push({
        json: {
          action: 'jellyfin_deleted',
          discordUserId,
          discordUsername: nextDcUsername,
          discordDisplayName: nextDcDisplay,
          jellyfinUserId,
          jellyfinUsername: nextJfUsername,
          status: 'unlinked',
          isProtected: false,
          shouldRemoveWatcher: hasWatcher,
          logRestore: false,
          reason: 'Jellyfin account no longer exists on the server.',
          disabledPolicy: null,
          sessions: [],
          seerrUserId,
          shouldRevokeSeerr,
          shouldRestoreSeerr: false,
          seerrDefaultPermissions,
          syncedAt,
        },
      });
      continue;
    }

    if (!dcInGuild || !hasWatcher) {
      if (jfDisabled && linkStatus === 'disabled' && !shouldRevokeSeerr) {
        continue;
      }
      const reason = !dcInGuild
        ? 'Discord user is no longer in Thirio Home Theater.'
        : 'Discord user no longer has the Watcher role.';
      actions.push({
        json: {
          action: 'disable_jellyfin',
          discordUserId,
          discordUsername: nextDcUsername,
          discordDisplayName: nextDcDisplay,
          jellyfinUserId,
          jellyfinUsername: nextJfUsername,
          status: 'disabled',
          isProtected: false,
          shouldRemoveWatcher: false,
          logRestore: false,
          reason,
          disabledPolicy: { ...jfPolicy, IsDisabled: true },
          sessions: sessByUser.get(jfKey) || [],
          seerrUserId,
          shouldRevokeSeerr,
          shouldRestoreSeerr: false,
          seerrDefaultPermissions,
          syncedAt,
        },
      });
      continue;
    }

    if (jfDisabled) {
      actions.push({
        json: {
          action: 'remove_watcher',
          discordUserId,
          discordUsername: nextDcUsername,
          discordDisplayName: nextDcDisplay,
          jellyfinUserId,
          jellyfinUsername: nextJfUsername,
          status: 'disabled',
          isProtected: false,
          shouldRemoveWatcher: true,
          logRestore: false,
          reason: 'Linked Jellyfin account is disabled.',
          disabledPolicy: null,
          sessions: [],
          seerrUserId,
          shouldRevokeSeerr,
          shouldRestoreSeerr: false,
          seerrDefaultPermissions,
          syncedAt,
        },
      });
      continue;
    }

    if (linkStatus !== 'active') {
      actions.push({
        json: {
          action: 'sync_status',
          discordUserId,
          discordUsername: nextDcUsername,
          discordDisplayName: nextDcDisplay,
          jellyfinUserId,
          jellyfinUsername: nextJfUsername,
          status: 'active',
          isProtected: false,
          shouldRemoveWatcher: false,
          logRestore: true,
          reason: 'Both Discord Watcher role and Jellyfin account are active again.',
          disabledPolicy: null,
          sessions: [],
          seerrUserId,
          shouldRevokeSeerr: false,
          shouldRestoreSeerr,
          seerrDefaultPermissions,
          syncedAt,
        },
      });
      continue;
    }

    if (nameChanged) {
      actions.push({
        json: {
          action: 'sync_status',
          discordUserId,
          discordUsername: nextDcUsername,
          discordDisplayName: nextDcDisplay,
          jellyfinUserId,
          jellyfinUsername: nextJfUsername,
          status: 'active',
          isProtected: false,
          shouldRemoveWatcher: false,
          logRestore: false,
          reason: 'Cached profile refreshed.',
          disabledPolicy: null,
          sessions: [],
          seerrUserId,
          shouldRevokeSeerr: false,
          shouldRestoreSeerr: false,
          seerrDefaultPermissions,
          syncedAt,
        },
      });
    }
  }

  return actions;
}

// @ts-ignore Top-level return in n8n execution scope
return main();