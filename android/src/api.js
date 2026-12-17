// Talks to a model provider with the user's own API key.
//
// Two providers are supported — Anthropic's Claude and Google's Gemini — because a
// grower should be able to use whichever key they can actually get hold of. Keys are
// stored on the phone only (expo-secure-store) and sent only to that provider's host.
//
// Screens never build provider-specific payloads. They pass neutral messages:
//   [{ role: 'user' | 'assistant', text: '…', image?: <expo-image-picker asset> }]
// and each provider below serialises them into its own wire format.

export const PROVIDERS = ['claude', 'gemini'];

export const PROVIDER_INFO = {
  claude: {
    label: 'Claude',
    keyPlaceholder: 'sk-ant-…',
    keyUrl: 'https://console.anthropic.com/settings/keys',
    keyUrlLabel: 'Get a key at console.anthropic.com',
    host: 'api.anthropic.com',
  },
  gemini: {
    label: 'Gemini',
    keyPlaceholder: 'AQ.… or AIza…',
    keyUrl: 'https://aistudio.google.com/apikey',
    keyUrlLabel: 'Get a key at aistudio.google.com',
    host: 'generativelanguage.googleapis.com',
  },
};

export const DEFAULT_MODEL = {
  claude: 'claude-sonnet-5',
  gemini: 'gemini-3.5-flash-lite',
};

// Shown as quick-pick rows in Settings. The field stays editable for anything newer.
export const MODELS = {
  claude: [
    ['claude-sonnet-5', 'Sonnet 5 · balanced'],
    ['claude-opus-5', 'Opus 5 · most detailed'],
    ['claude-haiku-4-5', 'Haiku 4.5 · cheapest'],
  ],
  // Google closed the 2.5 line to new keys, so these are the current generation.
  // Flash-Lite is the default: it returned a complete guide in about 2,700 tokens,
  // where the larger thinking models can spend the whole budget before the JSON.
  gemini: [
    ['gemini-3.5-flash-lite', 'Gemini 3.5 Flash Lite · fast and cheap'],
    ['gemini-3.5-flash', 'Gemini 3.5 Flash · balanced'],
    ['gemini-pro-latest', 'Gemini Pro · most detailed'],
  ],
};

// Providers retire model names. A grower who saved one months ago would otherwise
// be stuck on an id that now 404s, with no clue which part of Settings is at fault,
// so stored names that are known to be gone fall back to the current default.
const RETIRED = {
  gemini: ['gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-2.0-flash', 'gemini-1.5-flash', 'gemini-1.5-pro'],
  claude: [],
};

export function currentModel(provider, saved) {
  if (!saved) return DEFAULT_MODEL[provider];
  return RETIRED[provider]?.includes(saved) ? DEFAULT_MODEL[provider] : saved;
}

const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp'];

const imageType = (image) =>
  IMAGE_TYPES.includes(image?.mimeType) ? image.mimeType : 'image/jpeg';

/* ─────────────────────────── shared entry point ─────────────────────────── */

// Pass a `controller` to be able to cancel from the UI; otherwise one is made here.
// Returns { text, truncated } — truncated means the reply hit the token cap.
export async function callModel({
  provider = 'claude', apiKey, model, system, messages,
  maxTokens = 4000, timeoutMs = 120000, controller,
}) {
  if (!apiKey) throw new Error('Add your API key in Settings first.');

  const api = provider === 'gemini' ? gemini : claude;
  const req = api.request({ apiKey, model: model || DEFAULT_MODEL[provider], system, messages, maxTokens });

  // Both providers return a 5xx now and then, and a mobile connection in a field
  // makes it likelier. Losing a 30-second wait to a blip that clears in a second is
  // the difference between the app feeling solid and feeling broken, so a server
  // error is retried once before the grower is told anything.
  let last = null;
  for (let attempt = 0; attempt < 2; attempt++) {
    if (attempt) await new Promise((r) => setTimeout(r, 1200));

    const ctrl = controller || new AbortController();
    if (ctrl.signal.aborted) throw new Error('Cancelled.');
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs);

    let res;
    try {
      res = await fetch(req.url, {
        method: 'POST',
        signal: ctrl.signal,
        headers: req.headers,
        body: JSON.stringify(req.body),
      });
    } catch (e) {
      if (timedOut) throw new Error('That took too long. Check your signal and try again.');
      if (e?.name === 'AbortError') throw new Error('Cancelled.');
      // A dropped connection is worth one more go before blaming the network.
      last = new Error('No internet connection. Connect and try again.');
      continue;
    } finally {
      clearTimeout(timer);
    }

    let data = null;
    try { data = await res.json(); } catch { /* not JSON */ }

    if (res.ok) return api.parse(data);

    const err = new Error(errorMessage(res.status, data, provider));
    // Only a server-side fault is worth repeating; a bad key or model never is.
    if (res.status < 500) throw err;
    last = err;
  }
  throw last;
}

// One set of plain-English messages for both providers. The status codes mean the
// same thing on each; only the "bad key" case needs splitting, since Google returns
// 400 for a malformed key where Anthropic returns 401.
function errorMessage(status, data, provider) {
  const raw = data?.error?.message || '';
  if (status === 401 || (status === 400 && /api[ _-]?key/i.test(raw))) {
    return `Your ${PROVIDER_INFO[provider].label} API key was rejected. Check it in Settings.`;
  }
  if (status === 403) return 'This key cannot use that model. Pick another one in Settings.';
  if (status === 404) return 'That model name is not valid. Pick one in Settings.';
  if (status === 429) return 'Too many requests right now. Wait a minute and try again.';
  if (status === 413) return 'That photo is too large. Try a smaller one.';
  if (status >= 500) return `${PROVIDER_INFO[provider].label} is busy right now. Try again in a minute.`;
  return raw || `Request failed (${status})`;
}

/* ─────────────────────────── Claude ─────────────────────────── */

const claude = {
  request({ apiKey, model, system, messages, maxTokens }) {
    return {
      url: 'https://api.anthropic.com/v1/messages',
      headers: {
        'content-type': 'application/json',
        'x-api-key': apiKey,
        'anthropic-version': '2023-06-01',
      },
      body: {
        model,
        max_tokens: maxTokens,
        system,
        messages: messages.map((m) => {
          if (!m.image?.base64) return { role: m.role, content: m.text };
          return {
            role: m.role,
            content: [
              { type: 'image', source: { type: 'base64', media_type: imageType(m.image), data: m.image.base64 } },
              { type: 'text', text: m.text },
            ],
          };
        }),
      },
    };
  },
  parse(data) {
    const text = (data?.content || []).filter((b) => b.type === 'text').map((b) => b.text).join('');
    return { text, truncated: data?.stop_reason === 'max_tokens' };
  },
};

/* ─────────────────────────── Gemini ─────────────────────────── */

const gemini = {
  request({ apiKey, model, system, messages, maxTokens }) {
    return {
      // generateContent is the non-streaming endpoint; the key goes in a header
      // rather than the query string so it stays out of logs and crash reports.
      url: `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`,
      headers: {
        'content-type': 'application/json',
        'x-goog-api-key': apiKey,
      },
      body: {
        systemInstruction: system ? { parts: [{ text: system }] } : undefined,
        contents: messages.map((m) => ({
          // Gemini calls the assistant "model".
          role: m.role === 'assistant' ? 'model' : 'user',
          parts: m.image?.base64
            ? [
                { inlineData: { mimeType: imageType(m.image), data: m.image.base64 } },
                { text: m.text },
              ]
            : [{ text: m.text }],
        })),
        generationConfig: { maxOutputTokens: maxTokens },
      },
    };
  },
  parse(data) {
    const cand = data?.candidates?.[0];
    const text = (cand?.content?.parts || []).map((p) => p.text).filter(Boolean).join('');

    // A safety block returns a candidate with no text at all, which would otherwise
    // surface as the generic "wrong shape" parse error further up.
    if (!text) {
      const reason = cand?.finishReason || data?.promptFeedback?.blockReason;
      if (reason && reason !== 'STOP' && reason !== 'MAX_TOKENS') {
        throw new Error('Gemini declined to answer that one. Try rewording it.');
      }
    }
    return { text, truncated: cand?.finishReason === 'MAX_TOKENS' };
  },
};

/* ─────────────────────────── shared helpers ─────────────────────────── */

// Pulls the first JSON object out of a reply, even if the model wrapped it in text
// or a code fence.
export function parseJson(text, truncated) {
  const start = text.indexOf('{');
  const end = text.lastIndexOf('}');
  if (start < 0 || end <= start) {
    throw new Error(truncated
      ? 'The guide was too long to finish. Try again, or use a shorter plant name.'
      : 'The answer came back in the wrong shape. Try again.');
  }
  try {
    return JSON.parse(text.slice(start, end + 1));
  } catch {
    throw new Error(truncated
      ? 'The guide was cut off before it finished. Try again.'
      : 'The answer came back in the wrong shape. Try again.');
  }
}
