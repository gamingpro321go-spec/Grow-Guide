// Home: one crop, three numbers, three places to go.
//
// The earlier version stacked the whole guide onto this screen — facts table, tips,
// mistakes, sources, disclaimer — and it read as a dump. A grower opening the app
// wants to know which crop is loaded and where to go next; everything else is
// reference material and now lives one tap away in the details sheet. Nothing was
// removed, only ranked.
import { useEffect, useRef, useState } from 'react';
import { Linking, ScrollView, StyleSheet, View } from 'react-native';
import {
  Appear, Badge, Button, CalendarStrip, CallCard, Caption, Chip, Empty, Field, Group,
  Icon, LinkList, Press, Row, SectionTitle, Screen, Sheet, Text, VideoList,
  lift, radius, sp, useTheme,
} from '../ui/kit';
import { HELPLINE, LINKS } from '../links';
import { SOILS } from '../constants';
import { callModel, parseJson } from '../api';
import { SUGGEST_SYSTEM, suggestPrompt } from '../prompts';
import { farmLine, greeting } from '../profile';
import { domainOf } from '../domains';
import { SchemesButton } from './Research';
import { feedback } from '../feedback';

const CONFIDENCE = {
  high: null, // the common case needs no badge at all
  medium: { label: 'Varies by region', tone: 'sun' },
  low: { label: 'Little reliable data', tone: 'bad' },
};

export function Home({
  guide, hasGuide, busy, err, search, cancel, recent, apiKey,
  profile, plant, setPlant, loc, setLoc, soil, setSoil, go,
  domain, onExit, provider, model, ideas, setIdeas,
}) {
  const c = useTheme();
  const d = domainOf(domain);
  const [sheet, setSheet] = useState(null); // 'search' | 'details' | null
  const [thinking, setThinking] = useState(false);

  // Replaces the shipped crop list: ask what suits this land, this month.
  async function suggestForMe() {
    if (thinking) return;
    if (!apiKey) return go('settings');
    setThinking(true);
    try {
      const month = new Date().toLocaleDateString('en-GB', { month: 'long' });
      const { text, truncated } = await callModel({
        provider, apiKey, model, system: SUGGEST_SYSTEM, maxTokens: 3000, timeoutMs: 120000,
        messages: [{ role: 'user', text: suggestPrompt(domain, profile, month) }],
      });
      const r = parseJson(text, truncated);
      if (!Array.isArray(r.options) || !r.options.length) throw new Error('Nothing came back.');
      setIdeas({ ...r, domain });
      feedback.success();
    } catch (e) {
      setIdeas({ error: e?.message || 'Could not get suggestions. Try again.', domain });
      feedback.error();
    } finally {
      setThinking(false);
    }
  }

  // Their own crops first, then what they looked up, then common ones — capped,
  // because a wall of chips is the clutter this screen is trying to lose.
  // Only what this farmer told us about or looked up themselves.
  const own = (domain === 'livestock' ? profile.animals : profile.crops) || [];
  const shortcuts = [...own, ...recent.filter((x) => !own.includes(x))].slice(0, 10);
  const mine = ideas && ideas.domain === domain ? ideas : null;

  function run(name) {
    setSheet(null);
    search(name);
  }

  const f = guide.facts || {};
  const conf = CONFIDENCE[guide.confidence];
  const problemCount = (guide.problems || []).length;
  const stageCount = (guide.stages || []).length;

  return (
    <>
      <Screen
        title={`${greeting()}${profile.name ? ', ' + profile.name.split(' ')[0] : ''}`}
        subtitle={[d.label, farmLine(profile)].filter(Boolean).join(' · ')}
        onBack={onExit}
        right={<SchemesButton go={go} />}
      >
        <Appear>
          <Press
            onPress={() => {
              feedback.tap();
              // Start from an empty box. The query used to persist — across domains
              // too — so typing appended to the last crop and produced names like
              // "Jersey CowMoringa".
              setPlant('');
              setSheet('search');
            }}
            scaleTo={0.985}
            style={{
              marginHorizontal: sp.lg, marginTop: sp.sm,
              flexDirection: 'row', alignItems: 'center',
              backgroundColor: c.card, borderRadius: radius.md,
              paddingHorizontal: sp.md, minHeight: 52,
              borderWidth: StyleSheet.hairlineWidth, borderColor: c.line,
            }}
            accessibilityRole="search"
            accessibilityLabel="Search any plant, tree or crop"
          >
            <Icon name="search" size={20} color={c.mute} />
            <Text variant="body" color={c.mute} style={{ marginLeft: sp.sm }} numberOfLines={1}>
              {d.searchPlaceholder}
            </Text>
          </Press>

          {busy && <Working onCancel={cancel} />}
          {!!err && !busy && <Problem message={err} onFix={() => go('settings')} />}

          {!apiKey && !busy && (
            <Press
              onPress={() => { feedback.tap(); go('settings'); }}
              style={{
                marginHorizontal: sp.lg, marginTop: sp.md, padding: sp.md,
                backgroundColor: c.tintSoft, borderRadius: radius.md,
                flexDirection: 'row', alignItems: 'center',
              }}
              accessibilityRole="button"
            >
              <Icon name="key" size={19} color={c.tint} />
              <Text variant="subhead" color={c.tint} style={{ flex: 1, marginLeft: sp.md }}>
                Add a Claude or Gemini key to search anything
              </Text>
              <Icon name="chevron" size={16} color={c.tint} />
            </Press>
          )}
        </Appear>

        {/* Nothing looked up in this part of the app yet. */}
        {!hasGuide && !busy && (
          <Appear delay={60}>
            <Empty
              icon={d.icon}
              title={`No ${d.noun} open`}
              body={`Search any ${d.noun} above, or let the app work out what actually suits your land and this month.`}
              action={
                <Button
                  title={`What suits my ${domain === 'livestock' ? 'farm' : 'land'}?`}
                  icon="spark"
                  onPress={() => { feedback.tap(); suggestForMe(); }}
                  loading={thinking}
                  full={false}
                />
              }
            />
            {shortcuts.length > 0 && (
              <>
                <SectionTitle>Yours</SectionTitle>
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginHorizontal: sp.lg }}>
                  {shortcuts.map((x) => <Chip key={x} label={x} onPress={() => run(x)} />)}
                </View>
              </>
            )}
            <Suggestions data={mine} busy={thinking} onPick={run} onRetry={suggestForMe} noun={d.noun} />
          </Appear>
        )}

        {/* The subject itself, as one calm object rather than a stack of sections. */}
        {hasGuide && (
        <Appear delay={60}>
          <View
            style={[
              {
                marginHorizontal: sp.lg, marginTop: sp.xl,
                backgroundColor: c.card, borderRadius: radius.xl,
                padding: sp.xl,
              },
              lift(c, 0.8),
            ]}
          >
            {!!conf && (
              <View style={{ flexDirection: 'row', marginBottom: sp.md }}>
                <Badge label={conf.label} tone={c[conf.tone]} icon="alert" />
              </View>
            )}

            <Text variant="title1" numberOfLines={2}>{guide.plant}</Text>
            {!!guide.scientific && (
              <Text variant="subhead" color={c.mute} style={{ marginTop: 2, fontStyle: 'italic' }} numberOfLines={1}>
                {guide.scientific}
              </Text>
            )}
            {!!guide.summary && (
              <Text variant="callout" color={c.ink2} style={{ marginTop: sp.md }} numberOfLines={3}>
                {guide.summary}
              </Text>
            )}

            {/* Three numbers, no more. The full table is in the details sheet. */}
            <View
              style={{
                flexDirection: 'row', marginTop: sp.xl, paddingTop: sp.lg,
                borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: c.line,
              }}
            >
              <Stat icon="drop" label="Water" value={f.water} />
              <Stat icon="sun" label="Sun" value={f.sunlight} />
              <Stat icon="check" label="Harvest" value={f.first_harvest} />
            </View>
          </View>

          <CalendarStrip
            sow={guide.calendar?.sow}
            harvest={guide.calendar?.harvest}
            note={guide.calendar?.note}
          />

          <Suitability s={guide.suitability} onPick={run} noun={d.noun} />

          <Press
            onPress={() => { feedback.tap(); setSheet('details'); }}
            style={{
              marginHorizontal: sp.lg, marginTop: sp.md,
              flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
              paddingVertical: sp.md,
            }}
            accessibilityRole="button"
          >
            <Text variant="subhead" color={c.tint} style={{ fontWeight: '600' }}>
              Everything about {guide.plant}
            </Text>
            <View style={{ marginLeft: 4 }}>
              <Icon name="chevron" size={15} color={c.tint} />
            </View>
          </Press>
        </Appear>
        )}

        {/* Where to go next. Three destinations, each carrying its own count so the
            row is informative rather than decorative. */}
        {hasGuide && (
        <Appear delay={120}>
          <Group style={{ marginTop: sp.sm }}>
            <Row
              label={domain === 'livestock' ? 'Life stages and feeding' : 'Stage-by-stage plan'}
              value={stageCount ? `${stageCount} stages` : undefined}
              icon="stages"
              onPress={() => go('stages')}
            />
            <Row
              label={domain === 'livestock' ? 'Diseases and health' : 'Problems and fixes'}
              value={problemCount ? `${problemCount}` : undefined}
              icon="alert"
              iconBg={c.sun}
              onPress={() => go('problems')}
            />
            {domain === 'livestock' && (
              <Row label="Breeding, housing and vaccines" icon="livestock" onPress={() => go('breeding')} />
            )}
            <Row label={`Ask about ${guide.plant}`} icon="chat" onPress={() => go('ask')} />
          </Group>

          {/* Free, offline and useful without any key — so it sits with the rest
              rather than being buried in settings. */}
          <SectionTitle>Tools</SectionTitle>
          <Group>
            <Row
              label="Calculators"
              value="Works offline"
              icon="compare"
              iconBg={c.tint}
              onPress={() => go('tools')}
            />
            <Row
              label="Government schemes and loans"
              icon="doc"
              iconBg={c.sun}
              onPress={() => go('schemes')}
            />
          </Group>

          {shortcuts.length > 0 && (
            <>
              <SectionTitle>{domain === 'livestock' ? 'Switch animal' : 'Switch crop'}</SectionTitle>
              <ScrollView
                horizontal
                showsHorizontalScrollIndicator={false}
                contentContainerStyle={{ paddingHorizontal: sp.lg, gap: sp.sm, paddingBottom: sp.xs }}
              >
                {shortcuts.map((x) => (
                  <Chip key={x} label={x} selected={x === guide.plant} onPress={() => run(x)} />
                ))}
              </ScrollView>
            </>
          )}

          <VideoList videos={guide.videos} />

          <LinkList
            links={[
              ...(guide.links || []).filter((l) => /^https:\/\//.test(l.url || '')),
              ...(LINKS[domain] || LINKS.farming),
            ]}
          />

          <SectionTitle>Need to talk to someone?</SectionTitle>
          <CallCard {...HELPLINE} />
        </Appear>
        )}

        {/* Without a guide the screen would otherwise end on an empty state, so the
            offline tools and the official links still have a home here. */}
        {!hasGuide && !busy && (
          <Appear delay={120}>
            <SectionTitle>Tools</SectionTitle>
            <Group>
              <Row label="Calculators" value="Works offline" icon="compare" onPress={() => go('tools')} />
              <Row label="Government schemes and loans" icon="doc" iconBg={c.sun} onPress={() => go('schemes')} />
            </Group>
            <LinkList links={LINKS[domain] || LINKS.farming} />
            <SectionTitle>Need to talk to someone?</SectionTitle>
            <CallCard {...HELPLINE} />
          </Appear>
        )}
      </Screen>

      <SearchSheet
        visible={sheet === 'search'}
        onClose={() => setSheet(null)}
        {...{ plant, setPlant, loc, setLoc, soil, setSoil, busy, run, recent, d }}
      />
      <DetailsSheet
        visible={sheet === 'details'}
        onClose={() => setSheet(null)}
        guide={guide}
      />
    </>
  );
}

/* ─────────────────────────── pieces ─────────────────────────── */

// What the app proposes now, in place of the list it used to ship: options worked
// out from this farm's soil, water, size and the month it currently is.
function Suggestions({ data, busy, onPick, onRetry, noun }) {
  const c = useTheme();
  if (busy) {
    return (
      <View style={{ marginHorizontal: sp.lg, padding: sp.lg, backgroundColor: c.card, borderRadius: radius.lg }}>
        <Text variant="headline">Working out what suits you</Text>
        <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xs }}>
          Matching your soil, water, land size and the season against what grows well in your district.
        </Text>
      </View>
    );
  }
  if (!data) return null;
  if (data.error) {
    return (
      <View style={{ marginHorizontal: sp.lg, padding: sp.lg, backgroundColor: c.card, borderRadius: radius.lg }}>
        <Text variant="callout">{data.error}</Text>
        <Button title="Try again" kind="secondary" onPress={onRetry} style={{ marginTop: sp.md }} />
      </View>
    );
  }

  return (
    <Appear>
      {!!data.summary && (
        <View
          style={{
            marginHorizontal: sp.lg, marginTop: sp.lg, padding: sp.lg,
            backgroundColor: c.tintSoft, borderRadius: radius.lg,
          }}
        >
          <Text variant="callout" color={c.mode === 'dark' ? c.ink : c.tint}>{data.summary}</Text>
        </View>
      )}
      <SectionTitle>Suited to your land</SectionTitle>
      <View style={{ marginHorizontal: sp.lg, gap: sp.sm }}>
        {data.options.map((o, i) => (
          <Press
            key={o.name + i}
            onPress={() => onPick(o.name)}
            scaleTo={0.99}
            style={{ backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg }}
            accessibilityRole="button"
          >
            <View style={{ flexDirection: 'row', alignItems: 'center' }}>
              <Text variant="headline" style={{ flex: 1 }} numberOfLines={2}>{o.name}</Text>
              <Icon name="chevron" size={16} color={c.faint} />
            </View>
            {!!o.why && (
              <Text variant="subhead" color={c.mute} style={{ marginTop: 2 }}>{o.why}</Text>
            )}
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginTop: sp.md }}>
              {!!o.season && <Badge label={o.season} tone={c.tint} icon="check" />}
              {!!o.effort && <Badge label={o.effort + ' effort'} tone={c.mute} />}
            </View>
          </Press>
        ))}
      </View>
      {!!data.note && <Caption>{data.note}</Caption>}
      <Button
        title="Suggest again"
        kind="secondary"
        icon="spark"
        onPress={onRetry}
        style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
      />
      <Caption>
        Tap any {noun} to get its full guide.
      </Caption>
    </Appear>
  );
}

// The question growers actually open the app with: not "how do I grow this" but
// "should I, on my land". The verdict is stated plainly and the alternatives are
// tappable, so a "poor" answer is a starting point rather than a dead end.
const VERDICT = {
  good: { label: 'Suits your farm', tone: 'tint', icon: 'check' },
  workable: { label: 'Workable with changes', tone: 'sun', icon: 'alert' },
  poor: { label: 'Not a good fit', tone: 'bad', icon: 'close' },
  unknown: { label: 'Need more about your farm', tone: 'mute', icon: 'person' },
};

function Suitability({ s, onPick, noun }) {
  const c = useTheme();
  if (!s?.verdict) return null;
  const v = VERDICT[s.verdict] || VERDICT.unknown;
  const alts = s.alternatives || [];

  return (
    <View
      style={{
        marginHorizontal: sp.lg, marginTop: sp.md,
        backgroundColor: c.card, borderRadius: radius.xl, padding: sp.xl,
      }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center' }}>
        <View
          style={{
            width: 34, height: 34, borderRadius: 17, marginRight: sp.md,
            backgroundColor: c.mode === 'dark' ? c.fill : c[v.tone] + '1A',
            alignItems: 'center', justifyContent: 'center',
          }}
        >
          <Icon name={v.icon} size={17} color={c[v.tone]} />
        </View>
        <View style={{ flex: 1 }}>
          <Text variant="caption" color={c.mute}>On your land</Text>
          <Text variant="headline" color={c[v.tone]}>{v.label}</Text>
        </View>
      </View>

      {!!s.why && <Text variant="callout" style={{ marginTop: sp.md }}>{s.why}</Text>}

      {!!(s.needs || []).length && (
        <View style={{ marginTop: sp.md }}>
          <Text variant="caption" color={c.mute} style={{ marginBottom: 4 }}>You would need to</Text>
          {s.needs.map((n, i) => (
            <View key={i} style={{ flexDirection: 'row', alignItems: 'flex-start', marginTop: 3 }}>
              <View style={{ width: 20, paddingTop: 4 }}>
                <Icon name="plus" size={11} color={c.sun} />
              </View>
              <Text variant="subhead" style={{ flex: 1 }}>{n}</Text>
            </View>
          ))}
        </View>
      )}

      {alts.length > 0 && (
        <View style={{ marginTop: sp.lg, paddingTop: sp.md, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: c.line }}>
          <Text variant="caption" color={c.mute}>Other {noun}s worth considering</Text>
          {alts.map((a, i) => (
            <Press
              key={a.name + i}
              onPress={() => onPick(a.name)}
              scaleTo={0.99}
              style={{ flexDirection: 'row', alignItems: 'center', paddingVertical: sp.sm }}
              accessibilityRole="button"
            >
              <View style={{ flex: 1 }}>
                <Text variant="subhead" style={{ fontWeight: '600' }}>{a.name}</Text>
                {!!a.why && (
                  <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }}>{a.why}</Text>
                )}
              </View>
              <Icon name="chevron" size={15} color={c.faint} />
            </Press>
          ))}
        </View>
      )}
    </View>
  );
}


// Models answer these fields in prose ("Daily drip for bearing palms, amount set by
// season (TNAU irrigation table)"). A glance wants the headline, so take the first
// clause; the details sheet still shows the sentence in full.
function headline(v) {
  if (!v) return null;
  const first = String(v).split(/[;(]|,\s/)[0].trim();
  return first.length >= 4 ? first : String(v).trim();
}

// One of the three hero numbers.
function Stat({ icon, label, value }) {
  const c = useTheme();
  return (
    <View style={{ flex: 1, paddingRight: sp.sm }}>
      <Icon name={icon} size={17} color={c.tint} />
      <Text variant="caption" color={c.mute} style={{ marginTop: 6 }}>{label}</Text>
      <Text variant="footnote" style={{ marginTop: 1, fontWeight: '500' }} numberOfLines={2}>
        {headline(value) || '—'}
      </Text>
    </View>
  );
}

// The guide takes 20–40 seconds. A bar that actually moves beats a spinner, and
// the copy says what is happening so the wait does not read as a hang.
function Working({ onCancel }) {
  const c = useTheme();
  const [pct, setPct] = useState(0.04);

  useEffect(() => {
    // Eases towards 90% and waits there — honest about not knowing real progress.
    const t = setInterval(() => setPct((p) => p + (0.92 - p) * 0.06), 400);
    return () => clearInterval(t);
  }, []);

  return (
    <View
      style={{
        marginHorizontal: sp.lg, marginTop: sp.md, padding: sp.lg,
        backgroundColor: c.card, borderRadius: radius.lg,
      }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center' }}>
        <Icon name="spark" size={19} color={c.tint} />
        <Text variant="headline" style={{ flex: 1, marginLeft: sp.sm }}>Writing your guide</Text>
        <Press onPress={() => { feedback.tap(); onCancel(); }} hitSlop={10} accessibilityRole="button">
          <Text variant="subhead" color={c.tint}>Cancel</Text>
        </Press>
      </View>
      <View style={{ height: 4, borderRadius: 2, backgroundColor: c.fill, marginTop: sp.md, overflow: 'hidden' }}>
        <View style={{ width: `${Math.round(pct * 100)}%`, height: 4, backgroundColor: c.tint, borderRadius: 2 }} />
      </View>
      <Text variant="footnote" color={c.mute} style={{ marginTop: sp.sm }}>
        Stages, minerals, water and problems for your soil and season. Usually 20–40 seconds.
      </Text>
    </View>
  );
}

function Problem({ message, onFix }) {
  const c = useTheme();
  const aboutKey = /key/i.test(message);
  return (
    <View
      style={{
        marginHorizontal: sp.lg, marginTop: sp.md, padding: sp.lg,
        backgroundColor: c.card, borderRadius: radius.lg,
      }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
        <Icon name="alert" size={19} color={c.bad} />
        <Text variant="callout" style={{ flex: 1, marginLeft: sp.md }}>{message}</Text>
      </View>
      {aboutKey && (
        <Button title="Open Settings" kind="secondary" onPress={onFix} style={{ marginTop: sp.md }} />
      )}
    </View>
  );
}

/* ─────────────────────────── sheets ─────────────────────────── */

function SearchSheet({ visible, onClose, plant, setPlant, loc, setLoc, soil, setSoil, busy, run, recent, d }) {
  const c = useTheme();
  const ref = useRef(null);
  const [more, setMore] = useState(false);

  // Open with the keyboard already up — one tap from home to typing.
  useEffect(() => {
    if (visible) {
      const t = setTimeout(() => ref.current?.focus(), 320);
      return () => clearTimeout(t);
    }
  }, [visible]);

  // Fold the extra options away again once a search actually runs, rather than
  // resetting from an effect when the sheet closes.
  const start = (name) => { setMore(false); run(name); };

  const typed = plant.trim();
  // Only their own history — the app no longer proposes a crop it picked.
  const matches = typed
    ? recent.filter((x) => x.toLowerCase().includes(typed.toLowerCase())).slice(0, 6)
    : recent.slice(0, 6);

  return (
    <Sheet visible={visible} onClose={onClose} title={d.searchTitle}>
      <View style={{ paddingHorizontal: sp.lg, paddingBottom: sp.lg }}>
        <Field
          inputRef={ref}
          icon="search"
          value={plant}
          onChangeText={setPlant}
          placeholder={d.searchPlaceholder}
          returnKeyType="search"
          autoCapitalize="words"
          autoCorrect={false}
          onSubmitEditing={() => start()}
        />

        {matches.length > 0 && (
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginTop: sp.md }}>
            {matches.map((x) => <Chip key={x} label={x} onPress={() => start(x)} />)}
          </View>
        )}

        {/* Location and soil already come from the profile, so they stay folded
            away. Most searches should be: type a name, press the button. */}
        <Press
          onPress={() => { feedback.select(); setMore(!more); }}
          style={{ flexDirection: 'row', alignItems: 'center', marginTop: sp.xl, paddingVertical: sp.sm }}
          accessibilityRole="button"
        >
          <Text variant="subhead" color={c.tint} style={{ flex: 1 }}>
            {more ? 'Hide' : 'Change'} location and soil
          </Text>
          <Icon name={more ? 'chevronDown' : 'chevron'} size={15} color={c.tint} />
        </Press>
        <Text variant="footnote" color={c.mute} numberOfLines={1}>
          {loc} · {soil}
        </Text>

        {more && (
          <Appear>
            <Field
              label="Location and climate"
              icon="pin"
              value={loc}
              onChangeText={setLoc}
              placeholder="District, State"
              autoCapitalize="words"
              style={{ marginTop: sp.lg }}
            />
            <Text variant="footnote" color={c.mute} style={{ marginTop: sp.lg, marginBottom: sp.sm, marginLeft: sp.xs }}>
              Soil
            </Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
              {SOILS.map((x) => (
                <Chip key={x} label={x} selected={soil === x} onPress={() => setSoil(x)} />
              ))}
            </View>
          </Appear>
        )}

        <Button
          title="Get the guide"
          icon="spark"
          onPress={() => start()}
          loading={busy}
          disabled={!typed}
          style={{ marginTop: sp.xxl }}
        />
      </View>
    </Sheet>
  );
}

// Everything that used to crowd the home screen, in the order a grower would ask
// for it: the numbers, what helps, what hurts, then where it came from.
function DetailsSheet({ visible, onClose, guide }) {
  const c = useTheme();
  const f = guide.facts || {};
  const facts = [
    ['Soil pH', f.soil_ph, 'leaf'],
    ['Sunlight', f.sunlight, 'sun'],
    ['Water', f.water, 'drop'],
    ['Spacing', f.spacing, 'stages'],
    ['Climate', f.climate, 'pin'],
    ['First harvest', f.first_harvest, 'check'],
    ['Life span', f.lifespan, 'leaf'],
  ].filter((x) => x[1]);

  const sources = (guide.sources || []).filter((x) => /^https:\/\//.test(x.url || ''));

  return (
    <Sheet visible={visible} onClose={onClose} title={guide.plant}>
      <View style={{ paddingBottom: sp.lg }}>
        {!!guide.family && (
          <Text variant="subhead" color={c.mute} style={{ paddingHorizontal: sp.lg, marginBottom: sp.sm }}>
            {guide.family}
          </Text>
        )}

        {facts.length > 0 && (
          <>
            <SectionTitle style={{ marginTop: sp.md }}>At a glance</SectionTitle>
            <Group>
              {facts.map(([k, v, icon]) => (
                <Row key={k} align="top" icon={icon} iconBg={c.tint}>
                  <Text variant="footnote" color={c.mute}>{k}</Text>
                  <Text variant="callout" style={{ marginTop: 1 }}>{v}</Text>
                </Row>
              ))}
            </Group>
          </>
        )}

        <Bullets title="For more growth" items={guide.boost} icon="plus" tone={c.tint} />
        <Bullets title="Avoid these" items={guide.avoid} icon="close" tone={c.bad} />

        {sources.length > 0 && (
          <>
            <SectionTitle>Sources</SectionTitle>
            <Group>
              {sources.map((x) => (
                <Row
                  key={x.url}
                  label={x.title || x.url}
                  onPress={() => Linking.openURL(x.url).catch(() => {})}
                />
              ))}
            </Group>
          </>
        )}

        <Caption style={{ marginTop: sp.xl }}>
          {guide.note ? guide.note + ' ' : ''}
          Before spraying anything chemical, check the product, dose and safety with your local KVK
          or agriculture officer.
        </Caption>
      </View>
    </Sheet>
  );
}

function Bullets({ title, items, icon, tone }) {
  const c = useTheme();
  if (!items?.length) return null;
  return (
    <>
      <SectionTitle>{title}</SectionTitle>
      <Group>
        {items.map((x, i) => (
          <Row key={i} align="top">
            <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
              <View style={{ width: 24, paddingTop: 3 }}>
                <Icon name={icon} size={14} color={tone || c.tint} />
              </View>
              <Text variant="callout" style={{ flex: 1 }}>{x}</Text>
            </View>
          </Row>
        ))}
      </Group>
    </>
  );
}
