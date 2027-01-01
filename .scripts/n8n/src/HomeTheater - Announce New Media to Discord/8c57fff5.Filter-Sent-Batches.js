// @id: 8c57fff5-c7f7-4413-860b-a5a57c0f6040

function main() {
  const batches = $('Build Batch Announcements').all();
  const dcResps = $input.all();
  /** @type {Array<{ json: { batchId: string, statusCode: number } }>} */
  const sent = [];

  for (let i = 0; i < batches.length; i++) {
    const batchId = String(batches[i]?.json?.batchId || '').trim();
    const statusCode = Number(dcResps[i]?.json?.statusCode || 0);
    if (batchId && statusCode >= 200 && statusCode < 300) {
      sent.push({
        json: {
          batchId,
          statusCode,
        },
      });
    }
  }

  return sent;
}

// @ts-ignore Top-level return in n8n execution scope
return main();