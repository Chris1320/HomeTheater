// @id: c3a61365-ef48-4c9e-b81b-6b14fd28bd36

/**
 * @param {string} skipReason
 * @param {number} [pollAttempts]
 * @param {string} [metadataStatus]
 */
function skipAnnounce(skipReason, pollAttempts = 0, metadataStatus = '') {
  return [
    {
      json: {
        shouldAnnounce: false,
        shouldQueue: false,
        queueRow: null,
        skipReason,
        category: '',
        channelId: '',
        roleId: '',
        content: '',
        embed: null,
        discordPayload: null,
        pollAttempts,
        metadataStatus,
      },
    },
  ];
}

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
 * @param {Record<string, any>} payload
 * @param {Record<string, any> | null} detailItem
 * @returns {string}
 */
function formatRuntime(payload, detailItem) {
  const detailTicks = Number(detailItem?.RunTimeTicks || 0);
  if (Number.isFinite(detailTicks) && detailTicks > 0) {
    const totalMins = Math.round(detailTicks / 600000000);
    const hours = Math.floor(totalMins / 60);
    const mins = totalMins % 60;
    if (hours > 0 && mins > 0) return hours + 'h ' + mins + 'm';
    if (hours > 0) return hours + 'h';
    if (mins > 0) return mins + 'm';
  }
  const raw = String(payload.RunTime || '').trim();
  const match = raw.match(/^(\d+):(\d+)(?::(\d+))?$/);
  if (match) {
    const hours = Number(match[1]);
    const mins = Number(match[2]);
    if (hours > 0 && mins > 0) return hours + 'h ' + mins + 'm';
    if (hours > 0) return hours + 'h';
    if (mins > 0) return mins + 'm';
  }
  const payloadTicks = Number(payload.RunTimeTicks || 0);
  if (Number.isFinite(payloadTicks) && payloadTicks > 0) {
    const totalMins = Math.round(payloadTicks / 600000000);
    const hours = Math.floor(totalMins / 60);
    const mins = totalMins % 60;
    if (hours > 0 && mins > 0) return hours + 'h ' + mins + 'm';
    if (hours > 0) return hours + 'h';
    if (mins > 0) return mins + 'm';
  }
  return '';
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
 * @param {any} n
 * @returns {string}
 */
function pad2(n) {
  const num = toIndexNum(n);
  if (num < 0) return '';
  return String(num).padStart(2, '0');
}

function main() {
  const cfg = $('Configuration').first()?.json ?? {};
  const parsed = $('Convert to JSON').first()?.json ?? {};
  const ancResp = $input.first()?.json ?? {};
  const finalDetails = $('Lock Final Details').first()?.json ?? {};

  const pollAttempts = Number(finalDetails.attempt || 1);
  const metadataStatus = String(finalDetails.waitReason || '');

  const jellyfinUrl = String(cfg.jellyfinUrl || '').trim().replace(/\/+$/, '');
  const itemId = String(parsed.itemId || '').trim();
  const itemType = String(parsed.itemType || '').trim();
  /** @type {Record<string, any>} */
  const payload = parsed.payload && typeof parsed.payload === 'object' ? parsed.payload : {};

  const ancStatus = Number(ancResp.statusCode || 0);
  const ancBody = ancResp.body !== undefined ? ancResp.body : ancResp;
  /** @type {Array<Record<string, any>>} */
  const ancestors =
    ancStatus === 200 && Array.isArray(ancBody) ? ancBody : [];

  /** @type {Record<string, any> | null} */
  const detailItem =
    finalDetails.detailItem && typeof finalDetails.detailItem === 'object'
      ? finalDetails.detailItem
      : null;

  if (finalDetails.itemMissing || (ancestors.length === 0 && !detailItem)) {
    return skipAnnounce('Item not verified on Jellyfin.', pollAttempts, metadataStatus);
  }

  const collectionFolder =
    ancestors.find((a) => a && a.Type === 'CollectionFolder') ||
    ancestors.find((a) => a && a.Type === 'Folder' && a.Name && a.Name !== 'Media Folders') ||
    null;
  const seriesAncestor = ancestors.find((a) => a && a.Type === 'Series') || null;
  const seasonAncestor = ancestors.find((a) => a && a.Type === 'Season') || null;
  const albumAncestor = ancestors.find((a) => a && a.Type === 'MusicAlbum') || null;

  const libraryName = String(collectionFolder?.Name || '').trim();
  const collectionType = String(collectionFolder?.CollectionType || '').trim().toLowerCase();
  const itemPath = String(detailItem?.Path || '').trim();
  const matchTarget = (libraryName + ' ' + itemPath).toLowerCase();

  let category = '';
  let noun = '';
  let channelId = '';
  let roleId = '';
  let color = 6514417;

  if (/\banime\b/i.test(matchTarget)) {
    if (itemType !== 'Movie' && itemType !== 'Episode') {
      return skipAnnounce('Skipped non-video Anime itemType: ' + itemType, pollAttempts, metadataStatus);
    }
    category = 'anime';
    noun = itemType === 'Movie' ? 'anime movie' : 'anime episode';
    channelId = String(cfg.animeChannelId || '');
    roleId = String(cfg.animeRoleId || '');
    color = 15485081;
  } else if (/\bpodcasts?\b/i.test(matchTarget)) {
    if (itemType !== 'Episode' && itemType !== 'Audio' && itemType !== 'AudioBook') {
      return skipAnnounce('Skipped Podcast itemType: ' + itemType, pollAttempts, metadataStatus);
    }
    category = 'podcasts';
    noun = 'podcast episode';
    channelId = String(cfg.podcastsChannelId || '');
    roleId = String(cfg.podcastsRoleId || '');
    color = 9133302;
  } else if (
    /\b(books?|audiobooks?|comics?|manga)\b/i.test(matchTarget) ||
    collectionType === 'books' ||
    itemType === 'Book' ||
    itemType === 'AudioBook'
  ) {
    if (itemType !== 'Book' && itemType !== 'AudioBook') {
      return skipAnnounce('Skipped Books itemType: ' + itemType, pollAttempts, metadataStatus);
    }
    category = 'books';
    noun = itemType === 'AudioBook' ? 'audiobook' : 'book';
    channelId = String(cfg.booksChannelId || '');
    roleId = String(cfg.booksRoleId || '');
    color = 16096779;
  } else if (
    /\bmusic\b/i.test(matchTarget) ||
    collectionType === 'music' ||
    itemType === 'MusicAlbum'
  ) {
    if (itemType !== 'MusicAlbum') {
      return skipAnnounce('Skipped individual Music itemType: ' + itemType, pollAttempts, metadataStatus);
    }
    category = 'music';
    noun = 'album';
    channelId = String(cfg.musicChannelId || '');
    roleId = String(cfg.musicRoleId || '');
    color = 1096065;
  } else if (itemType === 'Movie') {
    category = 'movies';
    noun = 'movie';
    channelId = String(cfg.moviesChannelId || '');
    roleId = String(cfg.moviesRoleId || '');
    color = 6514417;
  } else if (itemType === 'Episode') {
    category = 'tv_shows';
    noun = 'episode';
    channelId = String(cfg.tvShowsChannelId || '');
    roleId = String(cfg.tvShowsRoleId || '');
    color = 3900150;
  } else {
    return skipAnnounce('Unmatched category for itemType: ' + itemType, pollAttempts, metadataStatus);
  }

  if (!channelId || !roleId) {
    return skipAnnounce('Missing channelId or roleId for category: ' + category, pollAttempts, metadataStatus);
  }

  const serverName = String(payload.ServerName || 'Thirio').trim() || 'Thirio';
  const itemName = String(detailItem?.Name || payload.Name || 'Untitled').trim();
  const year = detailItem?.ProductionYear || payload.Year || '';
  const yearSuffix = year ? ' (' + String(year) + ')' : '';
  const seriesName = String(
    detailItem?.SeriesName || seriesAncestor?.Name || payload.SeriesName || ''
  ).trim();
  const artist = String(
    detailItem?.AlbumArtist ||
      (Array.isArray(detailItem?.Artists) ? detailItem.Artists[0] : '') ||
      payload.AlbumArtist ||
      ''
  ).trim();
  const albumName = String(
    detailItem?.Album || albumAncestor?.Name || payload.Album || ''
  ).trim();

  const seasonNum = toIndexNum(detailItem?.ParentIndexNumber ?? payload.SeasonNumber);
  const episodeNum = toIndexNum(detailItem?.IndexNumber ?? payload.EpisodeNumber);

  let title = itemName + yearSuffix;
  if (category === 'podcasts') {
    const showName = seriesName || albumName || artist;
    title = showName ? showName + ' - ' + itemName : itemName;
  } else if (itemType === 'Episode') {
    const seasonPad = pad2(seasonNum);
    const epPad = pad2(episodeNum);
    const code = seasonPad && epPad ? 'S' + seasonPad + 'E' + epPad : '';
    const parts = [seriesName, code, itemName].filter(Boolean);
    title = parts.join(' - ') || itemName;
  } else if (itemType === 'MusicAlbum' || itemType === 'Book' || itemType === 'AudioBook') {
    title = (artist ? artist + ' - ' : '') + itemName + yearSuffix;
  }

  const content = '<@&' + roleId + '> New ' + noun + ' added to **' + serverName + '**!';
  const overview = truncate(detailItem?.Overview || payload.Overview || '', 350);
  const runtime = formatRuntime(payload, detailItem);
  const videoTitle = String(payload.Video_0_Title || '').trim();
  const audioTitle = String(payload.Audio_0_Title || '').trim();
  const quality = [videoTitle, audioTitle].filter(Boolean).join(' | ');

  /** @type {string[]} */
  let genreList = [];
  if (Array.isArray(detailItem?.Genres) && detailItem.Genres.length > 0) {
    genreList = detailItem.Genres.map((/** @type {any} */ g) => String(g || '').trim()).filter(Boolean);
  } else if (typeof payload.Genres === 'string' && payload.Genres.trim()) {
    genreList = payload.Genres.split(',').map((g) => g.trim()).filter(Boolean);
  }
  const genresText = genreList.slice(0, 4).join(', ');

  /** @type {Array<{ name: string, value: string, inline: boolean }>} */
  const fields = [];
  if (runtime) fields.push({ name: 'Runtime', value: runtime, inline: true });
  if (quality) fields.push({ name: 'Quality', value: truncate(quality, 120), inline: true });
  if (genresText) fields.push({ name: 'Genres', value: genresText, inline: true });
  if (libraryName) fields.push({ name: 'Library', value: libraryName, inline: true });

  const rawTs = payload.UtcTimestamp ? new Date(String(payload.UtcTimestamp)) : new Date();
  const timestamp = isNaN(rawTs.getTime()) ? new Date().toISOString() : rawTs.toISOString();

  /** @type {Record<string, any>} */
  const embed = {
    title: truncate(title, 250),
    color,
    footer: {
      text: serverName + (libraryName ? ' | ' + libraryName : ''),
    },
    timestamp,
  };
  if (jellyfinUrl) {
    embed.url = jellyfinUrl + '/web/#/details?id=' + encodeURIComponent(itemId);
  }
  if (overview) {
    embed.description = overview;
  }
  if (fields.length > 0) {
    embed.fields = fields;
  }

  const hasItemPrimary = Boolean(detailItem?.ImageTags?.Primary);
  const seriesThumbId = String(
    detailItem?.SeriesId || seriesAncestor?.Id || ''
  ).trim();
  const hasSeriesPrimary = Boolean(
    detailItem?.SeriesPrimaryImageTag || seriesAncestor?.ImageTags?.Primary
  );
  const albumThumbId = String(
    detailItem?.AlbumId || albumAncestor?.Id || ''
  ).trim();
  const hasAlbumPrimary = Boolean(detailItem?.AlbumPrimaryImageTag);

  if (jellyfinUrl) {
    if (itemType === 'Episode' && category !== 'podcasts') {
      if (hasItemPrimary) {
        embed.image = {
          url: jellyfinUrl + '/Items/' + encodeURIComponent(itemId) + '/Images/Primary?maxWidth=800',
        };
      }
      if (seriesThumbId && hasSeriesPrimary) {
        embed.thumbnail = {
          url: jellyfinUrl + '/Items/' + encodeURIComponent(seriesThumbId) + '/Images/Primary?maxWidth=300',
        };
      }
    } else if (hasItemPrimary) {
      embed.thumbnail = {
        url: jellyfinUrl + '/Items/' + encodeURIComponent(itemId) + '/Images/Primary?maxWidth=300',
      };
    } else if (seriesThumbId && hasSeriesPrimary) {
      embed.thumbnail = {
        url: jellyfinUrl + '/Items/' + encodeURIComponent(seriesThumbId) + '/Images/Primary?maxWidth=300',
      };
    } else if (albumThumbId && hasAlbumPrimary) {
      embed.thumbnail = {
        url: jellyfinUrl + '/Items/' + encodeURIComponent(albumThumbId) + '/Images/Primary?maxWidth=300',
      };
    }
  }

  const discordPayload = {
    content,
    embeds: [embed],
    allowed_mentions: {
      roles: [roleId],
    },
  };

  const seasonId = String(detailItem?.SeasonId || seasonAncestor?.Id || '').trim();
  const groupSeriesId =
    category === 'podcasts'
      ? String(
          detailItem?.SeriesId ||
            seriesAncestor?.Id ||
            detailItem?.AlbumId ||
            albumAncestor?.Id ||
            ''
        ).trim()
      : String(detailItem?.SeriesId || seriesAncestor?.Id || '').trim();
  const groupSeriesName =
    seriesName || (category === 'podcasts' ? albumName || artist : '');
  const shouldQueue = itemType === 'Episode' || category === 'podcasts';

  let groupKey = category + ':item:' + itemId.toLowerCase();
  if (groupSeriesId) {
    groupKey = category + ':' + groupSeriesId.toLowerCase();
  } else if (groupSeriesName) {
    groupKey = category + ':name:' + groupSeriesName.toLowerCase();
  }

  const queueRow = shouldQueue
    ? {
        item_id: itemId,
        group_key: groupKey,
        category,
        item_type: itemType,
        channel_id: channelId,
        role_id: roleId,
        server_name: serverName,
        library_name: libraryName,
        series_id: groupSeriesId,
        series_name: groupSeriesName,
        season_id: seasonId,
        season_number: seasonNum,
        episode_number: episodeNum,
        item_name: itemName,
        queued_at_ms: Date.now(),
        status: 'pending',
        batch_id: '',
        flushed_at_ms: 0,
        item_json: JSON.stringify({
          discordPayload,
          quality,
          genres: genreList,
          year: year ? String(year) : '',
          timestamp,
          seriesThumbId,
          hasSeriesPrimary,
        }),
      }
    : null;

  return [
    {
      json: {
        shouldAnnounce: true,
        shouldQueue,
        queueRow,
        skipReason: '',
        category,
        channelId,
        roleId,
        content,
        embed,
        discordPayload,
        pollAttempts,
        metadataStatus,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();