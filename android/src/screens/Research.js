// The research part: describe a problem, get approaches to try, then make each one
// prove itself against whatever already exists.
//
// The honesty labelling is the whole point. A model will happily invent a plausible
// new manure, and a farmer acting on that loses a season. So every idea is marked
// proven / emerging / experimental, every idea carries how to trial it small before
// betting the farm, and the compare step exists so a novel idea has to beat the
// things they could simply buy.
import { useState } from 'react';
import { Image, View } from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import {
  Appear, Badge, Bars, Button, Caption, Chip, Empty, Field, Group, Icon, LinkList,
  Press, Row, SectionTitle, Screen, Sheet, Text, VideoList, lift, radius, sp, useTheme,
} from '../ui/kit';
import { LINKS } from '../links';
import { callModel, parseJson } from '../api';
import { RESEARCH_SYSTEM, comparePrompt, researchPrompt } from '../prompts';
import { DOMAIN } from '../domains';
import { feedback } from '../feedback';

const STATUS = {
  proven: { label: 'Proven', tone: 'tint', hint: 'Well established in research or extension practice.' },
  emerging: { label: 'Emerging', tone: 'sun', hint: 'Some evidence, not yet standard practice.' },
  experimental: { label: 'Untested idea', tone: 'bad', hint: 'A reasoned idea that has not been properly tested. Trial it small.' },
};

// The comparison table reads as a ranking, so each word maps to a 1–3 score where
// 3 is always "better for the farmer".
const SCORE = {
  cost: { low: 3, medium: 2, high: 1 },
  effort: { low: 3, medium: 2, high: 1 },
  speed: { fast: 3, medium: 2, slow: 1 },
  evidence: { proven: 3, some: 2, little: 1 },
};

export function Research({ profile, provider, apiKey, model, study, setStudy, go, onExit }) {
  const c = useTheme();
  const [goal, setGoal] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [open, setOpen] = useState(null);
  // A photo of the actual problem beats any description of it.
  const [photo, setPhoto] = useState(null);

  async function attach(camera) {
    try {
      if (camera) {
        const perm = await ImagePicker.requestCameraPermissionsAsync();
        if (!perm.granted) return;
      }
      const opts = { mediaTypes: ['images'], quality: 0.5, base64: true };
      const r = camera
        ? await ImagePicker.launchCameraAsync(opts)
        : await ImagePicker.launchImageLibraryAsync(opts);
      if (!r.canceled && r.assets?.[0]?.base64) { feedback.tap(); setPhoto(r.assets[0]); }
    } catch { /* the picker was closed */ }
  }

  async function explore(text) {
    const g = (text ?? goal).trim();
    if (!g || busy) return;
    if (!apiKey) return go('settings');
    setGoal(g);
    setBusy(true);
    setErr('');
    try {
      const { text: out, truncated } = await callModel({
        provider, apiKey, model, system: RESEARCH_SYSTEM, maxTokens: 7000, timeoutMs: 120000,
        messages: [{ role: 'user', text: researchPrompt(g, profile, !!photo), image: photo }],
      });
      const r = parseJson(out, truncated);
      if (!Array.isArray(r.ideas) || !r.ideas.length) {
        throw new Error('No approaches came back. Try describing the problem differently.');
      }
      setStudy({ ...r, goal: r.goal || g, asked: g, compare: {}, photo: photo?.uri || null });
      feedback.success();
    } catch (e) {
      setErr(e?.message || 'Something went wrong. Try again.');
      feedback.error();
    } finally {
      setBusy(false);
    }
  }

  // Compare one idea against what already exists. Cached per idea so reopening the
  // sheet does not spend the farmer's credit again.
  async function compare(idea) {
    if (study?.compare?.[idea.name]) return;
    try {
      const { text, truncated } = await callModel({
        provider, apiKey, model, system: RESEARCH_SYSTEM, maxTokens: 4000, timeoutMs: 120000,
        messages: [{ role: 'user', text: comparePrompt(idea, study.asked, profile) }],
      });
      const r = parseJson(text, truncated);
      setStudy((s) => ({ ...s, compare: { ...s.compare, [idea.name]: r } }));
      feedback.success();
    } catch (e) {
      setStudy((s) => ({
        ...s,
        compare: { ...s.compare, [idea.name]: { error: e?.message || 'Could not compare. Try again.' } },
      }));
      feedback.error();
    }
  }

  const ideas = study?.ideas || [];

  return (
    <>
      <Screen
        title="Research"
        subtitle="Find, test and compare new ideas"
        onBack={onExit}
        right={<SchemesButton go={go} />}
      >
        <Appear>
          <View style={{ paddingHorizontal: sp.lg, marginTop: sp.sm }}>
            <Field
              icon="flask"
              value={goal}
              onChangeText={setGoal}
              placeholder="What do you want to solve or make?"
              returnKeyType="search"
              onSubmitEditing={() => explore()}
              multiline
            />
            {!!photo && (
              <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: sp.md }}>
                <Image source={{ uri: photo.uri }} style={{ width: 54, height: 54, borderRadius: radius.sm }} />
                <Text variant="footnote" color={c.mute} style={{ flex: 1, marginLeft: sp.md }}>
                  Photo attached. It will be described and used to shape the approaches.
                </Text>
                <Press onPress={() => setPhoto(null)} hitSlop={10} accessibilityRole="button" accessibilityLabel="Remove photo">
                  <View
                    style={{
                      width: 28, height: 28, borderRadius: 14, backgroundColor: c.fill,
                      alignItems: 'center', justifyContent: 'center',
                    }}
                  >
                    <Icon name="close" size={14} color={c.mute} />
                  </View>
                </Press>
              </View>
            )}

            <View style={{ flexDirection: 'row', gap: sp.sm, marginTop: sp.md }}>
              <Button
                title="Camera"
                kind="secondary"
                icon="camera"
                onPress={() => attach(true)}
                style={{ flex: 1 }}
              />
              <Button
                title="Upload"
                kind="secondary"
                icon="image"
                onPress={() => attach(false)}
                style={{ flex: 1 }}
              />
            </View>

            <Button
              title="Explore approaches"
              icon="spark"
              onPress={() => explore()}
              loading={busy}
              disabled={!goal.trim()}
              style={{ marginTop: sp.md }}
            />
          </View>

          {!busy && !study && (
            <>
              <SectionTitle>Try one of these</SectionTitle>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginHorizontal: sp.lg }}>
                {DOMAIN.research.suggest.map((s) => (
                  <Chip key={s} label={s} onPress={() => explore(s)} />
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
              <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                <Icon name="flask" size={19} color={c.tint} />
                <Text variant="headline" style={{ marginLeft: sp.sm }}>Working through it</Text>
              </View>
              <Text variant="footnote" color={c.mute} style={{ marginTop: sp.sm }}>
                Looking for approaches that fit your land, and marking honestly which are proven and
                which are only ideas.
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

        {!!study && !busy && (
          <Appear delay={60}>
            {!!study.photo && (
              <Image
                source={{ uri: study.photo }}
                style={{
                  marginHorizontal: sp.lg, marginTop: sp.xl, height: 180,
                  borderRadius: radius.lg, backgroundColor: c.fill,
                }}
                resizeMode="cover"
              />
            )}
            <View style={{ paddingHorizontal: sp.lg, marginTop: sp.xl }}>
              <Text variant="footnote" color={c.mute}>Studying</Text>
              <Text variant="title3" style={{ marginTop: 2 }}>{study.goal}</Text>
              {!!study.summary && (
                <Text variant="callout" color={c.ink2} style={{ marginTop: sp.md }}>{study.summary}</Text>
              )}
            </View>

            <SectionTitle>{ideas.length} approaches, most practical first</SectionTitle>
            <View style={{ marginHorizontal: sp.lg, gap: sp.md }}>
              {ideas.map((idea, i) => (
                <IdeaCard
                  key={idea.name + i}
                  idea={idea}
                  rank={i + 1}
                  onOpen={() => { feedback.tap(); setOpen(idea); compare(idea); }}
                />
              ))}
            </View>

            <VideoList videos={study.videos} title="Watch it being done" />

            <LinkList links={[...(study.links || []).filter((l) => /^https:\/\//.test(l.url || '')), ...LINKS.research]} title="Read more" />

            <Caption style={{ marginTop: sp.xl }}>
              {study.note ? study.note + ' ' : ''}
              Anything marked as an untested idea is reasoning, not evidence. Trial it on a small patch
              or a few animals and compare against what you already do before you change the whole farm.
            </Caption>
          </Appear>
        )}

        {!study && !busy && !err && (
          <Empty
            icon="bulb"
            title="Nothing studied yet"
            body="Describe a problem in your own words — a cost you want to cut, a pest you cannot beat, something you want to make yourself."
          />
        )}
      </Screen>

      <IdeaSheet
        idea={open}
        comparison={open ? study?.compare?.[open.name] : null}
        onClose={() => setOpen(null)}
        onAsk={() => { setOpen(null); go('ask'); }}
      />
    </>
  );
}

// The schemes finder lives in the nav bar on every top-level screen.
export function SchemesButton({ go }) {
  const c = useTheme();
  return (
    <Press
      onPress={() => { feedback.tap(); go('schemes'); }}
      hitSlop={10}
      style={{ padding: sp.sm }}
      accessibilityRole="button"
      accessibilityLabel="Government schemes, loans and subsidies"
    >
      <Icon name="doc" size={21} color={c.tint} />
    </Press>
  );
}

function IdeaCard({ idea, rank, onOpen }) {
  const c = useTheme();
  const st = STATUS[idea.status] || STATUS.emerging;
  return (
    <Press
      onPress={onOpen}
      scaleTo={0.99}
      style={[{ backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg }, lift(c, 0.6)]}
      accessibilityRole="button"
    >
      <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
        <View
          style={{
            width: 30, height: 30, borderRadius: 15, marginRight: sp.md,
            backgroundColor: c.fill, alignItems: 'center', justifyContent: 'center',
          }}
        >
          <Text variant="footnote" color={c.mute} style={{ fontWeight: '700' }}>{rank}</Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text variant="headline" numberOfLines={2}>{idea.name}</Text>
          {!!idea.what && (
            <Text variant="subhead" color={c.mute} style={{ marginTop: 2 }} numberOfLines={2}>{idea.what}</Text>
          )}
        </View>
        <Icon name="chevron" size={16} color={c.faint} />
      </View>

      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: sp.md }}>
        <Badge label={st.label} tone={c[st.tone]} icon={idea.status === 'experimental' ? 'alert' : 'check'} />
      </View>

      {/* Cost and time come back as prose, so they are a quiet clamped line here
          and shown in full inside the sheet. */}
      {(!!idea.cost || !!idea.time) && (
        <Text variant="footnote" color={c.mute} style={{ marginTop: sp.sm }} numberOfLines={1}>
          {[idea.cost, idea.time].filter(Boolean).join(' · ')}
        </Text>
      )}
    </Press>
  );
}

function IdeaSheet({ idea, comparison, onClose, onAsk }) {
  const c = useTheme();
  if (!idea) return null;
  const st = STATUS[idea.status] || STATUS.emerging;

  return (
    <Sheet visible={!!idea} onClose={onClose} title={idea.name}>
      <View style={{ paddingBottom: sp.lg }}>
        <View style={{ paddingHorizontal: sp.lg }}>
          <Badge label={st.label} tone={c[st.tone]} icon={idea.status === 'experimental' ? 'alert' : 'check'} />
          <Text variant="footnote" color={c.mute} style={{ marginTop: sp.sm }}>{st.hint}</Text>
        </View>

        {!!idea.why && (
          <>
            <SectionTitle>Why it would work</SectionTitle>
            <Group><Row align="top"><Text variant="callout">{idea.why}</Text></Row></Group>
          </>
        )}

        {!!(idea.how || []).length && (
          <>
            <SectionTitle>How to do it</SectionTitle>
            <Group>
              {idea.how.map((step, i) => (
                <Row key={i} align="top">
                  <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
                    <View
                      style={{
                        width: 22, height: 22, borderRadius: 11, marginRight: sp.md,
                        borderWidth: 1.5, borderColor: c.faint,
                        alignItems: 'center', justifyContent: 'center',
                      }}
                    >
                      <Text variant="caption" color={c.mute}>{i + 1}</Text>
                    </View>
                    <Text variant="callout" style={{ flex: 1 }}>{step}</Text>
                  </View>
                </Row>
              ))}
            </Group>
          </>
        )}

        {!!idea.trial && (
          <>
            <SectionTitle>Test it small first</SectionTitle>
            <View
              style={{
                marginHorizontal: sp.lg, padding: sp.lg,
                backgroundColor: c.tintSoft, borderRadius: radius.lg,
              }}
            >
              <Text variant="callout">{idea.trial}</Text>
            </View>
          </>
        )}

        <SectionTitle>Honest picture</SectionTitle>
        <Group>
          <Fact label="What is actually known" value={idea.evidence} icon="doc" />
          <Fact label="Roughly what it takes" value={idea.cost} icon="money" />
          <Fact label="Before you see a result" value={idea.time} icon="check" />
        </Group>

        {!!(idea.risks || []).length && (
          <>
            <SectionTitle>Risks</SectionTitle>
            <Group>
              {idea.risks.map((r, i) => (
                <Row key={i} align="top">
                  <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
                    <View style={{ width: 24, paddingTop: 3 }}>
                      <Icon name="alert" size={14} color={c.bad} />
                    </View>
                    <Text variant="callout" style={{ flex: 1 }}>{r}</Text>
                  </View>
                </Row>
              ))}
            </Group>
          </>
        )}

        <Comparison data={comparison} />

        <Button
          title="Ask about this idea"
          kind="secondary"
          icon="chat"
          onPress={onAsk}
          style={{ marginHorizontal: sp.lg, marginTop: sp.xl }}
        />
      </View>
    </Sheet>
  );
}

// What already exists that does the same job. Loads in the background when the
// sheet opens, so the farmer can read the idea while this arrives.
function Comparison({ data }) {
  const c = useTheme();

  if (!data) {
    return (
      <>
        <SectionTitle>What already exists</SectionTitle>
        <View
          style={{
            marginHorizontal: sp.lg, padding: sp.lg,
            backgroundColor: c.card, borderRadius: radius.lg,
          }}
        >
          <Text variant="subhead" color={c.mute}>
            Looking up what you could buy or already do instead…
          </Text>
        </View>
      </>
    );
  }

  if (data.error) {
    return (
      <>
        <SectionTitle>What already exists</SectionTitle>
        <View
          style={{
            marginHorizontal: sp.lg, padding: sp.lg,
            backgroundColor: c.card, borderRadius: radius.lg,
          }}
        >
          <Text variant="subhead" color={c.mute}>{data.error}</Text>
        </View>
      </>
    );
  }

  const options = data.options || [];

  return (
    <>
      <SectionTitle>Compared with what already exists</SectionTitle>

      {/* An overall score first — the sum of the four measures, so the chart answers
          "which is best overall" before the detail explains why. */}
      <View style={{ marginHorizontal: sp.lg, marginBottom: sp.lg }}>
        <Bars
          data={options.map((o) => {
            const total =
              (SCORE.cost[String(o.cost || '').toLowerCase()] || 0) +
              (SCORE.effort[String(o.effort || '').toLowerCase()] || 0) +
              (SCORE.speed[String(o.speed || '').toLowerCase()] || 0) +
              (SCORE.evidence[String(o.evidence || '').toLowerCase()] || 0);
            return {
              label: o.name,
              value: total,
              display: total + '/12',
              highlight: !!o.is_yours,
            };
          })}
        />
        <Text variant="caption" color={c.mute} style={{ marginTop: sp.sm }}>
          Cheaper, easier, faster and better evidenced all score higher. Your own idea is in green.
        </Text>
      </View>

      {/* Then each option as a row of four meters. */}
      <View style={{ marginHorizontal: sp.lg, gap: sp.sm }}>
        {options.map((o, i) => (
          <View
            key={o.name + i}
            style={{
              backgroundColor: o.is_yours ? c.tintSoft : c.card,
              borderRadius: radius.lg, padding: sp.lg,
            }}
          >
            <View style={{ flexDirection: 'row', alignItems: 'center' }}>
              <Text variant="headline" style={{ flex: 1 }} numberOfLines={2}>{o.name}</Text>
              {o.is_yours && <Badge label="Your idea" tone={c.tint} icon="bulb" />}
            </View>
            {!!o.what && (
              <Text variant="footnote" color={c.mute} style={{ marginTop: 2 }} numberOfLines={2}>{o.what}</Text>
            )}

            <View style={{ flexDirection: 'row', marginTop: sp.md, gap: sp.sm }}>
              <Measure label="Cost" word={o.cost} kind="cost" />
              <Measure label="Effort" word={o.effort} kind="effort" />
              <Measure label="Speed" word={o.speed} kind="speed" />
              <Measure label="Evidence" word={o.evidence} kind="evidence" />
            </View>

            {!!o.notes && (
              <Text variant="footnote" color={c.ink2} style={{ marginTop: sp.md }}>{o.notes}</Text>
            )}
            {!!o.where && (
              <Text variant="caption" color={c.mute} style={{ marginTop: sp.xs }}>{o.where}</Text>
            )}
          </View>
        ))}
      </View>

      {!!data.verdict && (
        <>
          <SectionTitle>What to try first</SectionTitle>
          <View
            style={{
              marginHorizontal: sp.lg, padding: sp.lg,
              backgroundColor: c.card, borderRadius: radius.lg,
              flexDirection: 'row', alignItems: 'flex-start',
            }}
          >
            <Icon name="check" size={18} color={c.tint} />
            <Text variant="callout" style={{ flex: 1, marginLeft: sp.md }}>{data.verdict}</Text>
          </View>
        </>
      )}

      {!!data.note && <Caption>{data.note}</Caption>}
    </>
  );
}

function Measure({ label, word, kind }) {
  const c = useTheme();
  const score = SCORE[kind]?.[String(word || '').toLowerCase()] || 0;
  return (
    <View style={{ flex: 1 }}>
      <Text variant="caption" color={c.mute}>{label}</Text>
      <View style={{ flexDirection: 'row', gap: 2, marginTop: 4 }}>
        {[1, 2, 3].map((n) => (
          <View
            key={n}
            style={{
              flex: 1, height: 4, borderRadius: 2,
              backgroundColor: n <= score ? c.tint : c.fill,
            }}
          />
        ))}
      </View>
      <Text variant="caption" color={c.ink2} style={{ marginTop: 3 }} numberOfLines={1}>
        {word || '—'}
      </Text>
    </View>
  );
}

function Fact({ label, value, icon }) {
  const c = useTheme();
  if (!value) return null;
  return (
    <Row align="top" icon={icon} iconBg={c.tint}>
      <Text variant="footnote" color={c.mute}>{label}</Text>
      <Text variant="callout" style={{ marginTop: 1 }}>{value}</Text>
    </Row>
  );
}
