// @id: d5ce7db1-f882-4ca7-bcac-b67f28540a38

function main() {
  const cfg = $('Configuration').first()?.json ?? {};
  const parsed = $('Convert to JSON').first()?.json ?? {};
  const detResp = $input.first()?.json ?? {};

  let prevAttempt = 0;
  try {
    const waitItem = $('Wait For Metadata').item;
    const n = Number(waitItem?.json?.attempt || 0);
    if (Number.isFinite(n) && n > 0) prevAttempt = n;
  } catch {
    prevAttempt = 0;
  }
  const attempt = prevAttempt + 1;

  const maxAttempts = Math.max(
    1,
    Math.min(20, Math.floor(Number(cfg.metadataMaxAttempts ?? 6) || 6))
  );
  const waitSeconds = Math.max(
    5,
    Math.min(300, Number(cfg.metadataWaitSeconds ?? 30) || 30)
  );

  const startedAtMs = Number(parsed.pollStartedAtMs || 0);
  const elapsedMs = startedAtMs > 0 ? Math.max(0, Date.now() - startedAtMs) : 0;
  const maxElapsedMs = Math.max(0, (maxAttempts - 1) * waitSeconds * 1000 - 2000);
  const reachedLimit =
    attempt >= maxAttempts ||
    (maxAttempts > 1 && startedAtMs > 0 && elapsedMs >= maxElapsedMs);

  const detStatus = Number(detResp.statusCode || 0);
  const detBody = detResp.body !== undefined ? detResp.body : detResp;
  /** @type {Array<Record<string, any>>} */
  const detItems = Array.isArray(detBody?.Items)
    ? detBody.Items
    : Array.isArray(detBody)
      ? detBody
      : [];
  /** @type {Record<string, any> | null} */
  const detailItem = detStatus === 200 && detItems.length > 0 ? detItems[0] : null;

  if (detStatus === 404 || detStatus === 400 || (detStatus === 200 && !detailItem)) {
    return [
      {
        json: {
          metadataReady: true,
          itemMissing: true,
          attempt,
          maxAttempts,
          waitReason: 'Item not found on Jellyfin.',
          detStatus,
          detailItem: null,
        },
      },
    ];
  }

  if (detStatus !== 200 || !detailItem) {
    const metadataReady = reachedLimit;
    const waitReason = reachedLimit
      ? 'Max attempts reached after Jellyfin HTTP ' + detStatus + '.'
      : 'Transient Jellyfin response (HTTP ' + detStatus + ').';
    return [
      {
        json: {
          metadataReady,
          itemMissing: false,
          attempt,
          maxAttempts,
          waitReason,
          detStatus,
          detailItem: null,
        },
      },
    ];
  }

  const effectiveType = String(detailItem.Type || parsed.itemType || '').trim();
  const itemPath = String(detailItem.Path || '').toLowerCase();
  const isPodcastPath = /\bpodcasts?\b/i.test(itemPath);

  if (effectiveType === 'Audio' && !isPodcastPath) {
    return [
      {
        json: {
          metadataReady: true,
          itemMissing: false,
          attempt,
          maxAttempts,
          waitReason: 'Non-podcast Audio skipped without waiting.',
          detStatus,
          detailItem,
        },
      },
    ];
  }

  const hasPrimaryImage = Boolean(detailItem?.ImageTags?.Primary);
  const hasSeriesPrimary = Boolean(detailItem?.SeriesPrimaryImageTag);
  const hasAlbumPrimary = Boolean(detailItem?.AlbumPrimaryImageTag);
  const hasOverview = Boolean(String(detailItem?.Overview || '').trim());
  const hasYear = Boolean(detailItem?.ProductionYear);
  const hasSeriesName = Boolean(String(detailItem?.SeriesName || '').trim());
  const hasSeasonEp =
    detailItem?.ParentIndexNumber !== undefined &&
    detailItem?.ParentIndexNumber !== null &&
    detailItem?.IndexNumber !== undefined &&
    detailItem?.IndexNumber !== null;
  const hasName = Boolean(String(detailItem?.Name || '').trim());

  /** @type {string[]} */
  const missing = [];
  if (effectiveType === 'Movie') {
    if (!hasPrimaryImage) missing.push('primary image');
    if (!hasOverview) missing.push('overview');
    if (!hasYear) missing.push('year');
  } else if (effectiveType === 'Episode' && !isPodcastPath) {
    if (!hasPrimaryImage) missing.push('primary image');
    if (!hasOverview) missing.push('overview');
    if (!hasSeriesName) missing.push('series name');
    if (!hasSeasonEp) missing.push('season/episode number');
    if (detailItem.SeriesId && !hasSeriesPrimary) missing.push('series primary image');
  } else if (
    (effectiveType === 'Episode' && isPodcastPath) ||
    (effectiveType === 'Audio' && isPodcastPath) ||
    effectiveType === 'AudioBook' ||
    effectiveType === 'Book' ||
    effectiveType === 'MusicAlbum'
  ) {
    if (!hasName) missing.push('title');
    if (!hasPrimaryImage && !hasSeriesPrimary && !hasAlbumPrimary) {
      missing.push('artwork');
    }
  }

  let metadataReady = true;
  let waitReason = '';
  if (missing.length === 0) {
    metadataReady = true;
    waitReason = 'Metadata complete (attempt ' + attempt + '/' + maxAttempts + ').';
  } else if (reachedLimit) {
    metadataReady = true;
    waitReason =
      'Max attempts reached (' +
      attempt +
      '/' +
      maxAttempts +
      '); proceeding without: ' +
      missing.join(', ') +
      '.';
  } else {
    metadataReady = false;
    waitReason =
      'Waiting for: ' +
      missing.join(', ') +
      ' (attempt ' +
      attempt +
      '/' +
      maxAttempts +
      ').';
  }

  return [
    {
      json: {
        metadataReady,
        itemMissing: false,
        attempt,
        maxAttempts,
        waitReason,
        detStatus,
        detailItem,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();