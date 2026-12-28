// @id: 89afb613-278e-4510-8b4f-a2e2695b7b03

function main() {
  const errData = $('On Workflow Error').first()?.json ?? {};
  const cfg = $('Configuration').first()?.json ?? {};
  const secretsRaw = $('Secrets (Global Constants)').first()?.json ?? {};
  const secrets =
    secretsRaw.constants && typeof secretsRaw.constants === 'object'
      ? secretsRaw.constants
      : secretsRaw;

  const webhookUrl = String(secrets.discord_error_webhook_url || '').trim();
  const username =
    String(cfg.botUsername || 'HomeTheater Error Notifier').trim() ||
    'HomeTheater Error Notifier';
  const baseUrl = String(secrets.n8n_base_url || cfg.n8nBaseUrl || '')
    .trim()
    .replace(/\/+$/, '');
  const channelLabel =
    String(cfg.channelLabel || '#server-updates').trim() || '#server-updates';

  const workflowName = String(errData.workflow?.name || 'Unknown Workflow');
  const workflowId = String(errData.workflow?.id || '');
  const executionId =
    errData.execution?.id !== undefined && errData.execution?.id !== null
      ? String(errData.execution.id)
      : 'N/A';
  const executionMode = String(errData.execution?.mode || 'production');
  const failedNode = String(
    errData.execution?.lastNodeExecuted ||
      errData.execution?.error?.node?.name ||
      'Unknown Node'
  );

  const rawMessage = String(
    errData.execution?.error?.message ||
      errData.execution?.error?.description ||
      'Unknown error occurred'
  );
  const errorMessage =
    rawMessage.length > 950 ? rawMessage.slice(0, 947) + '...' : rawMessage;

  const rawStack = String(errData.execution?.error?.stack || '').trim();
  const stackPreview = rawStack
    ? rawStack.length > 500
      ? rawStack.slice(0, 497) + '...'
      : rawStack
    : '';

  const workflowUrl = baseUrl && workflowId ? baseUrl + '/workflow/' + workflowId : '';
  const executionUrl = errData.execution?.url
    ? String(errData.execution.url)
    : baseUrl && workflowId && executionId !== 'N/A'
      ? baseUrl + '/workflow/' + workflowId + '/executions/' + executionId
      : workflowUrl;

  /** @param {any} text */
  const sanitizeCodeBlock = (text) => String(text).replace(/```/g, "'''");

  /** @type {Array<{ name: string, value: string, inline: boolean }>} */
  const fields = [
    {
      name: 'Workflow',
      value: workflowUrl ? '[' + workflowName + '](' + workflowUrl + ')' : workflowName,
      inline: true,
    },
    {
      name: 'Failed Node',
      value: '`' + failedNode + '`',
      inline: true,
    },
    {
      name: 'Mode',
      value: executionMode,
      inline: true,
    },
    {
      name: 'Execution ID',
      value:
        executionId !== 'N/A'
          ? executionUrl
            ? '[#' + executionId + '](' + executionUrl + ')'
            : '#' + executionId
          : 'N/A',
      inline: true,
    },
    {
      name: 'Error Message',
      value: '```\n' + sanitizeCodeBlock(errorMessage) + '\n```',
      inline: false,
    },
  ];

  if (stackPreview) {
    fields.push({
      name: 'Stack Trace',
      value: '```\n' + sanitizeCodeBlock(stackPreview) + '\n```',
      inline: false,
    });
  }

  /** @type {Record<string, any>} */
  const embed = {
    title: 'Workflow Error: ' + workflowName,
    color: 15158332,
    fields,
    footer: {
      text: 'HomeTheater Error Handler | ' + channelLabel,
    },
    timestamp: new Date().toISOString(),
  };
  if (executionUrl) {
    embed.url = executionUrl;
  }

  const discordPayload = {
    username,
    embeds: [embed],
  };

  return [
    {
      json: {
        webhookUrl,
        hasWebhookUrl: /^https?:\/\/.+/.test(webhookUrl),
        discordPayload,
      },
    },
  ];
}

// @ts-ignore Top-level return in n8n execution scope
return main();