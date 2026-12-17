// The growth timeline. Pick a stage, see exactly what the crop needs during it.
import { useState } from 'react';
import { ScrollView, View } from 'react-native';
import {
  Appear, Badge, Button, Empty, Group, Icon, Meter, Press, Row,
  SectionTitle, Screen, Text, radius, sp, useTheme,
} from '../ui/kit';
import { ELEMENTS } from '../prompts';
import { domainOf } from '../domains';
import { feedback } from '../feedback';

export function Stages({ guide, go, domain }) {
  const c = useTheme();
  const d = domainOf(domain);
  const isAnimal = domain === 'livestock';
  const stages = guide.stages || [];
  // App keys this screen on the crop, so a new guide remounts it and the
  // timeline starts at stage one again without an effect to reset it.
  const [ix, setIx] = useState(0);

  const st = stages[ix];
  const minerals = [...(st?.minerals || [])].sort((a, b) => (b.level || 0) - (a.level || 0));

  if (!stages.length) {
    return (
      <Screen title={d.stagesTitle} subtitle={guide.plant}>
        <Empty
          icon="stages"
          title="No stages yet"
          body={`Search ${isAnimal ? "an animal" : "a crop"} on the home screen and its full timeline will appear here.`}
          action={<Button title={d.searchTitle} icon="search" onPress={() => go('home')} full={false} />}
        />
      </Screen>
    );
  }

  return (
    <Screen title={d.stagesTitle} subtitle={guide.plant}>
      {/* The timeline. Cards rather than plain pills, because age is as important
          as the stage name and needs a second line. */}
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={{ paddingHorizontal: sp.lg, gap: sp.sm, paddingTop: sp.md, paddingBottom: sp.xs }}
      >
        {stages.map((x, i) => {
          const on = i === ix;
          return (
            <Press
              key={i}
              onPress={() => setIx(i)}
              scaleTo={0.97}
              style={{
                minWidth: 150, padding: sp.md, borderRadius: radius.md,
                backgroundColor: on ? c.tint : c.card,
              }}
              accessibilityRole="button"
              accessibilityState={{ selected: on }}
            >
              <Text variant="caption" color={on ? c.onTint : c.mute}>
                Stage {i + 1} of {stages.length}
              </Text>
              <Text variant="headline" color={on ? c.onTint : c.ink} style={{ marginTop: 3 }} numberOfLines={1}>
                {x.name}
              </Text>
              <Text variant="footnote" color={on ? c.onTint : c.mute} style={{ marginTop: 1, opacity: on ? 0.85 : 1 }}>
                {x.age}
              </Text>
            </Press>
          );
        })}
      </ScrollView>

      {/* Where this stage sits in the whole cycle. The cards above scroll away, so
          this keeps the shape of the full timeline on screen. */}
      <View style={{ flexDirection: 'row', gap: 3, marginHorizontal: sp.lg, marginTop: sp.lg }}>
        {stages.map((x, i) => (
          <Press
            key={i}
            onPress={() => { feedback.select(); setIx(i); }}
            dim={false}
            style={{ flex: 1 }}
            accessibilityRole="button"
            accessibilityLabel={`Stage ${i + 1}, ${x.name}`}
          >
            <View
              style={{
                height: 6, borderRadius: 3,
                backgroundColor: i <= ix ? c.tint : c.fill,
              }}
            />
          </Press>
        ))}
      </View>
      <Text variant="caption" color={c.mute} style={{ marginHorizontal: sp.lg, marginTop: 6 }}>
        Stage {ix + 1} of {stages.length}{st?.age ? ' · ' + st.age : ''}
      </Text>

      <Appear key={ix}>
        {!!st.goal && (
          <View style={{ paddingHorizontal: sp.lg, paddingTop: sp.xl }}>
            <Text variant="footnote" color={c.mute}>Goal of this stage</Text>
            <Text variant="title3" style={{ marginTop: 2 }}>{st.goal}</Text>
          </View>
        )}

        {/* Water first — it is the thing a grower acts on most often. */}
        {!!st.water && (
          <>
            <SectionTitle>Water</SectionTitle>
            <Group>
              <Row align="top" icon="drop">
                <Text variant="callout">{st.water}</Text>
              </Row>
            </Group>
          </>
        )}

        {minerals.length > 0 && (
          <>
            <SectionTitle>{d.feedTitle}</SectionTitle>
            <View style={{ marginHorizontal: sp.lg, gap: sp.md }}>
              {minerals.map((m, i) => <Mineral key={i} m={m} isAnimal={isAnimal} />)}
            </View>
          </>
        )}

        {!!(st.care || []).length && (
          <>
            <SectionTitle>Care tasks this stage</SectionTitle>
            <Group>
              {st.care.map((x, i) => (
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
                    <Text variant="callout" style={{ flex: 1 }}>{x}</Text>
                  </View>
                </Row>
              ))}
            </Group>
          </>
        )}

        {/* Moving between stages without scrolling back to the top. */}
        <View style={{ flexDirection: 'row', gap: sp.md, paddingHorizontal: sp.lg, marginTop: sp.xxl }}>
          <Button
            title="Previous"
            kind="secondary"
            onPress={() => setIx(ix - 1)}
            disabled={ix === 0}
            style={{ flex: 1 }}
          />
          <Button
            title="Next stage"
            kind="secondary"
            onPress={() => setIx(ix + 1)}
            disabled={ix >= stages.length - 1}
            style={{ flex: 1 }}
          />
        </View>
      </Appear>
    </Screen>
  );
}

// One mineral: how much it matters, why, and — the part growers actually use —
// which organic sources and which plants can supply it.
function Mineral({ m, isAnimal }) {
  const c = useTheme();
  const level = Math.max(1, Math.min(5, +m.level || 1));
  const critical = level >= 5;

  return (
    <View style={{ backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg }}>
      <View style={{ flexDirection: 'row', alignItems: 'center' }}>
        <View
          style={{
            width: 38, height: 38, borderRadius: radius.sm,
            backgroundColor: critical ? c.tint : c.fill,
            alignItems: 'center', justifyContent: 'center', marginRight: sp.md,
          }}
        >
          <Text
            variant={String(m.el || '').length > 2 ? 'caption' : 'subhead'}
            color={critical ? c.onTint : c.ink}
            style={{ fontWeight: '700' }}
            numberOfLines={1}
          >
            {m.el}
          </Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text variant="headline" numberOfLines={1}>{ELEMENTS[m.el] || m.el}</Text>
          <View style={{ marginTop: 6 }}>
            <Meter level={level} />
          </View>
        </View>
        {critical && <View style={{ marginLeft: sp.sm }}><Badge label="Critical" tone={c.tint} /></View>}
      </View>

      {!!m.why && <Text variant="callout" color={c.mute} style={{ marginTop: sp.md }}>{m.why}</Text>}

      {!!m.organic && (
        <Source label={isAnimal ? "Farm feed source" : "Organic source"} value={m.organic} icon="leaf" tone={c.sun} />
      )}
      {!!m.plants && (
        <Source label={isAnimal ? "Fodder you can grow" : "Plants that supply it"} value={m.plants} icon="leaf" tone={c.tint} />
      )}
    </View>
  );
}

function Source({ label, value, icon, tone }) {
  const c = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'flex-start', marginTop: sp.md }}>
      <View style={{ width: 26, paddingTop: 2 }}>
        <Icon name={icon} size={16} color={tone} />
      </View>
      <View style={{ flex: 1 }}>
        <Text variant="caption" color={c.mute}>{label}</Text>
        <Text variant="subhead" style={{ marginTop: 1 }}>{value}</Text>
      </View>
    </View>
  );
}
