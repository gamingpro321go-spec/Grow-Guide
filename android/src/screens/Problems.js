// What can go wrong, and what to do about it. Organic fixes are shown first and
// chemical ones are deliberately behind a line of text telling you to confirm the dose.
import { useMemo, useState } from 'react';
import { View } from 'react-native';
import {
  Appear, Badge, Button, Empty, Icon, Press, Screen, Segmented, Text,
  radius, sp, useTheme,
} from '../ui/kit';
import { domainOf } from '../domains';

const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'pest', label: 'Pests' },
  { value: 'disease', label: 'Disease' },
  { value: 'deficiency', label: 'Deficiency' },
];

const DISEASE_KINDS = ['fungal', 'bacterial', 'viral'];
// Animals get parasites where crops get pests; both belong on the same filter.
const PEST_KINDS = ['pest', 'parasite'];

const ANIMAL_FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'disease', label: 'Disease' },
  { value: 'pest', label: 'Parasites' },
  { value: 'deficiency', label: 'Deficiency' },
];

export function Problems({ guide, go, domain }) {
  const c = useTheme();
  const d = domainOf(domain);
  const isAnimal = domain === 'livestock';
  const all = useMemo(() => guide.problems || [], [guide]);
  const [filter, setFilter] = useState('all');
  // Keyed on the crop in App, so a new guide remounts this with the filter cleared.
  const [open, setOpen] = useState(0);

  const list = useMemo(() => {
    if (filter === 'all') return all;
    if (filter === 'disease') return all.filter((p) => DISEASE_KINDS.includes(p.kind));
    if (filter === 'deficiency') return all.filter((p) => p.kind === 'deficiency' || p.kind === 'disorder');
    if (filter === 'pest') return all.filter((p) => PEST_KINDS.includes(p.kind));
    return all.filter((p) => p.kind === filter);
  }, [all, filter]);

  if (!all.length) {
    return (
      <Screen title={d.problemsTitle} subtitle={guide.plant}>
        <Empty
          icon="alert"
          title="Nothing listed yet"
          body={`Search ${isAnimal ? "an animal" : "a crop"} on the home screen to see the problems it is prone to.`}
          action={<Button title={d.searchTitle} icon="search" onPress={() => go('home')} full={false} />}
        />
      </Screen>
    );
  }

  return (
    <Screen title={d.problemsTitle} subtitle={guide.plant}>
      <View style={{ paddingHorizontal: sp.lg, paddingTop: sp.md }}>
        <Segmented options={isAnimal ? ANIMAL_FILTERS : FILTERS} value={filter} onChange={(v) => { setFilter(v); setOpen(0); }} />
      </View>

      {list.length === 0 ? (
        <Text variant="callout" color={c.mute} center style={{ padding: sp.huge }}>
          Nothing of this kind listed for {guide.plant}.
        </Text>
      ) : (
        <Appear key={filter}>
          <View style={{ marginHorizontal: sp.lg, marginTop: sp.lg, gap: sp.md }}>
            {list.map((p, i) => (
              <Card
                key={p.name + i}
                p={p}
                isAnimal={isAnimal}
                open={open === i}
                onToggle={() => setOpen(open === i ? -1 : i)}
              />
            ))}
          </View>
          <Text variant="footnote" color={c.mute} style={{ margin: sp.lg, marginTop: sp.xl }}>
            {isAnimal
              ? 'Tap any illness to see the signs and what to do. Never dose an animal yourself — a registered vet must prescribe and dose any medicine, and an animal that is not improving needs a vet now.'
              : 'Tap any problem to see the signs and the treatment. Start with the organic option — it is cheaper, safer around your family, and it keeps your soil alive.'}
          </Text>
        </Appear>
      )}
    </Screen>
  );
}

// A disclosure card: name and kind always visible, detail on tap. Collapsed by
// default so a grower can scan eight problems in one screen and open only theirs.
function Card({ p, isAnimal, open, onToggle }) {
  const c = useTheme();
  const tone = DISEASE_KINDS.includes(p.kind) ? c.bad : PEST_KINDS.includes(p.kind) ? c.sun : c.tint;

  return (
    <View style={{ backgroundColor: c.card, borderRadius: radius.lg, overflow: 'hidden' }}>
      <Press onPress={onToggle} scaleTo={0.99} accessibilityRole="button" accessibilityState={{ expanded: open }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', padding: sp.lg }}>
          <View
            style={{
              width: 36, height: 36, borderRadius: 18, marginRight: sp.md,
              backgroundColor: c.mode === 'dark' ? c.fill : tone + '1A',
              alignItems: 'center', justifyContent: 'center',
            }}
          >
            <Icon name="alert" size={19} color={tone} />
          </View>
          <View style={{ flex: 1 }}>
            <Text variant="headline">{p.name}</Text>
            {!!p.stage && (
              <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }}>{p.stage}</Text>
            )}
          </View>
          {!!p.kind && <Badge label={p.kind} tone={tone} />}
          <View style={{ marginLeft: sp.sm }}>
            <Icon name={open ? 'chevronDown' : 'chevron'} size={16} color={c.faint} />
          </View>
        </View>
      </Press>

      {open && (
        <Appear style={{ paddingHorizontal: sp.lg, paddingBottom: sp.lg }}>
          <Detail label="What you will see" value={p.signs} tone={c.mute} />
          <Detail
            label={isAnimal ? "Prevention and first aid — start here" : "Organic treatment — try this first"}
            value={p.organic}
            tone={c.tint}
            highlight
          />
          <Detail
            label={isAnimal ? "If it does not improve" : "If organic does not work"}
            value={p.chemical}
            tone={c.sun}
          />
          <Detail label="How to prevent it next time" value={p.prevent} tone={c.mute} />
        </Appear>
      )}
    </View>
  );
}

function Detail({ label, value, tone, highlight }) {
  const c = useTheme();
  if (!value) return null;
  return (
    <View
      style={{
        marginTop: sp.md,
        padding: highlight ? sp.md : 0,
        backgroundColor: highlight ? c.tintSoft : 'transparent',
        borderRadius: highlight ? radius.md : 0,
      }}
    >
      <Text variant="caption" color={highlight ? c.tint : tone} style={{ fontWeight: '600' }}>
        {label}
      </Text>
      <Text variant="callout" style={{ marginTop: 3 }}>{value}</Text>
    </View>
  );
}
