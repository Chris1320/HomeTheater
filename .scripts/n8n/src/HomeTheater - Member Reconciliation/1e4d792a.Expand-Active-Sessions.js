// @id: 1e4d792a-c6f3-4d7e-8223-92d54ff7a799

function main() {
  const items = $('Route Reconciliation Action').all(0);
  /** @type {Array<{ json: { sessionId: string, deviceId: string, isPlaying: boolean } }>} */
  const out = [];
  for (const item of items) {
    const sessions = Array.isArray(item?.json?.sessions) ? item.json.sessions : [];
    for (const s of sessions) {
      const sessionId = String(s?.sessionId || '').trim();
      const deviceId = String(s?.deviceId || '').trim();
      if (!sessionId && !deviceId) continue;
      out.push({
        json: {
          sessionId,
          deviceId,
          isPlaying: Boolean(s?.isPlaying),
        },
      });
    }
  }
  return out;
}

// @ts-ignore Top-level return in n8n execution scope
return main();