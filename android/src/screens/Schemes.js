// Government schemes, subsidies, loans and insurance, matched against the farmer's
// own land rather than listed generically.
//
// Everything here is written by a model that cannot know today's rules, and getting
// this wrong costs a farmer a bus fare and a wasted morning. So every scheme carries
// how confident the model is, every list ends with questions to ask a real officer,
// and the screen never implies it is an application portal.
import { useState } from 'react';
import { Linking, View } from 'react-native';
import {
  Appear, Badge, Button, CallCard, Caption, Chip, Empty, Field, Group, Icon, LinkList,
  Press, Row, SectionTitle, Screen, Sheet, Text, lift, radius, sp, useTheme,
} from '../ui/kit';
import { HELPLINE, LINKS } from '../links';
import { callModel, parseJson } from '../api';
import { SCHEMES_SYSTEM, schemesPrompt } from '../prompts';
import { feedback } from '../feedback';

// The things farmers most often come looking for, as one-tap starting points.
const FOCUS = [
  'Crop loan (KCC)', 'Drip irrigation subsidy', 'Crop insurance', 'Tractor or equipment',
  'Solar pump', 'Dairy or livestock', 'Poultry', 'Greenhouse or shade net',
  'Organic farming', 'Storage or cold room', 'Land development', 'Women farmers',
];

const FIT = {
  likely: { label: 'Likely fits you', tone: 'tint' },
  maybe: { label: 'Depends', tone: 'sun' },
  unlikely: { label: 'Probably not', tone: 'mute' },
};

export function Schemes({ profile, provider, apiKey, model, result, setResult, go, onBack }) {
  const c = useTheme();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(null); // a scheme object
  const [asking, setAsking] = useState(false);

  async function find(focus) {
    if (busy) return;
    if (!apiKey) return go('settings');
    setBusy(true);
    setErr('');
    setAsking(false);
    try {
      const { text, truncated } = await callModel({
        provider, apiKey, model, system: SCHEMES_SYSTEM, maxTokens: 6000, timeoutMs: 120000,
        messages: [{ role: 'user', text: schemesPrompt(query, profile, focus) }],
      });
      const r = parseJson(text, truncated);
      if (!Array.isArray(r.schemes) || !r.schemes.length) {
        throw new Error('No schemes came back. Try a different wording.');
      }
      setResult(r);
      feedback.success();
    } catch (e) {
      setErr(e?.message || 'Something went wrong. Try again.');
      feedback.error();
    } finally {
      setBusy(false);
    }
  }

  const schemes = result?.schemes || [];

  return (
    <>
      <Screen title="Schemes" subtitle="Subsidies, loans and insurance" onBack={onBack}>
        <Appear>
          <View style={{ paddingHorizontal: sp.lg, marginTop: sp.sm }}>
            <Field
              icon="search"
              value={query}
              onChangeText={setQuery}
              placeholder="What do you need help paying for?"
              returnKeyType="search"
              onSubmitEditing={() => find()}
            />
            <Button
              title={schemes.length ? 'Search again' : 'Find schemes for my farm'}
              icon="doc"
              onPress={() => find()}
              loading={busy}
              style={{ marginTop: sp.md }}
            />
          </View>

          {!busy && (
            <>
              <SectionTitle>Or start from what you need</SectionTitle>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginHorizontal: sp.lg }}>
                {FOCUS.map((f) => (
                  <Chip key={f} label={f} onPress={() => { setQuery(f); find(f); }} />
                ))}
              </View>
            </>
          )}

          {busy && (
            <View
              style={{
                marginHorizontal: sp.lg, marginTop: sp.lg, padding: sp.lg,
                backgroundColor: c.card, borderRadius: radius.lg,
              }}
            >
              <Text variant="headline">Looking for what you qualify for</Text>
              <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xs }}>
                Matching central and state schemes against your land, crops and location.
              </Text>
            </View>
          )}

          {!!err && !busy && (
            <View
              style={{
                marginHorizontal: sp.lg, marginTop: sp.lg, padding: sp.lg,
                backgroundColor: c.card, borderRadius: radius.lg,
                flexDirection: 'row', alignItems: 'flex-start',
              }}
            >
              <Icon name="alert" size={19} color={c.bad} />
              <Text variant="callout" style={{ flex: 1, marginLeft: sp.md }}>{err}</Text>
            </View>
          )}
        </Appear>

        {!!result && !busy && (
          <Appear delay={60}>
            {!!result.summary && (
              <View
                style={[
                  {
                    marginHorizontal: sp.lg, marginTop: sp.xl, padding: sp.lg,
                    backgroundColor: c.tintSoft, borderRadius: radius.lg,
                  },
                ]}
              >
                <Text variant="callout" color={c.mode === 'dark' ? c.ink : c.tint}>{result.summary}</Text>
              </View>
            )}

            <SectionTitle>{schemes.length} worth your time</SectionTitle>
            <View style={{ marginHorizontal: sp.lg, gap: sp.md }}>
              {schemes.map((s, i) => (
                <SchemeCard key={s.name + i} s={s} onOpen={() => { feedback.tap(); setOpen(s); }} />
              ))}
            </View>

            {!!(result.ask_officer || []).length && (
              <>
                <SectionTitle>Ask the officer these</SectionTitle>
                <Group>
                  {result.ask_officer.map((q, i) => (
                    <Row key={i} align="top">
                      <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
                        <View style={{ width: 24, paddingTop: 2 }}>
                          <Icon name="chat" size={14} color={c.tint} />
                        </View>
                        <Text variant="callout" style={{ flex: 1 }}>{q}</Text>
                      </View>
                    </Row>
                  ))}
                </Group>
                <Button
                  title="Ask a follow-up question"
                  kind="secondary"
                  icon="chat"
                  onPress={() => go('ask')}
                  style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
                />
              </>
            )}

            <LinkList
              links={[...(result.links || []).filter((l) => /^https:\/\//.test(l.url || '')), ...LINKS.schemes]}
              title="Official portals"
            />

            <Caption style={{ marginTop: sp.xl }}>
              {result.note ? result.note + ' ' : ''}
              Scheme rules, amounts and deadlines change often and this list is written from general
              knowledge, not from a live government database. Always confirm at your block agriculture
              office, bank or the official portal before you spend a day travelling.
            </Caption>
          </Appear>
        )}

        {!result && !busy && !err && (
          <Appear delay={60}>
            <Empty
              icon="doc"
              title="Nothing searched yet"
              body="Pick what you need above, or describe it in your own words. Your village, land size and crops are used to judge what you would actually qualify for."
            />
            {/* The official portals are here whether or not a search has run — they
                are the places to verify anything the model says. */}
            <LinkList links={LINKS.schemes} title="Official portals" />
            <SectionTitle>Rather talk to someone?</SectionTitle>
            <CallCard {...HELPLINE} />
          </Appear>
        )}
      </Screen>

      <SchemeSheet
        scheme={open}
        onClose={() => setOpen(null)}
        onAsk={() => { setOpen(null); go('ask'); }}
        asking={asking}
        setAsking={setAsking}
      />
    </>
  );
}

function SchemeCard({ s, onOpen }) {
  const c = useTheme();
  const fit = FIT[s.fit] || FIT.maybe;
  return (
    <Press
      onPress={onOpen}
      scaleTo={0.99}
      style={[
        { backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg },
        lift(c, 0.6),
      ]}
      accessibilityRole="button"
    >
      <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
        <View
          style={{
            width: 36, height: 36, borderRadius: 10, marginRight: sp.md,
            backgroundColor: c.tintSoft, alignItems: 'center', justifyContent: 'center',
          }}
        >
          <Icon name={s.kind === 'loan' ? 'money' : 'doc'} size={19} color={c.tint} />
        </View>
        <View style={{ flex: 1 }}>
          <Text variant="headline" numberOfLines={2}>{s.name}</Text>
          {!!s.agency && (
            <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }} numberOfLines={1}>{s.agency}</Text>
          )}
        </View>
        <Icon name="chevron" size={16} color={c.faint} />
      </View>

      {!!s.what && (
        <Text variant="callout" color={c.ink2} style={{ marginTop: sp.md }} numberOfLines={2}>{s.what}</Text>
      )}
      {!!s.amount && (
        <Text variant="subhead" style={{ marginTop: sp.sm, fontWeight: '600' }} numberOfLines={2}>
          {s.amount}
        </Text>
      )}

      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginTop: sp.md }}>
        <Badge label={fit.label} tone={c[fit.tone]} icon={s.fit === 'likely' ? 'check' : undefined} />
        {!!s.kind && <Badge label={s.kind} tone={c.mute} />}
        {s.confidence === 'low' && <Badge label="Verify this one" tone={c.bad} icon="alert" />}
      </View>
    </Press>
  );
}

function SchemeSheet({ scheme, onClose, onAsk }) {
  const c = useTheme();
  if (!scheme) return null;
  const fit = FIT[scheme.fit] || FIT.maybe;
  return (
    <Sheet visible={!!scheme} onClose={onClose} title={scheme.name}>
      <View style={{ paddingBottom: sp.lg }}>
        <View style={{ paddingHorizontal: sp.lg, flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
          <Badge label={fit.label} tone={c[fit.tone]} />
          {!!scheme.agency && <Badge label={scheme.agency} tone={c.mute} />}
        </View>

        {!!scheme.fit_why && (
          <View
            style={{
              marginHorizontal: sp.lg, marginTop: sp.lg, padding: sp.lg,
              backgroundColor: c.tintSoft, borderRadius: radius.lg,
            }}
          >
            <Text variant="caption" color={c.tint} style={{ fontWeight: '600' }}>For your farm</Text>
            <Text variant="callout" style={{ marginTop: 3 }}>{scheme.fit_why}</Text>
          </View>
        )}

        <SectionTitle>Details</SectionTitle>
        <Group>
          <Detail label="What you get" value={scheme.what} icon="doc" />
          <Detail label="How much" value={scheme.amount} icon="money" />
          <Detail label="Who qualifies" value={scheme.eligible} icon="person" />
          <Detail label="How to apply" value={scheme.apply} icon="pin" />
        </Group>

        {!!scheme.url && /^https:\/\//.test(scheme.url) && (
          <Button
            title="Open the official page"
            kind="secondary"
            onPress={() => Linking.openURL(scheme.url).catch(() => {})}
            style={{ marginHorizontal: sp.lg, marginTop: sp.lg }}
          />
        )}

        <Button
          title="Ask about this scheme"
          kind="secondary"
          icon="chat"
          onPress={onAsk}
          style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
        />

        <Caption style={{ marginTop: sp.xl }}>
          {scheme.confidence === 'low'
            ? 'The details above are uncertain — treat this as a lead to check, not a fact. '
            : ''}
          Confirm the current rules, amount and deadline at your block agriculture office or bank
          before you act on this.
        </Caption>
      </View>
    </Sheet>
  );
}

function Detail({ label, value, icon }) {
  const c = useTheme();
  if (!value) return null;
  return (
    <Row align="top" icon={icon} iconBg={c.tint}>
      <Text variant="footnote" color={c.mute}>{label}</Text>
      <Text variant="callout" style={{ marginTop: 1 }}>{value}</Text>
    </Row>
  );
}
