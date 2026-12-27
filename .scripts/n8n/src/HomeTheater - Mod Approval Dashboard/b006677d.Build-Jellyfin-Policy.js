// @id: b006677d-6cae-45b3-a4ff-633d50d1e21a

function main() {
  const cfg = $('Configuration').first()?.json ?? {};
  const created = $('Create Jellyfin User').first()?.json ?? {};
  const jellyfinUserId = String(created.Id || '').trim();
  const basePolicy = created.Policy && typeof created.Policy === 'object' ? created.Policy : {};

  const rawFolders = $input.all();
  /** @type {Array<Record<string, any>>} */
  const folders = [];
  for (const item of rawFolders) {
    const j = item?.json;
    if (!j || j.error) continue;
    if (Array.isArray(j)) {
      for (const f of j) {
        if (f && typeof f === 'object') folders.push(f);
      }
    } else if (typeof j === 'object' && (j.ItemId || j.Name)) {
      folders.push(j);
    }
  }

  const enableAllFolders = Boolean(cfg.jellyfinEnableAllFolders);
  /** @type {string[]} */
  const warnings = [];
  /** @type {string[]} */
  const enabledFolders = [];

  if (!enableAllFolders) {
    const rawAllowed = cfg.jellyfinAllowedLibraries;
    /** @type {string[]} */
    let allowedList = [];
    if (Array.isArray(rawAllowed)) {
      allowedList = rawAllowed.map((v) => String(v || '').trim()).filter(Boolean);
    } else if (typeof rawAllowed === 'string') {
      allowedList = rawAllowed.split(',').map((v) => v.trim()).filter(Boolean);
    }

    for (const entry of allowedList) {
      const target = entry.toLowerCase();
      const hit = folders.find(
        (f) =>
          String(f.ItemId || '').trim().toLowerCase() === target ||
          String(f.Name || '').trim().toLowerCase() === target
      );
      if (hit && hit.ItemId) {
        const idStr = String(hit.ItemId);
        if (!enabledFolders.includes(idStr)) enabledFolders.push(idStr);
      } else {
        warnings.push('Jellyfin library not found: ' + entry);
      }
    }
    if (allowedList.length > 0 && enabledFolders.length === 0) {
      warnings.push('No configured Jellyfin libraries matched; user has 0 libraries enabled.');
    }
  }

  const policyPayload = {
    ...basePolicy,
    IsAdministrator: false,
    EnableContentDeletion: false,
    EnableAllFolders: enableAllFolders,
    EnabledFolders: enableAllFolders ? [] : enabledFolders,
    EnableRemoteAccess: cfg.jellyfinEnableRemoteAccess !== false,
    EnableContentDownloading: Boolean(cfg.jellyfinEnableContentDownloading),
    EnableVideoPlaybackTranscoding: cfg.jellyfinEnableTranscoding !== false,
    EnableAudioPlaybackTranscoding: cfg.jellyfinEnableTranscoding !== false,
    EnablePlaybackRemuxing: cfg.jellyfinEnableTranscoding !== false,
    MaxActiveSessions: Number(cfg.jellyfinMaxActiveSessions ?? 2),
  };

  return [{ json: { jellyfinUserId, policyPayload, warnings } }];
}

// @ts-ignore Top-level return in n8n execution scope
return main();
