// @id: 42550d70-e09e-4b98-8e81-47e1bfe6423a

/**
 * @param {any} n
 * @returns {number}
 */
function seasonSortKey(n) {
  const num = Number(n);
  if (!Number.isFinite(num) || num < 0) return 2000000;
  if (num === 0) return 1000000;
  return Math.floor(num);
}

/**
 * @param {any} n
 * @returns {number}
 */
function episodeSortKey(n) {
  const num = Number(n);
  if (!Number.isFinite(num) || num < 0) return 1000000;
  return Math.floor(num);
}

function main() {
  const cfg = $('Flush Configuration').first()?.json ?? {};
  const rawRows = $input.all().map((item) => item.json);
  const now = Date.now();

  const quietWindowSec = Math.max(
    30,
    Math.min(3600, Number(cfg.batchQuietWindowSeconds ?? 180) || 180)
  );
  const maxWaitSec = Math.max(
    quietWindowSec,
    Math.min(86400, Number(cfg.batchMaxWaitSeconds ?? 900) || 900)
  );
  const staleRecoveryMin = Math.max(
    2,
    Math.min(1440, Number(cfg.staleFlushRecoveryMinutes ?? 10) || 10)
  );

  const quietWindowMs = quietWindowSec * 1000;
  const maxBatchWaitMs = maxWaitSec * 1000;
  const staleRecoveryMs = staleRecoveryMin * 60 * 1000;

  /** @type {Map<string, Map<string, Record<string, any>>>} */
  const groups = new Map();

  for (const row of rawRows) {
    if (!row || typeof row !== 'object') continue;
    const itemId = String(row.item_id || '').trim();
    const groupKey = String(row.group_key || '').trim();
    if (!itemId || !groupKey) continue;

    const status = String(row.status || 'pending').trim().toLowerCase();
    const flushedAtMs = Number(row.flushed_at_ms || 0);
    const isPending = status === 'pending';
    const isStaleFlushing =
      status === 'flushing' &&
      Number.isFinite(flushedAtMs) &&
      flushedAtMs > 0 &&
      now - flushedAtMs >= staleRecoveryMs;

    if (!isPending && !isStaleFlushing) continue;

    let itemMap = groups.get(groupKey);
    if (!itemMap) {
      itemMap = new Map();
      groups.set(groupKey, itemMap);
    }

    const existing = itemMap.get(itemId);
    const queuedAtMs = Number(row.queued_at_ms || 0);
    const existingQueuedAtMs = existing ? Number(existing.queued_at_ms || 0) : -1;
    if (!existing || queuedAtMs >= existingQueuedAtMs) {
      itemMap.set(itemId, row);
    }
  }

  /** @type {Array<{ json: Record<string, any> }>} */
  const ready = [];

  for (const [groupKey, itemMap] of groups.entries()) {
    const rows = Array.from(itemMap.values());
    if (rows.length === 0) continue;

    let oldestQueuedMs = Infinity;
    let newestQueuedMs = 0;
    for (const r of rows) {
      const q = Number(r.queued_at_ms || 0);
      if (Number.isFinite(q) && q > 0) {
        if (q < oldestQueuedMs) oldestQueuedMs = q;
        if (q > newestQueuedMs) newestQueuedMs = q;
      }
    }
    if (!Number.isFinite(oldestQueuedMs)) oldestQueuedMs = now;
    if (newestQueuedMs <= 0) newestQueuedMs = oldestQueuedMs;

    const quietElapsed = now - newestQueuedMs >= quietWindowMs;
    const maxWaitElapsed = now - oldestQueuedMs >= maxBatchWaitMs;
    if (!quietElapsed && !maxWaitElapsed) continue;

    rows.sort((a, b) => {
      const sDiff = seasonSortKey(a.season_number) - seasonSortKey(b.season_number);
      if (sDiff !== 0) return sDiff;
      const eDiff = episodeSortKey(a.episode_number) - episodeSortKey(b.episode_number);
      if (eDiff !== 0) return eDiff;
      return String(a.item_name || '').localeCompare(String(b.item_name || ''));
    });

    const first = rows[0];
    const rand = Math.random().toString(16).slice(2, 10);
    const batchId = 'batch_' + now.toString(36) + '_' + rand;

    ready.push({
      json: {
        batchId,
        flushedAtMs: now,
        groupKey,
        category: String(first.category || ''),
        channelId: String(first.channel_id || ''),
        roleId: String(first.role_id || ''),
        serverName: String(first.server_name || 'Thirio'),
        libraryName: String(first.library_name || ''),
        seriesId: String(first.series_id || ''),
        seriesName: String(first.series_name || ''),
        firstItemId: String(first.item_id || ''),
        episodeCount: rows.length,
        itemIds: rows.map((r) => String(r.item_id || '')),
        rows,
      },
    });
  }

  return ready;
}

// @ts-ignore Top-level return in n8n execution scope
return main();