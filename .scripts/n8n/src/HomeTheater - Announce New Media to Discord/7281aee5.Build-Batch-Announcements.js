// @id: 7281aee5-0db6-4861-8b29-74bdfdf8b5ab

/**
 * @param {any} text
 * @param {number} maxLen
 * @returns {string}
 */
function truncate(text, maxLen) {
  const s = String(text || '').replace(/\s+/g, ' ').trim();
  if (!s) return '';
  return s.length > maxLen ? s.slice(0, maxLen - 3).trimEnd() + '...' : s;
}

/**
 * @param {any} raw
 * @returns {number}
 */
function toIndexNum(raw) {
  if (raw === undefined || raw === null || raw === '') return -1;
  const num = Number(raw);
  if (!Number.isFinite(num) || num < 0) return -1;
  return Math.floor(num);
}

/**
 * @param {number} n
 * @returns {string}
 */
function padEp(n) {
  return String(Math.floor(n)).padStart(2, '0');
}

/**
 * @param {number} s
 * @returns {number}
 */
function seasonSortKey(s) {
  if (s < 0) return 2000000;
  if (s === 0) return 1000000;
  return Math.floor(s);
}

/**
 * @param {number} s
 * @returns {string}
 */
function seasonLabel(s) {
  return s === 0 ? 'Specials' : 'Season ' + s;
}

/**
 * @param {number[]} nums
 * @returns {Array<{ start: number, end: number }>}
 */
function collapseRanges(nums) {
  const unique = Array.from(new Set(nums.filter((n) => Number.isFinite(n) && n >= 0))).sort(
    (a, b) => a - b
  );
  /** @type {Array<{ start: number, end: number }>} */
  const ranges = [];
  for (const n of unique) {
    const last = ranges[ranges.length - 1];
    if (last && n === last.end + 1) {
      last.end = n;
    } else {
      ranges.push({ start: n, end: n });
    }
  }
  return ranges;
}

/**
 * @param {Array<{ start: number, end: number }>} ranges
 * @returns {string}
 */
function formatRangeText(ranges) {
  return ranges
    .map((r) => (r.start === r.end ? 'E' + padEp(r.start) : 'E' + padEp(r.start) + ' - E' + padEp(r.end)))
    .join(', ');
}

/**
 * @param {string} category
 * @returns {string}
 */
function pluralNounFor(category) {
  if (category === 'anime') return 'anime episodes';
  if (category === 'podcasts') return 'podcast episodes';
  return 'episodes';
}

/**
 * @param {string} category
 * @returns {number}
 */
function colorFor(category) {
  if (category === 'anime') return 15485081;
  if (category === 'podcasts') return 9133302;
  return 3900150;
}

/**
 * @param {string} raw
 * @returns {Record<string, any>}
 */
function safeParseJson(raw) {
  if (!raw || typeof raw !== 'string') return {};
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

function main() {
  const cfg = $('Flush Configuration').first()?.json ?? {};
  const jellyfinUrl = String(cfg.jellyfinUrl || '').trim().replace(/\/+$/, '');
  const batches = $('Restore Ready Batches').all();
  const seriesResps = $input.all();

  /** @type {Array<{ json: Record<string, any> }>} */
  const out = [];

  for (let i = 0; i < batches.length; i++) {
    const batch = batches[i]?.json ?? {};
    const batchId = String(batch.batchId || '');
    const channelId = String(batch.channelId || '');
    const roleId = String(batch.roleId || '');
    const category = String(batch.category || 'tv_shows');
    const serverName = String(batch.serverName || 'Thirio');
    const libraryName = String(batch.libraryName || '');
    const seriesId = String(batch.seriesId || '');
    const seriesName = String(batch.seriesName || '').trim();
    const firstItemId = String(batch.firstItemId || '');
    /** @type {Array<Record<string, any>>} */
    const rows = Array.isArray(batch.rows) ? batch.rows : [];
    if (!batchId || !channelId || !roleId || rows.length === 0) continue;

    /** @type {Array<Record<string, any>>} */
    const metas = rows.map((r) => safeParseJson(String(r.item_json || '')));

    if (rows.length === 1 && metas[0]?.discordPayload) {
      out.push({
        json: {
          batchId,
          channelId,
          category,
          episodeCount: 1,
          discordPayload: metas[0].discordPayload,
        },
      });
      continue;
    }

    const sResp = seriesResps[i]?.json ?? {};
    const sStatus = Number(sResp.statusCode || 0);
    const sBody = sResp.body !== undefined ? sResp.body : sResp;
    /** @type {Array<Record<string, any>>} */
    const sItems = Array.isArray(sBody?.Items)
      ? sBody.Items
      : Array.isArray(sBody)
        ? sBody
        : [];
    /** @type {Record<string, any> | null} */
    const seriesItem = sStatus === 200 && sItems.length > 0 ? sItems[0] : null;

    const count = rows.length;
    const pluralNoun = pluralNounFor(category);
    const color = colorFor(category);
    const firstMeta = metas[0] || {};
    const seriesYear = String(seriesItem?.ProductionYear || firstMeta.year || '').trim();

    /** @type {Map<number, { seasonId: string, epNums: number[], rowCount: number }>} */
    const seasonBuckets = new Map();
    /** @type {Array<Record<string, any>>} */
    const unnumberedRows = [];

    for (const r of rows) {
      const sNum = toIndexNum(r.season_number);
      const eNum = toIndexNum(r.episode_number);
      if (sNum < 0) {
        unnumberedRows.push(r);
        continue;
      }
      let bucket = seasonBuckets.get(sNum);
      if (!bucket) {
        bucket = {
          seasonId: String(r.season_id || '').trim(),
          epNums: [],
          rowCount: 0,
        };
        seasonBuckets.set(sNum, bucket);
      }
      if (!bucket.seasonId && r.season_id) {
        bucket.seasonId = String(r.season_id).trim();
      }
      if (eNum >= 0) bucket.epNums.push(eNum);
      bucket.rowCount += 1;
    }

    const distinctSeasons = Array.from(seasonBuckets.keys()).sort(
      (a, b) => seasonSortKey(a) - seasonSortKey(b)
    );

    let content = '<@&' + roleId + '> **' + count + ' new ' + pluralNoun + '** added to **' + serverName + '**!';
    let title = (seriesName || 'New Episodes') + (seriesYear ? ' (' + seriesYear + ')' : '');
    let urlId = seriesId || firstItemId;
    let episodesFieldValue = '';

    if (distinctSeasons.length === 1 && unnumberedRows.length === 0) {
      const sNum = distinctSeasons[0];
      const bucket = seasonBuckets.get(sNum);
      const sLabel = seasonLabel(sNum);
      title = seriesName ? seriesName + ' - ' + sLabel : sLabel;
      urlId = bucket?.seasonId || seriesId || firstItemId;

      const ranges = collapseRanges(bucket ? bucket.epNums : []);
      if (ranges.length === 0) {
        episodesFieldValue = sLabel + ': ' + count + ' episodes';
      } else if (sNum > 0 && ranges.length === 1) {
        const r = ranges[0];
        const sPad = padEp(sNum);
        const span =
          r.start === r.end
            ? 'S' + sPad + 'E' + padEp(r.start)
            : 'S' + sPad + 'E' + padEp(r.start) + ' - S' + sPad + 'E' + padEp(r.end);
        episodesFieldValue = span + ' (' + count + ' episodes)';
      } else if (sNum > 0) {
        episodesFieldValue = 'S' + padEp(sNum) + ': ' + formatRangeText(ranges) + ' (' + count + ' episodes)';
      } else {
        episodesFieldValue = 'Specials: ' + formatRangeText(ranges) + ' (' + count + ' episodes)';
      }
    } else if (distinctSeasons.length > 0) {
      if (distinctSeasons.length > 1) {
        content =
          '<@&' +
          roleId +
          '> **' +
          count +
          ' new ' +
          pluralNoun +
          '** across **' +
          distinctSeasons.length +
          ' seasons** added to **' +
          serverName +
          '**!';
      }

      /** @type {string[]} */
      const lines = [];
      const maxLines = 10;
      const shownSeasons = distinctSeasons.slice(0, maxLines);
      for (const sNum of shownSeasons) {
        const bucket = seasonBuckets.get(sNum);
        if (!bucket) continue;
        const ranges = collapseRanges(bucket.epNums);
        const rangeText = ranges.length > 0 ? formatRangeText(ranges) : bucket.rowCount + ' ep';
        lines.push(seasonLabel(sNum) + ': ' + rangeText + ' (' + bucket.rowCount + ')');
      }

      if (distinctSeasons.length > maxLines) {
        const remainingSeasons = distinctSeasons.slice(maxLines);
        let remainingEps = 0;
        for (const sNum of remainingSeasons) {
          remainingEps += seasonBuckets.get(sNum)?.rowCount || 0;
        }
        lines.push(
          '... and ' +
            remainingSeasons.length +
            ' more season' +
            (remainingSeasons.length === 1 ? '' : 's') +
            ' (' +
            remainingEps +
            ' episodes)'
        );
      }

      if (unnumberedRows.length > 0) {
        lines.push(
          'Other: ' +
            unnumberedRows.length +
            ' episode' +
            (unnumberedRows.length === 1 ? '' : 's')
        );
      }

      episodesFieldValue = truncate(lines.join('\n'), 1020);
      // Preserve newlines instead of collapsing whitespace with truncate()
      const joined = lines.join('\n');
      episodesFieldValue = joined.length > 1020 ? joined.slice(0, 1017).trimEnd() + '...' : joined;
    } else {
      const maxTitles = 5;
      const bullets = rows
        .slice(0, maxTitles)
        .map((r) => '- ' + truncate(r.item_name || 'Untitled', 140));
      if (rows.length > maxTitles) {
        bullets.push('... and ' + (rows.length - maxTitles) + ' more');
      }
      const joined = bullets.join('\n');
      episodesFieldValue = joined.length > 1020 ? joined.slice(0, 1017).trimEnd() + '...' : joined;
    }

    /** @type {Set<string>} */
    const qualitySet = new Set();
    for (const m of metas) {
      const q = String(m?.quality || '').trim();
      if (q) qualitySet.add(q);
    }
    const commonQuality = qualitySet.size === 1 ? Array.from(qualitySet)[0] : '';

    /** @type {string[]} */
    let genreList = [];
    if (Array.isArray(seriesItem?.Genres) && seriesItem.Genres.length > 0) {
      genreList = seriesItem.Genres.map((/** @type {any} */ g) => String(g || '').trim()).filter(Boolean);
    } else if (Array.isArray(firstMeta.genres) && firstMeta.genres.length > 0) {
      genreList = firstMeta.genres.map((/** @type {any} */ g) => String(g || '').trim()).filter(Boolean);
    }
    const genresText = genreList.slice(0, 4).join(', ');

    /** @type {Array<{ name: string, value: string, inline: boolean }>} */
    const fields = [{ name: 'Episodes', value: episodesFieldValue, inline: false }];
    if (commonQuality) fields.push({ name: 'Quality', value: truncate(commonQuality, 120), inline: true });
    if (genresText) fields.push({ name: 'Genres', value: genresText, inline: true });
    if (libraryName) fields.push({ name: 'Library', value: libraryName, inline: true });

    let latestTsMs = 0;
    for (const m of metas) {
      if (!m?.timestamp) continue;
      const d = new Date(String(m.timestamp));
      if (!isNaN(d.getTime()) && d.getTime() > latestTsMs) {
        latestTsMs = d.getTime();
      }
    }
    const timestamp = latestTsMs > 0 ? new Date(latestTsMs).toISOString() : new Date().toISOString();

    const overview = truncate(seriesItem?.Overview || '', 350);

    /** @type {Record<string, any>} */
    const embed = {
      title: truncate(title, 250),
      color,
      fields,
      footer: {
        text: serverName + (libraryName ? ' | ' + libraryName : ''),
      },
      timestamp,
    };
    if (jellyfinUrl && urlId) {
      embed.url = jellyfinUrl + '/web/#/details?id=' + encodeURIComponent(urlId);
    }
    if (overview) {
      embed.description = overview;
    }

    const thumbId = seriesId || String(firstMeta.seriesThumbId || '').trim();
    const hasSeriesPrimary = Boolean(
      seriesItem?.ImageTags?.Primary || firstMeta.hasSeriesPrimary
    );
    const hasSeriesBackdrop =
      Array.isArray(seriesItem?.BackdropImageTags) &&
      seriesItem.BackdropImageTags.length > 0;

    if (jellyfinUrl && thumbId && hasSeriesPrimary) {
      embed.thumbnail = {
        url: jellyfinUrl + '/Items/' + encodeURIComponent(thumbId) + '/Images/Primary?maxWidth=300',
      };
    }
    if (jellyfinUrl && seriesId && hasSeriesBackdrop) {
      embed.image = {
        url: jellyfinUrl + '/Items/' + encodeURIComponent(seriesId) + '/Images/Backdrop/0?maxWidth=800',
      };
    }

    const discordPayload = {
      content,
      embeds: [embed],
      allowed_mentions: {
        roles: [roleId],
      },
    };

    out.push({
      json: {
        batchId,
        channelId,
        category,
        episodeCount: count,
        discordPayload,
      },
    });
  }

  return out;
}

// @ts-ignore Top-level return in n8n execution scope
return main();