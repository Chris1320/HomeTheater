// @id: 2eee6dfc-3430-4360-b654-1f5782caeae7

/** @this {any} */
async function main() {
  const item = $input.first();
  if (!item || item.json?.error || !item.binary || !item.binary.data) {
    return [{ json: { ok: false, contentType: 'image/png', avatarBase64: '' } }];
  }

  const bin = item.binary.data;
  const rawMime = String(bin.mimeType || '').split(';')[0].trim().toLowerCase();
  const allowed = ['image/png', 'image/jpeg', 'image/webp'];
  const contentType = allowed.includes(rawMime) ? rawMime : 'image/png';

  let avatarBase64 = '';
  try {
    if (this?.helpers && typeof this.helpers.getBinaryDataBuffer === 'function') {
      const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
      if (buf && buf.length > 0) {
        avatarBase64 = Buffer.from(buf).toString('base64');
      }
    }
  } catch {}

  if (!avatarBase64 && typeof bin.data === 'string' && !bin.data.startsWith('filesystem-v2:')) {
    avatarBase64 = bin.data.replace(/^data:image\/[a-z0-9.+-]+;base64,/i, '').trim();
  }

  if (!avatarBase64) {
    return [{ json: { ok: false, contentType: 'image/png', avatarBase64: '' } }];
  }

  return [{ json: { ok: true, contentType, avatarBase64 } }];
}

// @ts-ignore Top-level return and n8n execution context
return main.call(this);