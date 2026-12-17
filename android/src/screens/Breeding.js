// Everything about keeping an animal that is not day-to-day feeding: breeding,
// young, housing, exercise, the vaccination schedule and what it earns.
//
// Vaccination is the part worth being careful with. Schedules differ by state and
// by what is going round that season, so the list is presented as something to take
// to a vet and confirm, never as an instruction to follow unsupervised.
import { View } from 'react-native';
import {
  Appear, Badge, Button, Caption, Empty, Group, Icon, Row,
  SectionTitle, Screen, Text, lift, radius, sp, useTheme,
} from '../ui/kit';
import { GESTATION } from '../tools';

export function Breeding({ guide, go, onBack }) {
  const c = useTheme();
  const L = guide.livestock || {};
  const b = L.breeding || {};
  const house = L.housing || {};
  const ex = L.exercise || {};
  const vac = L.vaccination || [];
  const eco = L.economics || {};

  const nothing = !b.gestation && !b.maturity && !house.space && !vac.length && !eco.feed_cost;

  if (nothing) {
    return (
      <Screen title="Breeding and care" subtitle={guide.plant} onBack={onBack}>
        <Empty
          icon="livestock"
          title="No breeding details yet"
          body={
            guide.plant
              ? `This guide for ${guide.plant} was written before breeding details were added. Search it again from the home screen to get them.`
              : 'Search an animal on the home screen first.'
          }
          action={<Button title="Go to home" icon="search" onPress={() => go('home')} full={false} />}
        />
      </Screen>
    );
  }

  return (
    <Screen title="Breeding and care" subtitle={guide.plant} onBack={onBack}>
      <Appear>
        {/* The four numbers a keeper actually plans around. */}
        {(b.gestation || b.litter || b.maturity || b.interval) && (
          <View
            style={[
              {
                marginHorizontal: sp.lg, marginTop: sp.md,
                backgroundColor: c.card, borderRadius: radius.xl, padding: sp.xl,
              },
              lift(c, 0.8),
            ]}
          >
            <Text variant="caption" color={c.mute}>Breeding at a glance</Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginTop: sp.md }}>
              <Big label="Gestation" value={b.gestation} />
              <Big label="Young per birth" value={b.litter} />
              <Big label="Ready to breed" value={b.first_breeding || b.maturity} />
              <Big label="Next breeding" value={b.interval} />
            </View>
          </View>
        )}

        {(b.cycle || b.heat_signs || b.method) && (
          <>
            <SectionTitle>Heat and mating</SectionTitle>
            <Group>
              <Detail label="Cycle" value={b.cycle} icon="check" />
              <Detail label="Signs she is in heat" value={b.heat_signs} icon="alert" iconBg={c.sun} />
              <Detail label="How she is bred" value={b.method} icon="livestock" />
            </Group>
          </>
        )}

        {!!(b.tips || []).length && (
          <>
            <SectionTitle>Getting it right</SectionTitle>
            <Group>
              {b.tips.map((t, i) => (
                <Row key={i} align="top">
                  <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
                    <View style={{ width: 24, paddingTop: 3 }}>
                      <Icon name="check" size={13} color={c.tint} />
                    </View>
                    <Text variant="callout" style={{ flex: 1 }}>{t}</Text>
                  </View>
                </Row>
              ))}
            </Group>
          </>
        )}

        {vac.length > 0 && (
          <>
            <SectionTitle>Vaccination schedule</SectionTitle>
            {/* A timeline rather than a table: the age is the thing you scan for. */}
            <View style={{ marginHorizontal: sp.lg }}>
              {vac.map((v, i) => (
                <View key={i} style={{ flexDirection: 'row' }}>
                  <View style={{ width: 26, alignItems: 'center' }}>
                    <View
                      style={{
                        width: 11, height: 11, borderRadius: 6, marginTop: 6,
                        backgroundColor: c.tint,
                      }}
                    />
                    {i < vac.length - 1 && (
                      <View style={{ flex: 1, width: 2, backgroundColor: c.line, marginVertical: 2 }} />
                    )}
                  </View>
                  <View style={{ flex: 1, paddingBottom: sp.lg, paddingLeft: sp.sm }}>
                    <Text variant="footnote" color={c.tint} style={{ fontWeight: '600' }}>{v.age}</Text>
                    <Text variant="headline" style={{ marginTop: 1 }}>{v.vaccine}</Text>
                    {!!v.protects && (
                      <Text variant="subhead" color={c.mute} style={{ marginTop: 1 }}>
                        Protects against {v.protects}
                      </Text>
                    )}
                    {!!v.note && (
                      <Text variant="footnote" color={c.ink2} style={{ marginTop: 3 }}>{v.note}</Text>
                    )}
                  </View>
                </View>
              ))}
            </View>
            <Caption>
              Schedules change by state and by what is going round that season. Take this to your
              veterinary hospital and have them confirm it — never buy and give a vaccine on your own.
            </Caption>
          </>
        )}

        {(house.space || house.floor || house.shelter || house.bedding) && (
          <>
            <SectionTitle>Housing</SectionTitle>
            <Group>
              <Detail label="Space per animal" value={house.space} icon="pin" />
              <Detail label="Floor and drainage" value={house.floor} icon="drop" />
              <Detail label="Shelter and air" value={house.shelter} icon="sun" />
              <Detail label="Bedding" value={house.bedding} icon="leaf" />
            </Group>
            <Button
              title="Work out shed size"
              kind="secondary"
              icon="compare"
              onPress={() => go('tools')}
              style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
            />
          </>
        )}

        {(ex.walking || ex.grazing) && (
          <>
            <SectionTitle>Exercise and grazing</SectionTitle>
            <Group>
              <Detail label="Walking" value={ex.walking} icon="livestock" />
              <Detail label="Grazing or run" value={ex.grazing} icon="leaf" />
              <Detail label="Why it matters" value={ex.note} icon="check" />
            </Group>
          </>
        )}

        {(eco.feed_cost || eco.income || eco.yield) && (
          <>
            <SectionTitle>What it costs and earns</SectionTitle>
            <Group>
              <Detail label="Feed cost" value={eco.feed_cost} icon="money" iconBg={c.sun} />
              <Detail label="What it produces" value={eco.yield} icon="check" />
              <Detail label="What that is worth" value={eco.income} icon="money" />
              <Detail label="Pays for itself in" value={eco.payback} icon="compare" />
            </Group>
            <Button
              title="Run the numbers for your herd"
              kind="secondary"
              icon="money"
              onPress={() => go('tools')}
              style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
            />
            <Caption>
              Prices move constantly and these are indicative. Use the calculators with your own
              feed price and milk or egg rate to get a figure you can trust.
            </Caption>
          </>
        )}

        {/* Known gestation lengths, independent of whatever the model returned. */}
        <SectionTitle>Standard gestation lengths</SectionTitle>
        <Group>
          {GESTATION.slice(0, 7).map((g) => (
            <Row key={g.animal} label={g.animal} value={g.days + ' days'} />
          ))}
        </Group>
        <View style={{ flexDirection: 'row', marginHorizontal: sp.lg, marginTop: sp.sm }}>
          <Badge label="Fixed in the app, not generated" tone={c.mute} icon="check" />
        </View>
        <Button
          title="Calculate a due date"
          icon="check"
          onPress={() => go('tools')}
          style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
        />
      </Appear>
    </Screen>
  );
}

function Big({ label, value }) {
  const c = useTheme();
  if (!value) return null;
  return (
    <View style={{ width: '50%', paddingRight: sp.md, marginBottom: sp.lg }}>
      <Text variant="caption" color={c.mute}>{label}</Text>
      <Text variant="headline" style={{ marginTop: 2 }} numberOfLines={2}>{value}</Text>
    </View>
  );
}

function Detail({ label, value, icon, iconBg }) {
  const c = useTheme();
  if (!value) return null;
  return (
    <Row align="top" icon={icon} iconBg={iconBg || c.tint}>
      <Text variant="footnote" color={c.mute}>{label}</Text>
      <Text variant="callout" style={{ marginTop: 1 }}>{value}</Text>
    </Row>
  );
}
