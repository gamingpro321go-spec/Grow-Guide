// Offline agricultural knowledge: install packages, then search them with no signal.
//
// This is the part of the app that works when nothing else does. Once a package is
// installed the search below makes no network call at all, costs nothing, and does
// not touch an API key — which is the difference between a tool a farmer can rely on
// in a field and one that only works in town.
//
// Every result carries its source, its licence and whether a human reviewed it. An
// agricultural recommendation without that is not something anyone should act on, so
// the provenance is shown on the result itself rather than hidden behind a tap.
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';
import {
  Appear, Badge, Button, Caption, Chip, Field, Group, Icon, Press, Row,
  Screen, SectionTitle, Sheet, Text, lift, radius, sp, useTheme,
} from '../ui/kit';
import { feedback } from '../feedback';
import {
  catalogue, documentSections, getServerUrl, installPackage, installedPackages,
  offlineSummary, rollback, search, setServerUrl, uninstall,
} from '../knowledge';

const LANGUAGES = [
  { key: null, label: 'Any' },
  { key: 'en', label: 'English' },
  { key: 'ta', label: 'தமிழ்' },
];

export function Knowledge({ onBack }) {
  const c = useTheme();

  const [server, setServer] = useState(null);
  const [serverDraft, setServerDraft] = useState('');
  const [installed, setInstalled] = useState([]);
  const [summary, setSummary] = useState(null);

  const [query, setQuery] = useState('');
  const [language, setLanguage] = useState(null);
  const [results, setResults] = useState(null);
  const [searching, setSearching] = useState(false);

  const [available, setAvailable] = useState(null);
  const [loadingCatalogue, setLoadingCatalogue] = useState(false);
  const [busyKey, setBusyKey] = useState(null);
  const [progress, setProgress] = useState(null);
  const [err, setErr] = useState(null);
  const [notice, setNotice] = useState(null);
  const [detail, setDetail] = useState(null);
  const [manage, setManage] = useState(false);

  const refresh = useCallback(async () => {
    const [list, totals, url] = await Promise.all([
      installedPackages(), offlineSummary(), getServerUrl(),
    ]);
    setInstalled(list);
    setSummary(totals);
    setServer(url);
    setServerDraft(url || '');
  }, []);

  // Same shape as App.js's own startup effect: the work goes in an async IIFE
  // so nothing writes state synchronously in the effect body.
  useEffect(() => {
    (async () => { await refresh(); })();
  }, [refresh]);

  // A query under two characters has no results by definition, so that is
  // derived rather than stored. Clearing it with setState inside the effect
  // below would make the effect cascade a render on every keystroke.
  const tooShort = query.trim().length < 2;
  const shown = tooShort ? null : results;

  // Debounced: the query runs locally, but FTS over a large package is still
  // work worth not repeating on every keystroke. Every setState below happens
  // inside the timer or the promise, never synchronously in the effect body.
  useEffect(() => {
    if (query.trim().length < 2) return undefined;
    let cancelled = false;
    const timer = setTimeout(async () => {
      if (cancelled) return;
      setSearching(true);
      try {
        const rows = await search(query, { language, limit: 40 });
        if (!cancelled) setResults(rows);
      } catch (e) {
        if (!cancelled) { setErr(e.message); setResults([]); }
      } finally {
        if (!cancelled) setSearching(false);
      }
    }, 280);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [query, language, installed]);

  async function loadCatalogue() {
    setErr(null);
    setLoadingCatalogue(true);
    try {
      setAvailable(await catalogue());
    } catch (e) {
      setErr(e.message);
      setAvailable([]);
    } finally {
      setLoadingCatalogue(false);
    }
  }

  async function install(pkg) {
    setErr(null);
    setNotice(null);
    setBusyKey(pkg.key);
    try {
      const entry = await installPackage(pkg, { onProgress: setProgress });
      setNotice(`${entry.name} is ready to use offline.`);
      feedback.success?.();
      await refresh();
      await loadCatalogue();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyKey(null);
      setProgress(null);
    }
  }

  async function remove(pkg) {
    await uninstall(pkg.key);
    setNotice(`${pkg.name} removed. Other packages are untouched.`);
    await refresh();
  }

  async function goBack(pkg) {
    setErr(null);
    try {
      await rollback(pkg.key);
      setNotice(`${pkg.name} rolled back to the previous version.`);
      await refresh();
    } catch (e) {
      setErr(e.message);
    }
  }

  const hasOffline = installed.length > 0;

  return (
    <>
      <Screen
        title="Knowledge"
        subtitle={hasOffline ? 'Works without a signal' : 'Install a pack to use offline'}
        onBack={onBack}
      >
        <Appear>
          {/* ---- what is available offline right now ---- */}
          {hasOffline ? (
            <View style={{ marginHorizontal: sp.lg, marginTop: sp.md }}>
              <View
                style={[
                  {
                    backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg,
                    flexDirection: 'row', alignItems: 'center', gap: sp.md,
                  },
                  lift(c, 0.6),
                ]}
              >
                <Icon name="leaf" size={22} color={c.primary} />
                <View style={{ flex: 1 }}>
                  <Text variant="label">Available offline</Text>
                  <Caption>
                    {summary?.documents ?? 0} documents · {summary?.sections ?? 0} sections
                    {summary?.species ? ` · ${summary.species} species` : ''}
                  </Caption>
                </View>
                <Badge label="No signal needed" tone="good" />
              </View>
            </View>
          ) : null}

          {/* ---- search ---- */}
          <View style={{ marginHorizontal: sp.lg, marginTop: sp.lg }}>
            <Field
              label="Search your offline knowledge"
              hint={hasOffline
                ? 'Crop, pest, disease, nutrient — in English or Tamil'
                : 'Install a knowledge pack first'}
              icon="search"
              value={query}
              onChangeText={setQuery}
              editable={hasOffline}
              autoCorrect={false}
              returnKeyType="search"
            />
            <View style={{ flexDirection: 'row', gap: sp.sm, marginTop: sp.sm }}>
              {LANGUAGES.map((l) => (
                <Chip
                  key={l.label}
                  label={l.label}
                  selected={language === l.key}
                  onPress={() => { feedback.tap(); setLanguage(l.key); }}
                />
              ))}
            </View>
          </View>

          {searching ? (
            <View style={{ padding: sp.lg, alignItems: 'center' }}>
              <ActivityIndicator color={c.primary} />
            </View>
          ) : null}

          {shown !== null && !searching ? (
            <View style={{ marginTop: sp.lg }}>
              <SectionTitle>
                {shown.length ? `${shown.length} result${shown.length === 1 ? '' : 's'}` : 'No matches'}
              </SectionTitle>
              {shown.length === 0 ? (
                <Caption style={{ marginHorizontal: sp.lg }}>
                  Nothing in your installed packs matches that. Try a shorter word, or
                  install another pack.
                </Caption>
              ) : null}
              <View style={{ marginHorizontal: sp.lg, gap: sp.md }}>
                {shown.map((r, i) => (
                  <Press
                    key={`${r.documentId}-${i}`}
                    onPress={() => { feedback.tap(); setDetail(r); }}
                    scaleTo={0.99}
                    style={[
                      { backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg },
                      lift(c, 0.6),
                    ]}
                  >
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: sp.sm }}>
                      <Text variant="label" style={{ flex: 1 }} numberOfLines={2}>
                        {r.title || 'Untitled document'}
                      </Text>
                      {/* The single most important signal on this screen. */}
                      <Badge
                        label={r.isVerified ? 'Reviewed' : 'Unreviewed'}
                        tone={r.isVerified ? 'good' : 'warn'}
                      />
                    </View>
                    {r.sectionPath ? (
                      <Caption style={{ marginTop: 2 }}>{r.sectionPath}</Caption>
                    ) : null}
                    <Text style={{ marginTop: sp.sm }} numberOfLines={4}>
                      {r.text}
                    </Text>
                    <Caption style={{ marginTop: sp.sm }}>
                      {r.sourceName}
                      {r.pageNumber ? ` · page ${r.pageNumber}` : ''}
                      {r.licence ? ` · ${r.licence}` : ''}
                    </Caption>
                  </Press>
                ))}
              </View>
            </View>
          ) : null}

          {/* ---- manage ---- */}
          <View style={{ marginTop: sp.xl }}>
            <SectionTitle>Knowledge packs</SectionTitle>
            <Group>
              <Row
                label="Installed packs"
                value={`${installed.length}`}
                icon="download"
                onPress={() => { feedback.tap(); setManage(true); }}
              />
              <Row
                label="Server"
                value={server || 'Not set'}
                icon="link"
                onPress={() => { feedback.tap(); setManage(true); }}
              />
            </Group>
            <Caption style={{ marginHorizontal: sp.lg, marginTop: sp.sm }}>
              Packs are read-only and contain only material the source permits to be
              redistributed. Downloading one needs a connection; using it never does.
            </Caption>
          </View>

          {notice ? (
            <Caption style={{ marginHorizontal: sp.lg, marginTop: sp.md, color: c.primary }}>
              {notice}
            </Caption>
          ) : null}
          {err ? (
            <Caption style={{ marginHorizontal: sp.lg, marginTop: sp.md, color: c.danger }}>
              {err}
            </Caption>
          ) : null}
        </Appear>
      </Screen>

      {/* ---- manage sheet ---- */}
      <Sheet visible={manage} onClose={() => setManage(false)} title="Knowledge packs">
        <View style={{ gap: sp.md }}>
          <Field
            label="Knowledge server"
            hint="The address of your GrowGuide Foundry server"
            icon="link"
            placeholder="https://foundry.example.org"
            value={serverDraft}
            onChangeText={setServerDraft}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="url"
          />
          <Button
            title="Save address"
            kind="secondary"
            onPress={async () => {
              const saved = await setServerUrl(serverDraft);
              setServer(saved);
              setNotice(saved ? 'Server address saved.' : 'Server address cleared.');
              setAvailable(null);
            }}
          />

          {installed.length ? (
            <>
              <SectionTitle>Installed</SectionTitle>
              {installed.map((p) => (
                <Group key={p.key}>
                  <Row label={p.name} value={`v${p.version}`} icon="leaf" />
                  <Row
                    label="Documents"
                    value={`${p.documentCount ?? 0}`}
                    icon="doc"
                  />
                  {p.hasBackup ? (
                    <Row
                      label="Go back to previous version"
                      icon="undo"
                      onPress={() => goBack(p)}
                    />
                  ) : null}
                  <Row label="Remove" icon="trash" danger onPress={() => remove(p)} />
                </Group>
              ))}
            </>
          ) : null}

          <SectionTitle>Available</SectionTitle>
          <Button
            title={loadingCatalogue ? 'Checking…' : 'Check the server'}
            kind="secondary"
            loading={loadingCatalogue}
            onPress={loadCatalogue}
            disabled={!server}
          />
          {!server ? (
            <Caption>Set the server address above first.</Caption>
          ) : null}

          {available?.length === 0 && !loadingCatalogue ? (
            <Caption>
              The server has no published packs yet. A pack appears here once its
              source records redistribution permission and its documents are approved.
            </Caption>
          ) : null}

          {(available || []).map((pkg) => (
            <Group key={pkg.key}>
              <Row label={pkg.name} value={`v${pkg.version}`} icon="leaf" />
              <Row
                label="Size"
                value={pkg.byteSize ? `${Math.round(pkg.byteSize / 1024)} KB` : 'unknown'}
                icon="download"
              />
              {busyKey === pkg.key ? (
                <Row
                  label={progress?.phase === 'verifying' ? 'Checking integrity…' : 'Downloading…'}
                  right={<ActivityIndicator color={c.primary} />}
                />
              ) : (
                <Row
                  label={
                    pkg.installedVersion
                      ? (pkg.updateAvailable ? 'Update' : 'Installed')
                      : 'Install'
                  }
                  icon="download"
                  onPress={
                    pkg.installedVersion && !pkg.updateAvailable
                      ? undefined
                      : () => install(pkg)
                  }
                />
              )}
            </Group>
          ))}
        </View>
      </Sheet>

      {/* ---- result detail ---- */}
      <Sheet
        visible={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail?.title || 'Document'}
      >
        {detail ? <Detail result={detail} /> : null}
      </Sheet>
    </>
  );
}

// One result in full, with its table intact when it has one and its attribution
// always. A table flattened into a sentence loses the value-to-header pairing that
// makes a dose schedule usable, so it is rendered as a grid.
function Detail({ result }) {
  const c = useTheme();
  const [sections, setSections] = useState(null);

  useEffect(() => {
    let cancelled = false;
    documentSections(result.packageKey, result.documentId)
      .then((rows) => { if (!cancelled) setSections(rows); })
      .catch(() => { if (!cancelled) setSections([]); });
    return () => { cancelled = true; };
  }, [result]);

  return (
    <View style={{ gap: sp.md }}>
      <View style={{ flexDirection: 'row', gap: sp.sm, flexWrap: 'wrap' }}>
        <Badge
          label={result.isVerified ? 'Human reviewed' : 'Not reviewed'}
          tone={result.isVerified ? 'good' : 'warn'}
        />
        {result.categories.slice(0, 3).map((cat) => (
          <Badge key={cat} label={cat.replace(/_/g, ' ')} />
        ))}
      </View>

      {!result.isVerified ? (
        <Caption style={{ color: c.danger }}>
          This has not been checked by a reviewer. Confirm it with your local
          agricultural officer before acting on it.
        </Caption>
      ) : null}

      {result.table ? <TableView table={result.table} /> : null}

      {sections === null ? (
        <ActivityIndicator color={c.primary} />
      ) : (
        sections.map((s) => (
          <View key={s.id}>
            {s.kind === 'heading' ? (
              <Text variant="label" style={{ marginTop: sp.sm }}>{s.text}</Text>
            ) : s.table ? (
              <TableView table={s.table} />
            ) : (
              <Text>{s.kind === 'list_item' ? `• ${s.text}` : s.text}</Text>
            )}
          </View>
        ))
      )}

      <View style={{ marginTop: sp.md }}>
        <Caption>Source: {result.sourceName}</Caption>
        {result.attribution ? <Caption>Attribution: {result.attribution}</Caption> : null}
        {result.licence ? <Caption>Licence: {result.licence}</Caption> : null}
      </View>
    </View>
  );
}

function TableView({ table }) {
  const c = useTheme();
  if (!table?.rows?.length) return null;
  return (
    <View style={{ borderRadius: radius.md, overflow: 'hidden', borderWidth: 1, borderColor: c.line }}>
      {table.headers?.length ? (
        <View style={{ flexDirection: 'row', backgroundColor: c.bgAlt ?? c.card }}>
          {table.headers.map((h, i) => (
            <Text key={i} variant="label" style={{ flex: 1, padding: sp.sm }}>{h}</Text>
          ))}
        </View>
      ) : null}
      {table.rows.map((row, ri) => (
        <View
          key={ri}
          style={{ flexDirection: 'row', borderTopWidth: 1, borderTopColor: c.line }}
        >
          {row.map((cell, ci) => (
            <Text key={ci} style={{ flex: 1, padding: sp.sm }}>{cell}</Text>
          ))}
        </View>
      ))}
      {table.is_partial ? (
        <Caption style={{ padding: sp.sm }}>
          This table was recovered from a PDF layout and may be incomplete.
        </Caption>
      ) : null}
    </View>
  );
}
