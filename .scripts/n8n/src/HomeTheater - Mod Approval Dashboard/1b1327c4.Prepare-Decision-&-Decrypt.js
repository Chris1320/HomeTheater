// @id: 1b1327c4-867a-4d1d-a5aa-79ac99d54446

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
 * @param {number} a
 * @param {number} b
 * @returns {number}
 */
function gf256Mul(a, b) {
  let res = 0;
  let aa = a;
  let bb = b;
  for (let i = 0; i < 8; i++) {
    if ((bb & 1) !== 0) res ^= aa;
    const hi = aa & 0x80;
    aa = (aa << 1) & 0xff;
    if (hi !== 0) aa ^= 0x1b;
    bb >>>= 1;
  }
  return res;
}

/**
 * @param {number} a
 * @returns {number}
 */
function gf256Inv(a) {
  if (a === 0) return 0;
  let res = 1;
  let base = a;
  let exp = 254;
  while (exp > 0) {
    if ((exp & 1) !== 0) res = gf256Mul(res, base);
    base = gf256Mul(base, base);
    exp >>>= 1;
  }
  return res;
}

/**
 * @param {number} x
 * @param {number} shift
 * @returns {number}
 */
function rotl8(x, shift) {
  return ((x << shift) | (x >>> (8 - shift))) & 0xff;
}

/** @returns {Uint8Array} */
function buildAesSbox() {
  const sbox = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    const inv = gf256Inv(i);
    sbox[i] = inv ^ rotl8(inv, 1) ^ rotl8(inv, 2) ^ rotl8(inv, 3) ^ rotl8(inv, 4) ^ 0x63;
  }
  return sbox;
}

const AES_SBOX = buildAesSbox();
const AES_RCON = new Uint8Array([0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40]);

/**
 * @param {number} x
 * @returns {number}
 */
function xtime(x) {
  return ((x << 1) ^ ((x & 0x80) !== 0 ? 0x1b : 0)) & 0xff;
}

/**
 * @param {Uint8Array} key
 * @returns {Uint8Array}
 */
function aes256ExpandKey(key) {
  const rk = new Uint8Array(240);
  rk.set(key.subarray(0, 32), 0);
  const temp = new Uint8Array(4);
  for (let word = 8; word < 60; word++) {
    const prev = (word - 1) * 4;
    temp[0] = rk[prev];
    temp[1] = rk[prev + 1];
    temp[2] = rk[prev + 2];
    temp[3] = rk[prev + 3];
    if (word % 8 === 0) {
      const t0 = temp[0];
      temp[0] = AES_SBOX[temp[1]] ^ AES_RCON[word / 8];
      temp[1] = AES_SBOX[temp[2]];
      temp[2] = AES_SBOX[temp[3]];
      temp[3] = AES_SBOX[t0];
    } else if (word % 8 === 4) {
      temp[0] = AES_SBOX[temp[0]];
      temp[1] = AES_SBOX[temp[1]];
      temp[2] = AES_SBOX[temp[2]];
      temp[3] = AES_SBOX[temp[3]];
    }
    const base = (word - 8) * 4;
    const dst = word * 4;
    rk[dst] = rk[base] ^ temp[0];
    rk[dst + 1] = rk[base + 1] ^ temp[1];
    rk[dst + 2] = rk[base + 2] ^ temp[2];
    rk[dst + 3] = rk[base + 3] ^ temp[3];
  }
  return rk;
}

/**
 * @param {Uint8Array} roundKeys
 * @param {Uint8Array} input
 * @returns {Uint8Array}
 */
function aes256EncryptBlock(roundKeys, input) {
  const s = new Uint8Array(16);
  for (let i = 0; i < 16; i++) s[i] = input[i] ^ roundKeys[i];
  for (let round = 1; round <= 14; round++) {
    for (let i = 0; i < 16; i++) s[i] = AES_SBOX[s[i]];
    const t1 = s[1];
    s[1] = s[5];
    s[5] = s[9];
    s[9] = s[13];
    s[13] = t1;
    const t2 = s[2];
    const t6 = s[6];
    s[2] = s[10];
    s[6] = s[14];
    s[10] = t2;
    s[14] = t6;
    const t15 = s[15];
    s[15] = s[11];
    s[11] = s[7];
    s[7] = s[3];
    s[3] = t15;
    if (round < 14) {
      for (let c = 0; c < 16; c += 4) {
        const a0 = s[c];
        const a1 = s[c + 1];
        const a2 = s[c + 2];
        const a3 = s[c + 3];
        s[c] = xtime(a0) ^ xtime(a1) ^ a1 ^ a2 ^ a3;
        s[c + 1] = a0 ^ xtime(a1) ^ xtime(a2) ^ a2 ^ a3;
        s[c + 2] = a0 ^ a1 ^ xtime(a2) ^ xtime(a3) ^ a3;
        s[c + 3] = xtime(a0) ^ a0 ^ a1 ^ a2 ^ xtime(a3);
      }
    }
    const rOff = round * 16;
    for (let i = 0; i < 16; i++) s[i] ^= roundKeys[rOff + i];
  }
  return s;
}

/**
 * @param {Uint8Array} x
 * @param {Uint8Array} y
 * @returns {Uint8Array}
 */
function gf128Mul(x, y) {
  const z = new Uint8Array(16);
  const v = new Uint8Array(y);
  for (let i = 0; i < 128; i++) {
    if (((x[i >>> 3] >>> (7 - (i & 7))) & 1) !== 0) {
      for (let j = 0; j < 16; j++) z[j] ^= v[j];
    }
    const lsb = v[15] & 1;
    for (let j = 15; j > 0; j--) {
      v[j] = ((v[j] >>> 1) | ((v[j - 1] & 1) << 7)) & 0xff;
    }
    v[0] >>>= 1;
    if (lsb !== 0) v[0] ^= 0xe1;
  }
  return z;
}

/**
 * @param {Uint8Array} h
 * @param {Uint8Array} aad
 * @param {Uint8Array} ct
 * @returns {Uint8Array}
 */
function ghash(h, aad, ct) {
  /** @type {Uint8Array} */
  let y = new Uint8Array(16);
  const block = new Uint8Array(16);
  for (let off = 0; off < aad.length; off += 16) {
    block.fill(0);
    block.set(aad.subarray(off, Math.min(off + 16, aad.length)), 0);
    for (let i = 0; i < 16; i++) y[i] ^= block[i];
    y = gf128Mul(y, h);
  }
  for (let off = 0; off < ct.length; off += 16) {
    block.fill(0);
    block.set(ct.subarray(off, Math.min(off + 16, ct.length)), 0);
    for (let i = 0; i < 16; i++) y[i] ^= block[i];
    y = gf128Mul(y, h);
  }
  block.fill(0);
  const aadBitsHi = Math.floor((aad.length * 8) / 0x100000000);
  const aadBitsLo = (aad.length * 8) >>> 0;
  const ctBitsHi = Math.floor((ct.length * 8) / 0x100000000);
  const ctBitsLo = (ct.length * 8) >>> 0;
  block[0] = (aadBitsHi >>> 24) & 0xff;
  block[1] = (aadBitsHi >>> 16) & 0xff;
  block[2] = (aadBitsHi >>> 8) & 0xff;
  block[3] = aadBitsHi & 0xff;
  block[4] = (aadBitsLo >>> 24) & 0xff;
  block[5] = (aadBitsLo >>> 16) & 0xff;
  block[6] = (aadBitsLo >>> 8) & 0xff;
  block[7] = aadBitsLo & 0xff;
  block[8] = (ctBitsHi >>> 24) & 0xff;
  block[9] = (ctBitsHi >>> 16) & 0xff;
  block[10] = (ctBitsHi >>> 8) & 0xff;
  block[11] = ctBitsHi & 0xff;
  block[12] = (ctBitsLo >>> 24) & 0xff;
  block[13] = (ctBitsLo >>> 16) & 0xff;
  block[14] = (ctBitsLo >>> 8) & 0xff;
  block[15] = ctBitsLo & 0xff;
  for (let i = 0; i < 16; i++) y[i] ^= block[i];
  return gf128Mul(y, h);
}

/**
 * @param {Uint8Array} ctr
 */
function inc32(ctr) {
  for (let i = 15; i >= 12; i--) {
    const next = (ctr[i] + 1) & 0xff;
    ctr[i] = next;
    if (next !== 0) break;
  }
}

/**
 * @param {Uint8Array} roundKeys
 * @param {Uint8Array} icb
 * @param {Uint8Array} data
 * @returns {Uint8Array}
 */
function gctr(roundKeys, icb, data) {
  const out = new Uint8Array(data.length);
  const ctr = new Uint8Array(icb);
  for (let off = 0; off < data.length; off += 16) {
    const keystream = aes256EncryptBlock(roundKeys, ctr);
    const end = Math.min(off + 16, data.length);
    for (let i = off; i < end; i++) {
      out[i] = data[i] ^ keystream[i - off];
    }
    inc32(ctr);
  }
  return out;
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
 * @param {Uint8Array} keyBytes
 * @param {string} wireStr
 * @param {string} aadStr
 * @returns {{ ok: boolean, plaintext: string, error: string }}
 */
function decryptAes256Gcm(keyBytes, wireStr, aadStr) {
  const parts = String(wireStr || '').split(':');
  if (parts.length !== 4 || parts[0] !== 'v1') {
    return { ok: false, plaintext: '', error: 'Invalid encrypted payload format.' };
  }
  try {
    const iv = new Uint8Array(Buffer.from(parts[1], 'base64'));
    const tag = new Uint8Array(Buffer.from(parts[2], 'base64'));
    const ct = new Uint8Array(Buffer.from(parts[3], 'base64'));
    if (iv.length !== 12 || tag.length !== 16) {
      return { ok: false, plaintext: '', error: 'Invalid IV or authentication tag length.' };
    }
    const roundKeys = aes256ExpandKey(keyBytes);
    const h = aes256EncryptBlock(roundKeys, new Uint8Array(16));
    const j0 = new Uint8Array(16);
    j0.set(iv, 0);
    j0[15] = 1;
    const aad = new Uint8Array(Buffer.from(aadStr, 'utf8'));
    const s = ghash(h, aad, ct);
    const expectedTag = gctr(roundKeys, j0, s);
    if (!constTimeEq(expectedTag, tag)) {
      return { ok: false, plaintext: '', error: 'Authentication tag mismatch (wrong key or tampered data).' };
    }
    const cb = new Uint8Array(j0);
    inc32(cb);
    const pt = gctr(roundKeys, cb, ct);
    return { ok: true, plaintext: Buffer.from(pt).toString('utf8'), error: '' };
  } catch {
    return { ok: false, plaintext: '', error: 'Decryption failed.' };
  }
}

function main() {
  const parsed = $('Parse Decision Payload').first()?.json ?? {};
  const row = $input.first()?.json ?? {};
  const secretsRaw = $('Secrets (Global Constants)').first()?.json ?? {};
  const secrets =
    secretsRaw.constants && typeof secretsRaw.constants === 'object'
      ? secretsRaw.constants
      : secretsRaw;
  const reviewedAt = new Date().toISOString();

  if (!parsed.authOk) {
    return [{ json: { route: 'error', httpStatus: 401, error: String(parsed.authError || 'Session expired or invalid. Reload the page to sign in again.') } }];
  }
  if (!parsed.validPayload) {
    return [{ json: { route: 'error', httpStatus: 400, error: 'Missing requestUid or invalid action.' } }];
  }
  if (!row.request_uid) {
    return [{ json: { route: 'error', httpStatus: 404, error: 'Verification request not found.' } }];
  }
  if (String(row.status || '') !== 'pending') {
    return [
      {
        json: {
          route: 'error',
          httpStatus: 409,
          error: 'This request has already been processed (' + String(row.status || '') + ').',
        },
      },
    ];
  }

  const base = {
    requestUid: String(row.request_uid),
    discordUsername: String(row.discord_username || ''),
    discordUserId: String(row.discord_user_id || ''),
    discordDisplayName: String(row.discord_display_name || row.discord_username || ''),
    discordAvatarUrl: String(row.discord_avatar_url || '').trim(),
    reviewedBy: String(parsed.reviewedBy || 'moderator'),
    reason: String(parsed.reason || ''),
    reviewedAt,
  };

  if (parsed.action === 'deny') {
    return [{ json: { route: 'deny', ...base } }];
  }

  const keyBytes = deriveKeyBytes(String(secrets.encryption_key || ''));
  if (!keyBytes) {
    return [
      {
        json: {
          route: 'error',
          httpStatus: 500,
          error: 'Encryption key is not configured in HomeTheater Secrets.',
        },
      },
    ];
  }

  const dec = decryptAes256Gcm(
    keyBytes,
    String(row.password_encrypted || ''),
    base.discordUsername
  );
  if (!dec.ok) {
    return [
      {
        json: {
          route: 'error',
          httpStatus: 500,
          error: 'Failed to decrypt pending password. Verify HomeTheater Secrets encryption_key. (' + dec.error + ')',
        },
      },
    ];
  }

  return [{ json: { route: 'approve', ...base, secretValue: dec.plaintext } }];
}

// @ts-ignore Top-level return in n8n execution scope
return main();