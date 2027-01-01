// @id: 05c3f712-4bed-46ba-9d1c-837ea8cb8215

function main() {
  const batches = $input.all();
  /** @type {Array<{ json: { itemId: string, batchId: string, flushedAtMs: number } }>} */
  const out = [];

  for (const item of batches) {
    const batch = item.json || {};
    const batchId = String(batch.batchId || '');
    const flushedAtMs = Number(batch.flushedAtMs || Date.now());
    const itemIds = Array.isArray(batch.itemIds) ? batch.itemIds : [];
    for (const rawId of itemIds) {
      const itemId = String(rawId || '').trim();
      if (!itemId || !batchId) continue;
      out.push({
        json: {
          itemId,
          batchId,
          flushedAtMs,
        },
      });
    }
  }

  return out;
}

// @ts-ignore Top-level return in n8n execution scope
return main();