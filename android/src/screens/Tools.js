// Calculators. No API call, no signal needed, no credit spent — which is the whole
// point: these are the parts of the app a farmer can use standing in a field with
// one bar of signal and no money on the account.
import { useMemo, useState } from 'react';
import { View } from 'react-native';
import {
  Appear, Button, Caption, Chip, Field, Group, Icon, Press, Row,
  SectionTitle, Screen, Sheet, Text, lift, radius, sp, useTheme,
} from '../ui/kit';
import { toolsFor } from '../tools';
import { domainOf } from '../domains';
import { feedback } from '../feedback';

export function Tools({ domain, onBack }) {
  const c = useTheme();
  const d = domainOf(domain);
  const list = toolsFor(domain);
  const [open, setOpen] = useState(null);

  return (
    <>
      <Screen title="Calculators" subtitle={`For your ${d.label.toLowerCase()}`} onBack={onBack}>
        <Appear>
          <Caption style={{ marginTop: sp.sm }}>
            These work offline and cost nothing to use. Figures are standard extension rules of
            thumb — each result says where it is an estimate.
          </Caption>

          <View style={{ marginHorizontal: sp.lg, marginTop: sp.lg, gap: sp.md }}>
            {list.map((t) => (
              <Press
                key={t.key}
                onPress={() => { feedback.tap(); setOpen(t); }}
                scaleTo={0.99}
                style={[
                  {
                    backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg,
                    flexDirection: 'row', alignItems: 'center',
                  },
                  lift(c, 0.6),
                ]}
                accessibilityRole="button"
              >
                <View
                  style={{
                    width: 38, height: 38, borderRadius: 10, marginRight: sp.md,
                    backgroundColor: c.tintSoft, alignItems: 'center', justifyContent: 'center',
                  }}
                >
                  <Icon name={t.icon} size={20} color={c.tint} />
                </View>
                <View style={{ flex: 1 }}>
                  <Text variant="headline">{t.title}</Text>
                  <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }}>{t.what}</Text>
                </View>
                <Icon name="chevron" size={16} color={c.faint} />
              </Press>
            ))}
          </View>

          <Caption style={{ marginTop: sp.xl }}>
            There is deliberately no medicine or chemical dose calculator here. Getting that wrong
            harms animals and people — the right dose comes from a veterinarian, the product label
            or your agriculture officer.
          </Caption>
        </Appear>
      </Screen>

      <ToolSheet tool={open} onClose={() => setOpen(null)} />
    </>
  );
}

function ToolSheet({ tool, onClose }) {
  const c = useTheme();
  // Hooks must run on every render, so the sheet is always mounted and the tool is
  // read defensively rather than returning early above them.
  const [values, setValues] = useState({});

  // Stable identity, so the two memos below do not recompute on every render.
  const active = useMemo(() => tool || { key: '_', inputs: [], run: () => ({ rows: [] }) }, [tool]);
  const vals = useMemo(() => {
    const base = {};
    active.inputs.forEach((i) => { base[i.key] = i.value; });
    return { ...base, ...(values[active.key] || {}) };
  }, [active, values]);

  const result = useMemo(() => {
    try {
      return active.run(vals) || { rows: [] };
    } catch {
      return { rows: [], note: 'Check the numbers you entered.' };
    }
  }, [active, vals]);

  const set = (k, v) =>
    setValues((prev) => ({ ...prev, [active.key]: { ...(prev[active.key] || {}), [k]: v } }));

  return (
    <Sheet visible={!!tool} onClose={onClose} title={tool?.title || ''}>
      <View style={{ paddingBottom: sp.lg }}>
        <Text variant="subhead" color={c.mute} style={{ paddingHorizontal: sp.lg }}>
          {tool?.what}
        </Text>

        <View style={{ paddingHorizontal: sp.lg, marginTop: sp.lg }}>
          {active.inputs.map((i) => (
            <Input key={i.key} spec={i} value={vals[i.key]} onChange={(v) => set(i.key, v)} />
          ))}
        </View>

        {/* The answer updates as you type — no "calculate" button to press. */}
        <SectionTitle>Result</SectionTitle>
        {result.rows.length === 0 ? (
          <View style={{ marginHorizontal: sp.lg, padding: sp.lg, backgroundColor: c.card, borderRadius: radius.lg }}>
            <Text variant="callout" color={c.mute}>{result.note || 'Fill in the values above.'}</Text>
          </View>
        ) : (
          <Group>
            {result.rows.map(([label, value], i) => (
              <Row key={label + i}>
                <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                  <Text variant="callout" style={{ flex: 1 }}>{label}</Text>
                  <Text
                    variant={i === 0 ? 'title3' : 'headline'}
                    color={i === 0 ? c.tint : c.ink}
                    numberOfLines={1}
                  >
                    {value}
                  </Text>
                </View>
              </Row>
            ))}
          </Group>
        )}

        {!!result.note && result.rows.length > 0 && <Caption>{result.note}</Caption>}

        <Button
          title="Reset"
          kind="secondary"
          onPress={() => setValues((prev) => ({ ...prev, [active.key]: {} }))}
          style={{ marginHorizontal: sp.lg, marginTop: sp.xl }}
        />
      </View>
    </Sheet>
  );
}

function Input({ spec, value, onChange }) {
  const c = useTheme();

  if (spec.type === 'pick') {
    return (
      <View style={{ marginBottom: sp.lg }}>
        <Text variant="footnote" color={c.mute} style={{ marginBottom: 6, marginLeft: sp.xs }}>
          {spec.label}
        </Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
          {spec.options.map((o) => (
            <Chip key={o} label={o} selected={value === o} onPress={() => onChange(o)} />
          ))}
        </View>
      </View>
    );
  }

  if (spec.type === 'toggle') {
    return (
      <View style={{ marginBottom: sp.lg }}>
        <Text variant="footnote" color={c.mute} style={{ marginBottom: 6, marginLeft: sp.xs }}>
          {spec.label}
        </Text>
        <View style={{ flexDirection: 'row', gap: sp.sm }}>
          <Chip label="Yes" selected={value === 'yes'} onPress={() => onChange('yes')} />
          <Chip label="No" selected={value !== 'yes'} onPress={() => onChange('no')} />
        </View>
      </View>
    );
  }

  if (spec.type === 'date') {
    return (
      <Field
        label={spec.label + ' (day/month/year)'}
        value={value}
        onChangeText={onChange}
        placeholder="2026-04-15"
        keyboardType="numbers-and-punctuation"
        style={{ marginBottom: sp.lg }}
        hint="Type as 2026-04-15"
      />
    );
  }

  return (
    <Field
      label={spec.label}
      value={String(value ?? '')}
      onChangeText={(v) => onChange(v.replace(/[^0-9.]/g, ''))}
      keyboardType="decimal-pad"
      style={{ marginBottom: sp.lg }}
      hint={spec.unit}
    />
  );
}
