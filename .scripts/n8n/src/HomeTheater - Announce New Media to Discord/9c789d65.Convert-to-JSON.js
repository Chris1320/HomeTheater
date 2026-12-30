// @id: 9c789d65-23b1-4363-980e-1245f2c9ec4a

/**
 * @param {string} skipReason
 */
function skip(skipReason) {
  return [
    {
      json: {
        shouldLookup: false,
        skipReason,
        itemId: '',
        itemType: '',
        pollStartedAtMs: 0,
        payload: {},
      },
    },
  ];
}

function main() {
  const cfg = $('Configuration').first()?.json ?? {};
  const rawBody = $('Webhook').first()?.json?.body;

  /** @type {Record<string, any>} */
  let payload = {};
  if (typeof rawBody === 'string') {
    try {
      const parsed = JSON.parse(rawBody);
      if (parsed && typeof parsed === 'object') {
        payload = parsed;
      } else {
        return skip('Webhook body JSON is not an object.');
      }
    } catch {
      return skip('Invalid JSON in webhook body.');
    }
  } else if (rawBody && typeof rawBody === 'object') {
    payload = rawBody;
  } else {
    return skip('Empty webhook body.');
  }

  const notificationType = String(payload.NotificationType || '').trim();
  if (notificationType && notificationType !== 'ItemAdded') {
    return skip('Ignored NotificationType: ' + notificationType);
  }

  const expectedServerId = String(cfg.jellyfinServerId || '').trim().toLowerCase();
  const actualServerId = String(payload.ServerId || '').trim().toLowerCase();
  if (expectedServerId && actualServerId !== expectedServerId) {
    return skip('ServerId mismatch.');
  }

  const itemId = String(payload.ItemId || '').trim();
  if (!itemId || !/^[a-f0-9-]{8,64}$/i.test(itemId)) {
    return skip('Missing or invalid ItemId.');
  }

  const itemType = String(payload.ItemType || '').trim();
  const candidates = ['Movie', 'Episode', 'MusicAlbum', 'Book', 'AudioBook', 'Audio'];
  if (!candidates.includes(itemType)) {
    return skip('Ignored ItemType: ' + (itemType || 'unknown'));
  }

  return [
    {
      json: {
        shouldLookup: true,
        skipReason: '',
        itemId,
        itemType,
        pollStartedAtMs: Date.now(),
        payload,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();