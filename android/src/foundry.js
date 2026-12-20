// Live queries against a GrowGuide Foundry server.
//
// This is the free path. The rest of the app answers questions through a model
// provider using the grower's own API key, which not everyone can get hold of
// or afford. These endpoints need no key at all: the server answers from
// material it has actually collected and cleared, and cites it.
//
// What that buys, and what it costs:
//
//   * Every answer carries its sources. A grower can see which department
//     published the figure they are about to act on.
//   * Nothing is invented. If the server has collected nothing relevant it
//     says so. That is a worse experience than a confident paragraph and a
//     far better outcome than a fabricated spray rate.
//   * Coverage is only as wide as what has been collected AND cleared for
//     redistribution, which at first is narrow. The model-provider path stays
//     available for everything else.
//
// No credential is involved anywhere in this file. The endpoints it calls are
// deliberately unauthenticated and serve only redistributable, human-verified
// material, so there is nothing here an APK could leak.

import { getServerUrl } from './knowledge';

const TIMEOUT_MS = 20000;

async function call(path, { method = 'GET', body, timeoutMs = TIMEOUT_MS } = {}) {
  const base = await getServerUrl();
  if (!base) {
    throw new Error('Set the knowledge server address in Settings first.');
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res;
  try {
    res = await fetch(`${base}/api/v1${path}`, {
      method,
      signal: controller.signal,
      headers: {
        accept: 'application/json',
        ...(body ? { 'content-type': 'application/json' } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  } catch (e) {
    if (e?.name === 'AbortError') throw new Error('The server took too long to answer.');
    throw new Error('Cannot reach the knowledge server. Check your connection.');
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 422) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || 'The server rejected that request.');
  }
  if (!res.ok) throw new Error(`The server returned an error (${res.status}).`);
  return res.json();
}

/** Whether a Foundry server is configured at all. */
export async function isConfigured() {
  return Boolean(await getServerUrl());
}

/**
 * Ask the server a question. Returns an answer with its citations, or an
 * explicit "nothing collected covers this".
 *
 * `mode` tells the caller what it is actually looking at, and the UI must not
 * flatten the distinction:
 *   'grounded'   — a model rephrased the cited passages
 *   'extractive' — the passages are quoted verbatim, no model was involved
 *   'no_answer'  — nothing relevant was found; nothing was invented
 */
export async function ask(question, { allowGeneration = true } = {}) {
  const trimmed = String(question || '').trim();
  if (trimmed.length < 3) throw new Error('Type a question first.');

  const body = await call('/mobile/ask', {
    method: 'POST',
    body: { question: trimmed, allow_generation: allowGeneration },
    // A local model on the server can take twenty seconds or more, and the
    // alternative to waiting is no answer at all.
    timeoutMs: 60000,
  });

  return {
    question: body.question,
    mode: body.mode,
    answer: body.answer,
    generated: Boolean(body.generated),
    answered: body.mode !== 'no_answer',
    citations: Array.isArray(body.citations) ? body.citations : [],
    claims: Array.isArray(body.claims) ? body.claims : [],
    // Both notices are shown, not summarised: one says the answer is
    // unreviewed, the other says the attribution has to be kept.
    verificationNotice: body.verification_notice,
    redistributionNotice: body.redistribution_notice,
  };
}

/** Search verified entities. Candidates awaiting review are never returned. */
export async function searchEntities(query, { entityType = null, limit = 40 } = {}) {
  const params = new URLSearchParams();
  if (query && query.trim()) params.set('q', query.trim());
  if (entityType) params.set('entity_type', entityType);
  params.set('limit', String(limit));

  const body = await call(`/mobile/graph/entities?${params}`);
  return Array.isArray(body.entities) ? body.entities : [];
}

/**
 * What is verifiably known to relate to an entity: its pests, soils,
 * nutrients, treatments.
 *
 * `conditions` on a relationship is the field that matters most. A nitrogen
 * rate recorded for one region and season must not be presented as applying
 * everywhere, so the UI shows the conditions alongside the fact rather than
 * dropping them for brevity.
 */
export async function relatedTo(entityId) {
  const body = await call(`/mobile/graph/entities/${entityId}/related`);
  return {
    entity: body.entity,
    related: Array.isArray(body.related) ? body.related : [],
    note: body.note,
  };
}

/** Server contract and package schema versions, checked before installing. */
export async function serverVersion() {
  return call('/mobile/version');
}

/** Sources contributing approved content, with the attribution to reproduce. */
export async function attributions() {
  const body = await call('/mobile/sources');
  return Array.isArray(body.sources) ? body.sources : [];
}

/**
 * Whether the server can answer anything at all right now.
 *
 * Used to decide whether to offer the free path in the UI. It reports the
 * truth rather than assuming: a freshly deployed server with nothing cleared
 * for redistribution cannot answer, and offering a button that always replies
 * "nothing found" would be worse than not offering it.
 */
export async function capability() {
  try {
    const [version, sources] = await Promise.all([serverVersion(), attributions()]);
    return {
      reachable: true,
      contractVersion: version?.mobile_api_version ?? null,
      packageSchemaVersion: version?.package_schema_version ?? null,
      contributingSources: sources.length,
      canAnswer: sources.length > 0,
      detail:
        sources.length > 0
          ? `${sources.length} source(s) have cleared content for use.`
          : 'The server is reachable but nothing has been cleared for redistribution yet, so it cannot answer questions. Use your own API key for now.',
    };
  } catch (e) {
    return {
      reachable: false,
      canAnswer: false,
      detail: e?.message || 'The knowledge server could not be reached.',
    };
  }
}
