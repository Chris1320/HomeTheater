// @id: f2e54080-92c1-4acf-bc0f-1559b60cdd76

function main() {
  const cfg = $('Configuration').first()?.json ?? {};
  const secretsRaw = $('Secrets (Global Constants)').first()?.json ?? {};
  const secrets =
    secretsRaw.constants && typeof secretsRaw.constants === 'object'
      ? secretsRaw.constants
      : secretsRaw;

  let route = '';
  /** @type {Record<string, any>} */
  let reqData = {};

  try {
    const items = $('GET OAuth Login').all();
    if (items.length > 0) {
      route = 'login';
      reqData = items[0]?.json ?? {};
    }
  } catch {}
  if (!route) {
    try {
      const items = $('GET OAuth Callback').all();
      if (items.length > 0) {
        route = 'callback';
        reqData = items[0]?.json ?? {};
      }
    } catch {}
  }
  if (!route) {
    try {
      const items = $('POST Submit Request').all();
      if (items.length > 0) {
        route = 'submit';
        reqData = items[0]?.json ?? {};
      }
    } catch {}
  }
  if (!route) {
    try {
      const items = $('POST Link Jellyfin Account').all();
      if (items.length > 0) {
        route = 'link';
        reqData = items[0]?.json ?? {};
      }
    } catch {}
  }

  const webhookUrl = String(reqData.webhookUrl || '');
  const inferredBaseUrl = webhookUrl
    .replace(/\/webhook(?:-test)?\/.*$/, '')
    .replace(/\/+$/, '');
  const publicBaseUrl =
    String(secrets.n8n_base_url || cfg.publicBaseUrl || '')
      .trim()
      .replace(/\/+$/, '') || inferredBaseUrl;
  const isTest = webhookUrl.includes('/webhook-test/');
  const portalBaseUrl = publicBaseUrl + (isTest ? '/webhook-test' : '/webhook');
  const redirectUri = portalBaseUrl + '/69454c0d-44af-4185-88b9-e9062f80d0bb';

  return [
    {
      json: {
        route,
        query: reqData.query || {},
        body: reqData.body || {},
        headers: reqData.headers || {},
        portalBaseUrl,
        redirectUri,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();