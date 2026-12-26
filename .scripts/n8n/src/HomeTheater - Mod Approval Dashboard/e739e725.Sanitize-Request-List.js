// @id: e739e725-5abb-4106-b680-0ccf56869839

function main() {
  const items = $input.all();
  /** @type {Array<Record<string, any>>} */
  const requests = [];
  for (const item of items) {
    const r = item?.json;
    if (!r || !r.request_uid) continue;
    requests.push({
      id: r.id,
      request_uid: String(r.request_uid),
      discord_username: String(r.discord_username || ''),
      discord_user_id: String(r.discord_user_id || ''),
      discord_display_name: String(r.discord_display_name || ''),
      discord_avatar_url: String(r.discord_avatar_url || ''),
      note: String(r.note || ''),
      status: String(r.status || 'pending'),
      jellyfin_user_id: String(r.jellyfin_user_id || ''),
      reviewed_by: String(r.reviewed_by || ''),
      review_reason: String(r.review_reason || ''),
      reviewed_at: String(r.reviewed_at || ''),
      createdAt: String(r.createdAt || ''),
      updatedAt: String(r.updatedAt || ''),
    });
  }
  return [{ json: { ok: true, requests } }];
}

// @ts-ignore Top-level return in n8n execution scope
return main();
