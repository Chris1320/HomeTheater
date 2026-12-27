// @id: 79240dc8-82f6-4b70-991d-7af503376016

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
  0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
  0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);
const SHA256_H0 = new Uint32Array([
  0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
  0x1f83d9ab, 0x5be0cd19,
]);
const SHA256_W = new Uint32Array(64);

/**
 * @param {Uint32Array} state
 * @param {Uint8Array} block
 * @param {number} offset
 */
function sha256Compress(state, block, offset) {
  for (let i = 0; i < 16; i++) {
    const j = offset + i * 4;
    SHA256_W[i] =
      ((block[j] << 24) |
        (block[j + 1] << 16) |
        (block[j + 2] << 8) |
        block[j + 3]) >>>
      0;
  }
  for (let i = 16; i < 64; i++) {
    const s0 =
      ((SHA256_W[i - 15] >>> 7) | (SHA256_W[i - 15] << 25)) ^
      ((SHA256_W[i - 15] >>> 18) | (SHA256_W[i - 15] << 14)) ^
      (SHA256_W[i - 15] >>> 3);
    const s1 =
      ((SHA256_W[i - 2] >>> 17) | (SHA256_W[i - 2] << 15)) ^
      ((SHA256_W[i - 2] >>> 19) | (SHA256_W[i - 2] << 13)) ^
      (SHA256_W[i - 2] >>> 10);
    SHA256_W[i] = (SHA256_W[i - 16] + s0 + SHA256_W[i - 7] + s1) >>> 0;
  }
  let a = state[0];
  let b = state[1];
  let c = state[2];
  let d = state[3];
  let e = state[4];
  let f = state[5];
  let g = state[6];
  let h = state[7];
  for (let i = 0; i < 64; i++) {
    const S1 =
      ((e >>> 6) | (e << 26)) ^
      ((e >>> 11) | (e << 21)) ^
      ((e >>> 25) | (e << 7));
    const ch = (e & f) ^ (~e & g);
    const t1 = (h + S1 + ch + SHA256_K[i] + SHA256_W[i]) >>> 0;
    const S0 =
      ((a >>> 2) | (a << 30)) ^
      ((a >>> 13) | (a << 19)) ^
      ((a >>> 22) | (a << 10));
    const maj = (a & b) ^ (a & c) ^ (b & c);
    const t2 = (S0 + maj) >>> 0;
    h = g;
    g = f;
    f = e;
    e = (d + t1) >>> 0;
    d = c;
    c = b;
    b = a;
    a = (t1 + t2) >>> 0;
  }
  state[0] = (state[0] + a) >>> 0;
  state[1] = (state[1] + b) >>> 0;
  state[2] = (state[2] + c) >>> 0;
  state[3] = (state[3] + d) >>> 0;
  state[4] = (state[4] + e) >>> 0;
  state[5] = (state[5] + f) >>> 0;
  state[6] = (state[6] + g) >>> 0;
  state[7] = (state[7] + h) >>> 0;
}

/**
 * @param {Uint8Array} msg
 * @returns {Uint8Array}
 */
function sha256(msg) {
  const len = msg.length;
  const totalLen = Math.ceil((len + 9) / 64) * 64;
  const buf = new Uint8Array(totalLen);
  buf.set(msg);
  buf[len] = 0x80;
  const bitLenHi = Math.floor((len * 8) / 0x100000000);
  const bitLenLo = (len * 8) >>> 0;
  buf[totalLen - 8] = (bitLenHi >>> 24) & 0xff;
  buf[totalLen - 7] = (bitLenHi >>> 16) & 0xff;
  buf[totalLen - 6] = (bitLenHi >>> 8) & 0xff;
  buf[totalLen - 5] = bitLenHi & 0xff;
  buf[totalLen - 4] = (bitLenLo >>> 24) & 0xff;
  buf[totalLen - 3] = (bitLenLo >>> 16) & 0xff;
  buf[totalLen - 2] = (bitLenLo >>> 8) & 0xff;
  buf[totalLen - 1] = bitLenLo & 0xff;
  const state = new Uint32Array(SHA256_H0);
  for (let off = 0; off < totalLen; off += 64) sha256Compress(state, buf, off);
  const out = new Uint8Array(32);
  for (let i = 0; i < 8; i++) {
    out[i * 4] = (state[i] >>> 24) & 0xff;
    out[i * 4 + 1] = (state[i] >>> 16) & 0xff;
    out[i * 4 + 2] = (state[i] >>> 8) & 0xff;
    out[i * 4 + 3] = state[i] & 0xff;
  }
  return out;
}

/**
 * @param {Uint8Array} keyBytes
 * @param {Uint8Array} dataBytes
 * @returns {Uint8Array}
 */
function hmacSha256(keyBytes, dataBytes) {
  const k = keyBytes.length > 64 ? sha256(keyBytes) : keyBytes;
  const ipad = new Uint8Array(64 + dataBytes.length);
  const opad = new Uint8Array(96);
  for (let i = 0; i < 64; i++) {
    const kb = i < k.length ? k[i] : 0;
    ipad[i] = kb ^ 0x36;
    opad[i] = kb ^ 0x5c;
  }
  ipad.set(dataBytes, 64);
  opad.set(sha256(ipad), 64);
  return sha256(opad);
}

/**
 * @param {Uint8Array} a
 * @param {Uint8Array} b
 * @returns {boolean}
 */
function constTimeEq(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

/**
 * @param {Uint8Array} bytes
 * @returns {string}
 */
function toBase64Url(bytes) {
  return Buffer.from(bytes)
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '');
}

/**
 * @param {string} str
 * @returns {Uint8Array}
 */
function fromBase64Url(str) {
  const pad = '='.repeat((4 - (str.length % 4)) % 4);
  const b64 = (str + pad).replace(/-/g, '+').replace(/_/g, '/');
  return new Uint8Array(Buffer.from(b64, 'base64'));
}

/**
 * @param {string} rawKey
 * @returns {Uint8Array | null}
 */
function deriveKeyBytes(rawKey) {
  const trimmed = String(rawKey || '').trim();
  if (/^[0-9a-fA-F]{64}$/.test(trimmed)) {
    const out = new Uint8Array(32);
    for (let i = 0; i < 32; i++) {
      out[i] = parseInt(trimmed.slice(i * 2, i * 2 + 2), 16);
    }
    return out;
  }
  if (trimmed.length >= 16) {
    return sha256(new Uint8Array(Buffer.from(trimmed, 'utf8')));
  }
  return null;
}

/**
 * @param {number} count
 * @param {string} entropySeed
 * @returns {Uint8Array}
 */
function randomBytes(count, entropySeed) {
  const webCrypto = globalThis.crypto;
  if (webCrypto && typeof webCrypto.getRandomValues === 'function') {
    const buf = new Uint8Array(count);
    webCrypto.getRandomValues(buf);
    return buf;
  }
  const digest = sha256(
    new Uint8Array(
      Buffer.from(
        Date.now() + ':' + Math.random() + ':' + entropySeed + ':' + count,
        'utf8'
      )
    )
  );
  return digest.slice(0, count);
}

/**
 * @param {Uint8Array} keyBytes
 * @param {Record<string, any>} payloadObj
 * @returns {string}
 */
function signToken(keyBytes, payloadObj) {
  const payloadB64 = toBase64Url(
    new Uint8Array(Buffer.from(JSON.stringify(payloadObj), 'utf8'))
  );
  const sig = hmacSha256(
    keyBytes,
    new Uint8Array(Buffer.from(payloadB64, 'utf8'))
  );
  return payloadB64 + '.' + toBase64Url(sig);
}

/**
 * @param {Uint8Array} keyBytes
 * @param {string} tokenStr
 * @param {string} expectedPurpose
 * @returns {{ ok: boolean, payload: Record<string, any> | null, error: string }}
 */
function verifyToken(keyBytes, tokenStr, expectedPurpose) {
  const parts = String(tokenStr || '').split('.');
  if (parts.length !== 2 || !parts[0] || !parts[1]) {
    return { ok: false, payload: null, error: 'Malformed verification token.' };
  }
  try {
    const expectedSig = hmacSha256(
      keyBytes,
      new Uint8Array(Buffer.from(parts[0], 'utf8'))
    );
    const actualSig = fromBase64Url(parts[1]);
    if (!constTimeEq(expectedSig, actualSig)) {
      return { ok: false, payload: null, error: 'Invalid verification token signature.' };
    }
    const payload = JSON.parse(
      Buffer.from(fromBase64Url(parts[0])).toString('utf8')
    );
    const nowSec = Math.floor(Date.now() / 1000);
    if (!payload || typeof payload !== 'object') {
      return { ok: false, payload: null, error: 'Invalid verification token payload.' };
    }
    if (payload.purpose !== expectedPurpose) {
      return { ok: false, payload: null, error: 'Unexpected token purpose.' };
    }
    if (!payload.exp || Number(payload.exp) < nowSec) {
      return { ok: false, payload: null, error: 'Session expired. Please sign in with Discord again.' };
    }
    return { ok: true, payload, error: '' };
  } catch {
    return { ok: false, payload: null, error: 'Could not verify session token.' };
  }
}

/**
 * @param {string} portalBaseUrl
 * @param {string} kind
 * @param {string} title
 * @param {string} message
 * @param {boolean} canRetry
 * @returns {string}
 */
function buildStatusRedirect(portalBaseUrl, kind, title, message, canRetry) {
  const payload = { kind, title, message, canRetry };
  const encoded = toBase64Url(
    new Uint8Array(Buffer.from(JSON.stringify(payload), 'utf8'))
  );
  return portalBaseUrl + '/11a6b223-0bc0-4a74-8e6d-9ae488adea72#status=' + encodeURIComponent(encoded);
}

function main() {
  const ctx = $('Detect Route & Context').first()?.json ?? {};
  const cfg = $('Configuration').first()?.json ?? {};
  const secretsRaw = $('Secrets (Global Constants)').first()?.json ?? {};
  const secrets =
    secretsRaw.constants && typeof secretsRaw.constants === 'object'
      ? secretsRaw.constants
      : secretsRaw;
  const member = $('Evaluate Guild Membership').first()?.json ?? {};

  const portalBaseUrl = String(ctx.portalBaseUrl || '');
  const discordUsername = String(member.discordUsername || '').toLowerCase();
  const items = $input.all();

  if (items.length === 1 && items[0]?.json?.error) {
    return [
      {
        json: {
          redirectUrl: buildStatusRedirect(
            portalBaseUrl,
            'error',
            'Jellyfin Unavailable',
            'Could not reach Jellyfin to check username availability. Please notify a moderator or try again shortly.',
            true
          ),
        },
      },
    ];
  }

  /** @type {Array<Record<string, any>>} */
  const users = [];
  for (const item of items) {
    const j = item?.json;
    if (!j) continue;
    if (Array.isArray(j)) {
      for (const entry of j) {
        if (entry && typeof entry === 'object') users.push(entry);
      }
    } else if (typeof j === 'object') {
      if (j.Name || j.Id) users.push(j);
      else if (Array.isArray(j.Items)) {
        for (const entry of j.Items) {
          if (entry && typeof entry === 'object') users.push(entry);
        }
      }
    }
  }

  const exists = users.some(
    (u) => String(u.Name || '').trim().toLowerCase() === discordUsername
  );
  if (exists) {
    return [
      {
        json: {
          redirectUrl: buildStatusRedirect(
            portalBaseUrl,
            'warn',
            'Jellyfin Account Already Exists',
            'A Jellyfin account named "' + discordUsername + '" already exists. Please reach out to a moderator in Discord for help.',
            false
          ),
        },
      },
    ];
  }

  const keyBytes = deriveKeyBytes(String(secrets.encryption_key || ''));
  if (!keyBytes) {
    return [
      {
        json: {
          redirectUrl: buildStatusRedirect(
            portalBaseUrl,
            'error',
            'Setup Incomplete',
            'Encryption key is not configured.',
            false
          ),
        },
      },
    ];
  }

  const regToken = signToken(keyBytes, {
    purpose: 'ht_reg_v1',
    discordUserId: String(member.discordUserId || ''),
    discordUsername,
    discordDisplayName: String(member.discordDisplayName || discordUsername),
    discordAvatarUrl: String(member.discordAvatarUrl || ''),
    minPwLen: Number(cfg.minPwLength ?? 10),
    requireSpecial: Boolean(cfg.requireSpecialChar),
    exp: Math.floor(Date.now() / 1000) + 900,
  });

  return [
    {
      json: {
        redirectUrl: portalBaseUrl + '/11a6b223-0bc0-4a74-8e6d-9ae488adea72#reg=' + encodeURIComponent(regToken),
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();