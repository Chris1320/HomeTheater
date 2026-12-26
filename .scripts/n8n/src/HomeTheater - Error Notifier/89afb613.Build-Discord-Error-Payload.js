// @id: 89afb613-278e-4510-8b4f-a2e2695b7b03

const errData = $('On Workflow Error').first()?.json ?? {};
const cfg = $('Configuration').first()?.json ?? {};

const webhookUrl = String(cfg.discordWebhookUrl || '').trim();
const username = String(cfg.botUsername || 'HomeTheater Error Notifier').trim() || 'HomeTheater Error Notifier';
const baseUrl = String(cfg.n8nBaseUrl || 'https://automation.chrisfromnowhere.me').replace(/\/+$/, '');
const channelLabel = String(cfg.channelLabel || '#server-updates').trim() || '#server-updates';

const workflowName = String(errData.workflow?.name || 'Unknown Workflow');
const workflowId = String(errData.workflow?.id || '');
const executionId = errData.execution?.id !== undefined && errData.execution?.id !== null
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
const errorMessage = rawMessage.length > 950
  ? rawMessage.slice(0, 947) + '...'
  : rawMessage;

const rawStack = String(errData.execution?.error?.stack || '').trim();
const stackPreview = rawStack
  ? (rawStack.length > 500 ? rawStack.slice(0, 497) + '...' : rawStack)
  : '';

const workflowUrl = workflowId ? baseUrl + '/workflow/' + workflowId : baseUrl;
const executionUrl = errData.execution?.url
  ? String(errData.execution.url)
  : (workflowId && executionId !== 'N/A'
      ? baseUrl + '/workflow/' + workflowId + '/executions/' + executionId
      : workflowUrl);

const sanitizeCodeBlock = (text) => String(text).replace(/```/g, "'''");

const fields = [
  {
    name: 'Workflow',
    value: workflowId ? '[' + workflowName + '](' + workflowUrl + ')' : workflowName,
    inline: true
  },
  {
    name: 'Failed Node',
    value: '`' + failedNode + '`',
    inline: true
  },
  {
    name: 'Mode',
    value: executionMode,
    inline: true
  },
  {
    name: 'Execution ID',
    value: executionId !== 'N/A' ? '[#' + executionId + '](' + executionUrl + ')' : 'N/A',
    inline: true
  },
  {
    name: 'Error Message',
    value: '```\n' + sanitizeCodeBlock(errorMessage) + '\n```',
    inline: false
  }
];

if (stackPreview) {
  fields.push({
    name: 'Stack Trace',
    value: '```\n' + sanitizeCodeBlock(stackPreview) + '\n```',
    inline: false
  });
}

const discordPayload = {
  username,
  embeds: [
    {
      title: 'Workflow Error: ' + workflowName,
      url: executionUrl,
      color: 15158332,
      fields,
      footer: {
        text: 'HomeTheater Error Handler | ' + channelLabel
      },
      timestamp: new Date().toISOString()
    }
  ]
};

return [
  {
    json: {
      webhookUrl,
      hasWebhookUrl: /^https?:\/\/.+/.test(webhookUrl),
      discordPayload
    }
  }
];