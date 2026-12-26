// @id: f629139d-31cc-42ac-be41-3fcca15b0f64

function main() {
  const target = $('Validate Purge Target').first()?.json ?? {};
  let seerrDeleted = false;
  let seerrNote = target.deleteSeerr ? 'Skipped (Seerr not configured)' : 'No';

  try {
    const resolved = $('Resolve Seerr Purge Target').first()?.json;
    if (resolved) {
      if (resolved.canDeleteSeerr) {
        try {
          const del = $('Delete Seerr User').first()?.json ?? {};
          const st = Number(del.statusCode || 0);
          if (st >= 200 && st < 300) {
            seerrDeleted = true;
            seerrNote = 'Yes (ID ' + resolved.seerrUserId + ')';
          } else {
            seerrNote = 'Failed (HTTP ' + st + ')';
          }
        } catch {
          seerrNote = 'Failed (request error)';
        }
      } else if (resolved.seerrNote) {
        seerrNote = String(resolved.seerrNote);
      }
    }
  } catch {}

  return [
    {
      json: {
        discordUserId: String(target.discordUserId || ''),
        discordUsername: String(target.discordUsername || ''),
        jellyfinUserId: String(target.jellyfinUserId || ''),
        jellyfinUsername: String(target.jellyfinUsername || ''),
        deleteJellyfin: Boolean(target.deleteJellyfin),
        deleteRequests: Boolean(target.deleteRequests),
        seerrDeleted,
        seerrNote,
        reviewedBy: String(target.reviewedBy || 'moderator'),
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();