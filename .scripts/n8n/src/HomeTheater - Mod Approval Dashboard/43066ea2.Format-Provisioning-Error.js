// @id: 43066ea2-49f0-469a-b564-ce1c9392ad77

function main() {
  const err = $input.first()?.json ?? {};
  const msg = String(
    err.error?.message ||
      err.error?.description ||
      err.message ||
      err.description ||
      'Failed to create Jellyfin user.'
  );
  return [
    {
      json: {
        ok: false,
        error: 'Jellyfin provisioning failed (request remains pending): ' + msg,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();
