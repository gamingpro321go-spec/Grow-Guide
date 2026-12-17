// Offline agricultural knowledge: install a package, then read it with no network.
//
// A knowledge package is a single SQLite file built by GrowGuide Foundry. Once
// installed it is read-only and entirely local, so a grower standing in a field
// with no signal can still search it. Nothing in here requires an API key, and
// no server credential ever reaches the phone — the only thing downloaded is a
// public, read-only package file.
//
// Lifecycle
//   catalogue()        ask the server which packages exist
//   installPackage()   download -> verify SHA-256 -> swap in -> verify schema
//   search()           offline full-text search across installed packages
//   uninstall()        remove a package, keeping any other installed one
//
// Integrity is checked before a download is allowed to replace a working
// package. A half-finished download on a dropped connection is the normal case
// on a mobile network, and installing one would leave the app with a corrupt
// database and no way back, so a package that fails verification is discarded
// and the previous one stays exactly where it is.

import { Directory, File, Paths } from 'expo-file-system';
import * as SQLite from 'expo-sqlite';

import { store } from './store';

// Packages live in their own directory so uninstalling one cannot disturb
// anything else the app has written.
const PACKAGE_DIRNAME = 'knowledge';
const INSTALLED_KEY = 'knowledge.installed';
const SERVER_KEY = 'knowledge.serverUrl';

// The package schema this build knows how to read. A package declaring a
// different MAJOR version is refused rather than half-read: its tables may not
// be the ones these queries name.
export const SUPPORTED_SCHEMA_MAJOR = 1;

// Verification states a package record can carry, surfaced to the grower so a
// reviewed extension recommendation is never shown the same way as an
// unreviewed one.
export const VERIFIED = 'approved';

function packageDirectory() {
  return new Directory(Paths.document, PACKAGE_DIRNAME);
}

function ensureDirectory() {
  const dir = packageDirectory();
  if (!dir.exists) dir.create({ intermediates: true });
  return dir;
}

/* ─────────────────────────── server address ─────────────────────────── */

// The Foundry server is configured by the grower (or by a build-time default),
// because there is no single hosted instance. It is stored in plain app
// storage, not SecureStore: a base URL is not a secret.
export async function getServerUrl() {
  return store.get(SERVER_KEY, null);
}

export async function setServerUrl(url) {
  const trimmed = (url || '').trim().replace(/\/+$/, '');
  await store.set(SERVER_KEY, trimmed || null);
  return trimmed || null;
}

/* ─────────────────────────── installed registry ─────────────────────────── */

// What is installed is recorded in app storage rather than inferred from the
// filesystem, so a file left behind by a failed install is never mistaken for
// a working package.
export async function installedPackages() {
  const list = await store.get(INSTALLED_KEY, []);
  return Array.isArray(list) ? list : [];
}

async function writeInstalled(list) {
  await store.set(INSTALLED_KEY, list);
}

export async function isInstalled(packageKey) {
  return (await installedPackages()).some((p) => p.key === packageKey);
}

/* ─────────────────────────── catalogue ─────────────────────────── */

// Asks the server what it has. This is the ONLY call that needs a connection;
// everything below works offline.
export async function catalogue({ timeoutMs = 20000 } = {}) {
  const base = await getServerUrl();
  if (!base) throw new Error('Set the knowledge server address in Settings first.');

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res;
  try {
    res = await fetch(`${base}/api/v1/packages`, {
      signal: controller.signal,
      headers: { accept: 'application/json' },
    });
  } catch (e) {
    if (e?.name === 'AbortError') throw new Error('The server took too long to answer.');
    throw new Error('Cannot reach the knowledge server. Check your connection.');
  } finally {
    clearTimeout(timer);
  }

  if (!res.ok) throw new Error(`The server returned an error (${res.status}).`);
  const body = await res.json();
  const packages = Array.isArray(body?.packages) ? body.packages : [];
  const installed = await installedPackages();

  return packages.map((pkg) => {
    const local = installed.find((p) => p.key === pkg.package_key);
    return {
      key: pkg.package_key,
      name: pkg.display_name || pkg.package_key,
      version: pkg.version,
      language: pkg.language,
      region: pkg.region,
      byteSize: pkg.byte_size ?? null,
      recordCount: pkg.record_count ?? null,
      checksum: pkg.checksum_sha256 ?? null,
      schemaVersion: pkg.schema_version ?? null,
      downloadUrl: pkg.download_url || `${base}/api/v1/packages/${pkg.package_key}/download`,
      installedVersion: local?.version ?? null,
      // A newer version exists for something already installed.
      updateAvailable: Boolean(local && local.version !== pkg.version),
    };
  });
}

/* ─────────────────────────── install ─────────────────────────── */

/**
 * Download, verify and install one package.
 *
 * `onProgress` receives { phase, received, total } where phase is one of
 * 'downloading' | 'verifying' | 'installing'.
 *
 * The previous version of the same package is kept on disk until the new one
 * has verified AND opened, so a failure at any step leaves the grower with
 * working knowledge rather than none.
 */
export async function installPackage(pkg, { onProgress } = {}) {
  if (!pkg?.key || !pkg?.downloadUrl) throw new Error('That package is missing its download details.');

  const dir = ensureDirectory();
  const finalName = `${pkg.key}.sqlite`;
  // Downloaded under a temporary name so an interrupted download can never be
  // opened as if it were the installed package.
  const stagingName = `${pkg.key}.incoming.sqlite`;
  const staging = new File(dir, stagingName);
  const installed = new File(dir, finalName);

  if (staging.exists) staging.delete();

  onProgress?.({ phase: 'downloading', received: 0, total: pkg.byteSize ?? 0 });

  let downloaded;
  try {
    downloaded = await File.downloadFileAsync(pkg.downloadUrl, staging, { idempotent: true });
  } catch (e) {
    if (staging.exists) staging.delete();
    throw new Error(`Download failed: ${e?.message || 'connection lost'}`);
  }

  // --- integrity -----------------------------------------------------------
  onProgress?.({ phase: 'verifying', received: downloaded.size ?? 0, total: pkg.byteSize ?? 0 });

  if (pkg.byteSize && downloaded.size && downloaded.size !== pkg.byteSize) {
    downloaded.delete();
    throw new Error('The download is incomplete. Try again on a better connection.');
  }

  if (pkg.checksum) {
    const digest = (await downloaded.digest('SHA-256')).toLowerCase();
    if (digest !== String(pkg.checksum).toLowerCase()) {
      downloaded.delete();
      throw new Error('The downloaded package failed its integrity check and was discarded.');
    }
  }

  // --- readability ---------------------------------------------------------
  // Opened and inspected BEFORE it replaces anything. A file can pass a
  // checksum and still be a package this build cannot read.
  const meta = await readMeta(dir, stagingName);
  if (!meta) {
    downloaded.delete();
    throw new Error('The downloaded file is not a readable knowledge package.');
  }
  const major = Number(String(meta.schema_version || '0').split('.')[0]);
  if (major !== SUPPORTED_SCHEMA_MAJOR) {
    downloaded.delete();
    throw new Error(
      `This package needs a newer version of Grow guide (package schema ${meta.schema_version}).`,
    );
  }

  // --- swap ----------------------------------------------------------------
  onProgress?.({ phase: 'installing', received: downloaded.size ?? 0, total: pkg.byteSize ?? 0 });

  // The outgoing package is held aside, not deleted, until the new one is in
  // place — that is what makes a rollback possible.
  const backupName = `${pkg.key}.previous.sqlite`;
  const backup = new File(dir, backupName);
  if (backup.exists) backup.delete();
  if (installed.exists) installed.move(backup);

  try {
    downloaded.move(installed);
  } catch (e) {
    // Put the working package back before reporting the failure.
    if (backup.exists && !installed.exists) backup.move(installed);
    throw new Error(`Could not install the package: ${e?.message || 'file error'}`);
  }

  const list = (await installedPackages()).filter((p) => p.key !== pkg.key);
  list.push({
    key: pkg.key,
    name: pkg.name || meta.display_name || pkg.key,
    version: meta.version || pkg.version,
    language: meta.language || pkg.language || null,
    region: meta.region || pkg.region || null,
    schemaVersion: meta.schema_version,
    documentCount: Number(meta.document_count || 0),
    sectionCount: Number(meta.section_count || 0),
    speciesCount: Number(meta.species_count || 0),
    fileName: finalName,
    installedAt: new Date().toISOString(),
    hasBackup: backup.exists,
  });
  await writeInstalled(list);

  return list.find((p) => p.key === pkg.key);
}

/**
 * Restore the previous version of a package.
 *
 * Available whenever an update kept a backup. Used when a new package installs
 * cleanly but turns out to be wrong, which no checksum can detect.
 */
export async function rollback(packageKey) {
  const dir = ensureDirectory();
  const backup = new File(dir, `${packageKey}.previous.sqlite`);
  if (!backup.exists) throw new Error('There is no previous version to go back to.');

  const installed = new File(dir, `${packageKey}.sqlite`);
  if (installed.exists) installed.delete();
  backup.move(installed);

  const meta = await readMeta(dir, `${packageKey}.sqlite`);
  const list = await installedPackages();
  const entry = list.find((p) => p.key === packageKey);
  if (entry && meta) {
    entry.version = meta.version;
    entry.documentCount = Number(meta.document_count || 0);
    entry.hasBackup = false;
    await writeInstalled(list);
  }
  return entry || null;
}

export async function uninstall(packageKey) {
  const dir = ensureDirectory();
  for (const suffix of ['.sqlite', '.previous.sqlite', '.incoming.sqlite']) {
    const file = new File(dir, `${packageKey}${suffix}`);
    if (file.exists) file.delete();
  }
  await writeInstalled((await installedPackages()).filter((p) => p.key !== packageKey));
}

/* ─────────────────────────── reading ─────────────────────────── */

// Databases are opened on demand and cached, because opening on every
// keystroke of a search would be wasteful.
const open = new Map();

async function database(fileName) {
  if (open.has(fileName)) return open.get(fileName);
  const dir = packageDirectory();
  const db = await SQLite.openDatabaseAsync(fileName, { readOnly: true }, dir.uri);
  open.set(fileName, db);
  return db;
}

export async function closeAll() {
  for (const [name, db] of open) {
    try {
      await db.closeAsync();
    } catch {
      /* already closed */
    }
    open.delete(name);
  }
}

async function readMeta(dir, fileName) {
  let db = null;
  try {
    db = await SQLite.openDatabaseAsync(fileName, { readOnly: true }, dir.uri);
    const rows = await db.getAllAsync('SELECT key, value FROM package_meta');
    return Object.fromEntries(rows.map((r) => [r.key, r.value]));
  } catch {
    return null;
  } finally {
    if (db) {
      try {
        await db.closeAsync();
      } catch {
        /* ignore */
      }
    }
  }
}

/**
 * Offline full-text search across every installed package.
 *
 * Returns rows carrying their provenance — document title, source, licence and
 * verification status — because an agricultural recommendation without its
 * source is not something a grower should act on.
 */
export async function search(query, { limit = 30, language = null, category = null } = {}) {
  const term = (query || '').trim();
  if (term.length < 2) return [];

  const packages = await installedPackages();
  if (!packages.length) return [];

  // FTS5 treats punctuation as syntax; a grower's query is plain words. Each
  // word becomes a prefix term so partial typing still matches.
  const match = term
    .split(/\s+/)
    .map((word) => word.replace(/["*()]/g, ''))
    .filter(Boolean)
    .map((word) => `"${word}"*`)
    .join(' ');
  if (!match) return [];

  const results = [];
  for (const pkg of packages) {
    let rows = [];
    try {
      const db = await database(pkg.fileName);
      rows = await db.getAllAsync(
        `SELECT
            m.kind                AS kind,
            sec.text              AS text,
            sec.section_path      AS section_path,
            sec.page_number       AS page_number,
            sec.table_data        AS table_data,
            d.id                  AS document_id,
            d.title               AS title,
            d.language            AS language,
            d.verification_status AS verification_status,
            s.name                AS source_name,
            s.licence             AS licence,
            s.attribution         AS attribution,
            (SELECT group_concat(category) FROM categories c WHERE c.document_id = d.id)
                                  AS categories
         FROM search
         JOIN search_map m ON m.rowid = search.rowid
         JOIN sections  sec ON sec.id = m.section_id
         JOIN documents d   ON d.id   = m.document_id
         JOIN sources   s   ON s.id   = d.source_id
         WHERE search MATCH ?
           AND (? IS NULL OR d.language = ?)
         ORDER BY rank
         LIMIT ?`,
        [match, language, language, limit],
      );
    } catch {
      // One unreadable package must not break search across the others.
      continue;
    }

    for (const row of rows) {
      if (category && !(row.categories || '').split(',').includes(category)) continue;
      results.push({
        packageKey: pkg.key,
        packageName: pkg.name,
        kind: row.kind,
        documentId: row.document_id,
        title: row.title,
        text: row.text,
        sectionPath: row.section_path,
        pageNumber: row.page_number,
        table: row.table_data ? safeJson(row.table_data) : null,
        language: row.language,
        categories: (row.categories || '').split(',').filter(Boolean),
        sourceName: row.source_name,
        licence: row.licence,
        attribution: row.attribution,
        // The app shows this prominently; see VERIFIED.
        verificationStatus: row.verification_status,
        isVerified: row.verification_status === VERIFIED,
      });
    }
  }

  return results.slice(0, limit);
}

/** Every section of one document, in order, for a detail view. */
export async function documentSections(packageKey, documentId) {
  const pkg = (await installedPackages()).find((p) => p.key === packageKey);
  if (!pkg) return [];
  const db = await database(pkg.fileName);
  const rows = await db.getAllAsync(
    `SELECT id, ordinal, kind, heading_level, page_number, section_path, text, table_data
       FROM sections WHERE document_id = ? ORDER BY ordinal`,
    [documentId],
  );
  return rows.map((r) => ({ ...r, table: r.table_data ? safeJson(r.table_data) : null }));
}

/** One document with its source and licence, for attribution display. */
export async function documentDetail(packageKey, documentId) {
  const pkg = (await installedPackages()).find((p) => p.key === packageKey);
  if (!pkg) return null;
  const db = await database(pkg.fileName);
  return db.getFirstAsync(
    `SELECT d.*, s.name AS source_name, s.organisation, s.licence, s.licence_url,
            s.attribution, s.url AS source_url
       FROM documents d JOIN sources s ON s.id = d.source_id
      WHERE d.id = ?`,
    [documentId],
  );
}

/** Species lookup by scientific OR vernacular name, which is how growers search. */
export async function findSpecies(name, { limit = 20 } = {}) {
  const term = (name || '').trim();
  if (term.length < 2) return [];
  const out = [];
  for (const pkg of await installedPackages()) {
    try {
      const db = await database(pkg.fileName);
      const rows = await db.getAllAsync(
        `SELECT sp.id, sp.scientific_name, sp.family, sp.genus, sp.verification_status,
                (SELECT group_concat(n.name) FROM species_names n
                  WHERE n.species_id = sp.id) AS names
           FROM species sp
           LEFT JOIN species_names sn ON sn.species_id = sp.id
          WHERE sp.scientific_name LIKE ? OR sn.name LIKE ?
          GROUP BY sp.id LIMIT ?`,
        [`%${term}%`, `%${term}%`, limit],
      );
      out.push(...rows.map((r) => ({ ...r, packageKey: pkg.key })));
    } catch {
      continue;
    }
  }
  return out.slice(0, limit);
}

/** Counts for the "what do I have offline" screen. Reads the packages, not a guess. */
export async function offlineSummary() {
  const packages = await installedPackages();
  const totals = { packages: packages.length, documents: 0, sections: 0, species: 0, languages: [] };
  const languages = new Set();
  for (const pkg of packages) {
    totals.documents += pkg.documentCount || 0;
    totals.sections += pkg.sectionCount || 0;
    totals.species += pkg.speciesCount || 0;
    if (pkg.language) languages.add(pkg.language);
  }
  totals.languages = [...languages];
  return totals;
}

function safeJson(value) {
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
}
