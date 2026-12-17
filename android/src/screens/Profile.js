// Profile: the grower's identity card, their farm, and the way into Settings.
//
// The card at the top is deliberately the largest thing on the screen. This app is
// used by people whose work is rarely shown back to them with any pride — seeing
// their own name, land and crops presented properly is the point, not decoration.
import { useState } from 'react';
import { View } from 'react-native';
import {
  Appear, Button, Caption, Chip, Field, Group, Icon, Press, Row,
  SectionTitle, Screen, Segmented, Sheet, TagInput, Text, lift, radius, sp, useTheme,
} from '../ui/kit';
import { EXPERIENCE, IRRIGATION, LAND_UNITS, WATER, displayName, farmLine } from '../profile';
import { SOILS } from '../constants';

export function Profile({ profile, onSave, onReset, recent, guide, domain, go }) {
  const c = useTheme();
  const [sheet, setSheet] = useState(null); // 'farm' | 'crops' | null
  const [draft, setDraft] = useState(profile);

  // Seeding the draft at open time means a sheet always starts from what is saved,
  // and an abandoned edit never leaks into the next one.
  function open(which) {
    setDraft(profile);
    setSheet(which);
  }

  const years = EXPERIENCE.find((e) => e.value === profile.experience)?.label || '—';

  function commit() {
    onSave(draft);
    setSheet(null);
  }

  return (
    <>
      <Screen
        title="Profile"
        right={
          <Press onPress={() => go('settings')} hitSlop={10} style={{ padding: sp.sm }} accessibilityRole="button" accessibilityLabel="Settings">
            <Icon name="gear" size={21} color={c.tint} />
          </Press>
        }
      >
        <Appear>
          {/* Identity card */}
          <View
            style={[
              {
                marginHorizontal: sp.lg, marginTop: sp.md,
                backgroundColor: c.tint, borderRadius: radius.xl,
                padding: sp.xl,
              },
              lift(c, 1.2),
            ]}
          >
            <View style={{ flexDirection: 'row', alignItems: 'center' }}>
              <View
                style={{
                  width: 60, height: 60, borderRadius: 30,
                  backgroundColor: 'rgba(255,255,255,0.22)',
                  alignItems: 'center', justifyContent: 'center',
                }}
              >
                <Text variant="title2" color={c.onTint}>
                  {displayName(profile).trim().split(/\s+/).slice(0, 2).map((p) => p[0] || '').join('').toUpperCase()}
                </Text>
              </View>
              <View style={{ flex: 1, marginLeft: sp.lg }}>
                <Text variant="title2" color={c.onTint} numberOfLines={1}>{displayName(profile)}</Text>
                <Text variant="subhead" color={c.onTint} style={{ opacity: 0.85, marginTop: 2 }} numberOfLines={1}>
                  {farmLine(profile) || 'Add your village and land'}
                </Text>
              </View>
            </View>

            <View
              style={{
                flexDirection: 'row', marginTop: sp.xl, paddingTop: sp.lg,
                borderTopWidth: 1, borderTopColor: 'rgba(255,255,255,0.22)',
              }}
            >
              <Stat
                label={domain === 'livestock' ? 'Animals' : 'Crops'}
                value={((domain === 'livestock' ? profile.animals : profile.crops) || []).length || '—'}
              />
              <Stat label="Guides read" value={recent.length || '—'} />
              <Stat label="Experience" value={years} small />
            </View>
          </View>

          <Caption style={{ marginTop: sp.md }}>
            Everything here stays on this phone. Nothing about you is uploaded anywhere.
          </Caption>
        </Appear>

        <Appear delay={60}>
          <SectionTitle>Your farm</SectionTitle>
          <Group>
            <Row label="Name" value={profile.name || 'Not set'} onPress={() => open('farm')} />
            <Row label="Village" value={profile.village || 'Not set'} onPress={() => open('farm')} />
            <Row label="District" value={profile.district || 'Not set'} onPress={() => open('farm')} />
            <Row
              label="Land"
              value={profile.land ? `${profile.land} ${profile.landUnit}` : 'Not set'}
              onPress={() => open('farm')}
            />
            <Row label="Soil" value={profile.soil} onPress={() => open('farm')} />
            <Row label="Water" value={profile.water || 'Not sure'} onPress={() => open('farm')} />
            <Row label="Irrigation" value={profile.irrigation || 'Not sure'} onPress={() => open('farm')} />
          </Group>
          <Button
            title="Edit farm details"
            kind="secondary"
            icon="gear"
            onPress={() => open('farm')}
            style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
          />

          <SectionTitle>Crops you grow</SectionTitle>
          {(profile.crops || []).length === 0 ? (
            <Group>
              <Row label="No crops chosen yet" onPress={() => open('crops')} />
            </Group>
          ) : (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginHorizontal: sp.lg }}>
              {profile.crops.map((x) => (
                <Chip key={x} label={x} selected={x === guide.plant} onPress={() => { go('home'); }} />
              ))}
            </View>
          )}
          <Button
            title="Choose crops"
            kind="secondary"
            icon="plus"
            onPress={() => open('crops')}
            style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
          />

          <SectionTitle>Animals you keep</SectionTitle>
          {(profile.animals || []).length === 0 ? (
            <Group>
              <Row label="No animals chosen yet" onPress={() => open('animals')} />
            </Group>
          ) : (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginHorizontal: sp.lg }}>
              {profile.animals.map((x) => (
                <Chip key={x} label={x} selected={x === guide.plant} onPress={() => go('home')} />
              ))}
            </View>
          )}
          <Button
            title="Choose animals"
            kind="secondary"
            icon="plus"
            onPress={() => open('animals')}
            style={{ marginHorizontal: sp.lg, marginTop: sp.md }}
          />

          {recent.length > 0 && (
            <>
              <SectionTitle>Recently looked up</SectionTitle>
              <Group>
                {recent.map((x) => <Row key={x} label={x} icon="leaf" onPress={() => go('home')} />)}
              </Group>
            </>
          )}

          <SectionTitle>Account</SectionTitle>
          <Group>
            <Row
              label="Offline knowledge"
              hint="Search installed packs with no signal"
              icon="leaf"
              iconBg={c.primary}
              onPress={() => go('knowledge')}
            />
            <Row label="Settings and API key" icon="gear" iconBg={c.mute} onPress={() => go('settings')} />
            <Row label="Start over" icon="close" iconBg={c.bad} danger onPress={onReset} />
          </Group>
          <Caption>
            Starting over clears your profile and saved crops from this phone. Your API key is kept —
            remove it separately in Settings.
          </Caption>
        </Appear>
      </Screen>

      <Sheet visible={sheet === 'farm'} onClose={() => setSheet(null)} title="Farm details">
        <View style={{ paddingHorizontal: sp.lg, paddingBottom: sp.lg }}>
          <Field label="Name" value={draft.name} onChangeText={(v) => setDraft({ ...draft, name: v })} placeholder="Your name" autoCapitalize="words" />
          <Field label="Phone" value={draft.phone} onChangeText={(v) => setDraft({ ...draft, phone: v })} placeholder="Optional" keyboardType="phone-pad" style={{ marginTop: sp.lg }} />
          <Field label="Village or town" icon="pin" value={draft.village} onChangeText={(v) => setDraft({ ...draft, village: v })} placeholder="Your village" autoCapitalize="words" style={{ marginTop: sp.lg }} />
          <Field label="District and state" value={draft.district} onChangeText={(v) => setDraft({ ...draft, district: v })} placeholder="District, State" autoCapitalize="words" style={{ marginTop: sp.lg }} />
          <Field
            label="How much land"
            value={draft.land}
            onChangeText={(v) => setDraft({ ...draft, land: v.replace(/[^0-9.]/g, '') })}
            placeholder="0"
            keyboardType="decimal-pad"
            style={{ marginTop: sp.lg }}
          />
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginTop: sp.md }}>
            {LAND_UNITS.map((u) => (
              <Chip key={u} label={u} selected={draft.landUnit === u} onPress={() => setDraft({ ...draft, landUnit: u })} />
            ))}
          </View>

          <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xl, marginBottom: sp.sm, marginLeft: sp.xs }}>
            Experience
          </Text>
          <Segmented options={EXPERIENCE} value={draft.experience} onChange={(v) => setDraft({ ...draft, experience: v })} />

          <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xl, marginBottom: sp.sm, marginLeft: sp.xs }}>
            Soil
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
            {SOILS.map((x) => (
              <Chip key={x} label={x} selected={draft.soil === x} onPress={() => setDraft({ ...draft, soil: x })} />
            ))}
          </View>

          <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xl, marginBottom: sp.sm, marginLeft: sp.xs }}>
            Where your water comes from
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
            {WATER.map((x) => (
              <Chip key={x} label={x} selected={draft.water === x} onPress={() => setDraft({ ...draft, water: x })} />
            ))}
          </View>

          <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xl, marginBottom: sp.sm, marginLeft: sp.xs }}>
            How you water
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
            {IRRIGATION.map((x) => (
              <Chip
                key={x}
                label={x}
                selected={draft.irrigation === x}
                onPress={() => setDraft({ ...draft, irrigation: x })}
              />
            ))}
          </View>

          <Button title="Save" onPress={commit} style={{ marginTop: sp.xxl }} />
        </View>
      </Sheet>

      <PickSheet
        visible={sheet === 'crops'}
        onClose={() => setSheet(null)}
        title="Crops you grow"
        hint="These become shortcuts on your home screen, and they tell the app what your land already supports when it judges a new crop."
        placeholder="Type a crop and add"
        picked={draft.crops || []}
        onToggle={(next) => setDraft({ ...draft, crops: next })}
        onSave={commit}
      />

      <PickSheet
        visible={sheet === 'animals'}
        onClose={() => setSheet(null)}
        title="Animals you keep"
        hint="Used the same way on the Livestock side, and to judge whether an animal would suit your land."
        placeholder="Type an animal and add"
        picked={draft.animals || []}
        onToggle={(next) => setDraft({ ...draft, animals: next })}
        onSave={commit}
      />
    </>
  );
}

// Crops and animals are entered the same way, so they share one sheet.
function PickSheet({ visible, onClose, title, hint, placeholder, picked, onToggle, onSave }) {
  const c = useTheme();
  return (
    <Sheet visible={visible} onClose={onClose} title={title}>
      <View style={{ paddingHorizontal: sp.lg, paddingBottom: sp.lg }}>
        <Text variant="subhead" color={c.mute} style={{ marginBottom: sp.lg }}>{hint}</Text>
        <TagInput values={picked} onChange={onToggle} placeholder={placeholder} />
        <Button title="Save" onPress={onSave} style={{ marginTop: sp.xxl }} />
      </View>
    </Sheet>
  );
}

function Stat({ label, value, small }) {
  const c = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <Text
        variant={small ? 'subhead' : 'title3'}
        color={c.onTint}
        numberOfLines={1}
        style={small ? { fontWeight: '600', marginTop: small ? 3 : 0 } : null}
      >
        {value}
      </Text>
      <Text variant="caption" color={c.onTint} style={{ opacity: 0.8, marginTop: 2 }}>{label}</Text>
    </View>
  );
}
