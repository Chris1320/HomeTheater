// @id: 5d0201ef-f595-48a3-a6c5-595949a388a8

/**
 * @param {any} id
 * @returns {string}
 */
function normalizeJfId(id) {
  return String(id || '').trim().toLowerCase().replace(/-/g, '');
}

function main() {
  const target = $('Validate Purge Target').first()?.json ?? {};
  const resp = $('Fetch Seerr Users (Purge)').first()?.json ?? {};
  const status = Number(resp.statusCode || 0);
  const body = resp.body !== undefined ? resp.body : resp;
  const results = Array.isArray(body?.results)
    ? body.results
    : Array.isArray(body)
      ? body
      : null;

  if (status !== 200 || !results) {
    return [
      {
        json: {
          canDeleteSeerr: false,
          seerrUserId: null,
          seerrNote: 'Skipped (Seerr unreachable: HTTP ' + status + ')',
        },
      },
    ];
  }

  const jfNorm = normalizeJfId(target.jellyfinUserId);
  const hit = jfNorm
    ? results.find((/** @type {Record<string, any>} */ u) => normalizeJfId(u?.jellyfinUserId) === jfNorm)
    : null;

  if (!hit || hit.id === undefined || !Number.isFinite(Number(hit.id))) {
    return [
      {
        json: {
          canDeleteSeerr: false,
          seerrUserId: null,
          seerrNote: 'Not found in Seerr',
        },
      },
    ];
  }

  const seerrId = Number(hit.id);
  const perms = Number(hit.permissions || 0);
  if (seerrId === 1 || (perms & 2) !== 0) {
    return [
      {
        json: {
          canDeleteSeerr: false,
          seerrUserId: seerrId,
          seerrNote: 'Skipped (Seerr admin account)',
        },
      },
    ];
  }

  return [
    {
      json: {
        canDeleteSeerr: true,
        seerrUserId: seerrId,
        seerrNote: '',
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();