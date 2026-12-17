// First run: a welcome panel, then four short steps that set up the grower's profile.
//
// Each step asks for one thing. Nothing here is required — every step can be skipped
// and changed later in Profile — because a farmer standing in a field should be able
// to get to a guide in seconds, not fill a form.
import { useEffect, useState } from 'react';
import { Animated, Easing, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import {
  Avatar, Button, Chip, Field, Icon, Press, Segmented, TagInput, Text, sp, useAnimated, useTheme,
} from '../ui/kit';
import { EXPERIENCE, LAND_UNITS, WATER, displayName } from '../profile';
import { SOILS } from '../constants';

const STEPS = ['you', 'place', 'land', 'crops'];

export function Welcome({ initial, onDone }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const [step, setStep] = useState(-1); // -1 is the welcome panel
  const [p, setP] = useState(initial);
  const set = (patch) => setP((prev) => ({ ...prev, ...patch }));

  const ix = STEPS.indexOf(step === -1 ? 'you' : step);
  const isLast = step === STEPS[STEPS.length - 1];

  function next() {
    if (isLast) return finish();
    setStep(STEPS[STEPS.indexOf(step) + 1]);
  }

  function back() {
    if (step === STEPS[0]) return setStep(-1);
    setStep(STEPS[STEPS.indexOf(step) - 1]);
  }

  function finish() {
    onDone({ ...p, onboarded: true, joinedAt: p.joinedAt || Date.now() });
  }

  if (step === -1) {
    return <Hero onStart={() => setStep('you')} onSkip={finish} />;
  }

  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: c.bg }}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      {/* Progress: a row of bars that fill as you go, so the end is always in sight. */}
      <View
        style={{
          paddingTop: insets.top + sp.sm, paddingHorizontal: sp.lg,
          flexDirection: 'row', alignItems: 'center', gap: sp.md,
        }}
      >
        <Press onPress={back} hitSlop={12} style={{ padding: sp.xs }} accessibilityRole="button" accessibilityLabel="Back">
          <Icon name="back" size={22} color={c.tint} />
        </Press>
        <View style={{ flex: 1, flexDirection: 'row', gap: 5 }}>
          {STEPS.map((s, i) => (
            <View
              key={s}
              style={{
                flex: 1, height: 4, borderRadius: 2,
                backgroundColor: i <= ix ? c.tint : c.fill,
              }}
            />
          ))}
        </View>
        <Press onPress={finish} hitSlop={12} style={{ padding: sp.xs }} accessibilityRole="button">
          <Text variant="subhead" color={c.mute}>Skip</Text>
        </Press>
      </View>

      <ScrollView
        contentContainerStyle={{ padding: sp.lg, paddingTop: sp.xxl, paddingBottom: sp.huge }}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        <StepBody key={step} step={step} p={p} set={set} />
      </ScrollView>

      <View
        style={{
          padding: sp.lg,
          paddingBottom: insets.bottom + sp.lg,
          backgroundColor: c.bg,
        }}
      >
        <Button title={isLast ? `Start growing` : 'Continue'} onPress={next} />
      </View>
    </KeyboardAvoidingView>
  );
}

// Each step slides in from the right as it mounts.
function StepBody({ step, p, set }) {
  const a = useAnimated(0);
  useEffect(() => {
    Animated.timing(a, {
      toValue: 1, duration: 300,
      easing: Easing.bezier(0.33, 1, 0.68, 1), useNativeDriver: true,
    }).start();
  }, [a]);

  return (
    <Animated.View
      style={{
        opacity: a,
        transform: [{ translateX: a.interpolate({ inputRange: [0, 1], outputRange: [28, 0] }) }],
      }}
    >
      {step === 'you' && <StepYou p={p} set={set} />}
      {step === 'place' && <StepPlace p={p} set={set} />}
      {step === 'land' && <StepLand p={p} set={set} />}
      {step === 'crops' && <StepCrops p={p} set={set} />}
    </Animated.View>
  );
}

function Prompt({ title, body }) {
  const c = useTheme();
  return (
    <View style={{ marginBottom: sp.xxl }}>
      <Text variant="title1">{title}</Text>
      {!!body && <Text variant="callout" color={c.mute} style={{ marginTop: sp.sm }}>{body}</Text>}
    </View>
  );
}

function StepYou({ p, set }) {
  return (
    <>
      <Prompt title="What should we call you?" body="Your details stay on this phone. Nothing is uploaded." />
      <Field
        label="Name"
        value={p.name}
        onChangeText={(v) => set({ name: v })}
        placeholder="Your name"
        autoCapitalize="words"
        returnKeyType="next"
      />
      <Field
        label="Phone (optional)"
        value={p.phone}
        onChangeText={(v) => set({ phone: v })}
        placeholder="For your own records"
        keyboardType="phone-pad"
        style={{ marginTop: sp.lg }}
      />
    </>
  );
}

function StepPlace({ p, set }) {
  return (
    <>
      <Prompt title="Where do you farm?" body="Guides are written for your climate and season, so this matters more than anything else here." />
      <Field
        label="Village or town"
        icon="pin"
        value={p.village}
        onChangeText={(v) => set({ village: v })}
        placeholder="Your village"
        autoCapitalize="words"
      />
      <Field
        label="District and state"
        value={p.district}
        onChangeText={(v) => set({ district: v })}
        placeholder="District, State"
        autoCapitalize="words"
        style={{ marginTop: sp.lg }}
      />
    </>
  );
}

function StepLand({ p, set }) {
  const c = useTheme();
  return (
    <>
      <Prompt title="Your land" body="Used to size up advice. Leave it blank if you would rather not say." />
      <View style={{ flexDirection: 'row', gap: sp.md, alignItems: 'flex-end' }}>
        <Field
          label="How much land"
          value={p.land}
          onChangeText={(v) => set({ land: v.replace(/[^0-9.]/g, '') })}
          placeholder="0"
          keyboardType="decimal-pad"
          style={{ flex: 1 }}
        />
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginTop: sp.md }}>
        {LAND_UNITS.map((u) => (
          <Chip key={u} label={u} selected={p.landUnit === u} onPress={() => set({ landUnit: u })} />
        ))}
      </View>

      <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xxl, marginBottom: sp.sm, marginLeft: sp.xs }}>
        How long have you been farming?
      </Text>
      <Segmented options={EXPERIENCE} value={p.experience} onChange={(v) => set({ experience: v })} />

      <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xxl, marginBottom: sp.sm, marginLeft: sp.xs }}>
        Your soil
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
        {SOILS.map((x) => (
          <Chip key={x} label={x} selected={p.soil === x} onPress={() => set({ soil: x })} />
        ))}
      </View>

      <Text variant="footnote" color={c.mute} style={{ marginTop: sp.xxl, marginBottom: sp.sm, marginLeft: sp.xs }}>
        Where your water comes from
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm }}>
        {WATER.map((x) => (
          <Chip key={x} label={x} selected={p.water === x} onPress={() => set({ water: x })} />
        ))}
      </View>
    </>
  );
}

function StepCrops({ p, set }) {
  const picked = p.crops || [];
  const kept = p.animals || [];

  return (
    <>
      <Prompt
        title="What do you grow or keep?"
        body="Type your own — whatever you actually have. It tells the app what your land already supports, and nothing is assumed for you."
      />
      <TagInput
        label="Crops"
        values={picked}
        onChange={(v) => set({ crops: v })}
        placeholder="Type a crop and add"
      />
      <View style={{ marginTop: sp.xxl }}>
        <TagInput
          label="Animals"
          values={kept}
          onChange={(v) => set({ animals: v })}
          placeholder="Type an animal and add"
          hint="Leave either blank if you have none. You can change this any time in Profile."
        />
      </View>
    </>
  );
}

/* ─────────────────────────── welcome panel ─────────────────────────── */

// The first thing anyone sees. One statement, one button. The point of the copy is
// that the person using this is already a farmer who knows their land — the app is
// a tool in their hand, not a teacher.
function Hero({ onStart, onSkip }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const a = useAnimated(0);

  useEffect(() => {
    Animated.timing(a, {
      toValue: 1, duration: 760,
      easing: Easing.bezier(0.33, 1, 0.68, 1), useNativeDriver: true,
    }).start();
  }, [a]);

  const rise = (from) => ({
    opacity: a,
    transform: [{ translateY: a.interpolate({ inputRange: [0, 1], outputRange: [from, 0] }) }],
  });

  return (
    <View style={{ flex: 1, backgroundColor: c.bg, paddingTop: insets.top, paddingBottom: insets.bottom }}>
      <View style={{ flex: 1, justifyContent: 'center', paddingHorizontal: sp.xl }}>
        <Animated.View style={[{ alignItems: 'flex-start' }, rise(24)]}>
          <View
            style={{
              width: 76, height: 76, borderRadius: 22,
              backgroundColor: c.tint, alignItems: 'center', justifyContent: 'center',
              marginBottom: sp.xxl,
            }}
          >
            <Icon name="leaf" size={44} color={c.onTint} filled />
          </View>
        </Animated.View>

        <Animated.View style={rise(32)}>
          <Text variant="display">Grow Guide</Text>
          <Text variant="title2" color={c.tint} style={{ marginTop: sp.sm }}>
            Proud to be a farmer.
          </Text>
          <Text variant="body" color={c.mute} style={{ marginTop: sp.lg, maxWidth: 420 }}>
            Every crop, every stage, every problem — explained plainly, for your soil and your season.
            You already know your land. This just puts the answers in your pocket.
          </Text>
        </Animated.View>

        <Animated.View style={[{ marginTop: sp.huge, gap: sp.lg }, rise(40)]}>
          {[
            ['stages', 'Stage-by-stage plans', 'What the crop needs this month, not in general'],
            ['drop', 'Water and minerals', 'Exact feeding, with organic sources you can grow yourself'],
            ['camera', 'Photograph a sick plant', 'Get the likely cause and an organic fix first'],
          ].map(([icon, title, body]) => (
            <View key={title} style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
              <View style={{ width: 34, paddingTop: 2 }}>
                <Icon name={icon} size={23} color={c.tint} />
              </View>
              <View style={{ flex: 1 }}>
                <Text variant="headline">{title}</Text>
                <Text variant="footnote" color={c.mute} style={{ marginTop: 2 }}>{body}</Text>
              </View>
            </View>
          ))}
        </Animated.View>
      </View>

      <Animated.View style={[{ paddingHorizontal: sp.xl, paddingBottom: sp.lg }, rise(20)]}>
        <Button title="Get started" onPress={onStart} />
        <Button title="Skip for now" kind="plain" onPress={onSkip} style={{ marginTop: sp.xs }} />
      </Animated.View>
    </View>
  );
}

/* ─────────────────────────── returning user ─────────────────────────── */

// Shown when a profile already exists — the app's equivalent of a lock screen.
// It confirms who you are rather than asking for a password there is no server to check.
export function SignIn({ profile, onContinue, onSwitch }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <View
      style={{
        flex: 1, backgroundColor: c.bg, justifyContent: 'center',
        paddingHorizontal: sp.xl, paddingTop: insets.top, paddingBottom: insets.bottom,
      }}
    >
      <View style={{ alignItems: 'center' }}>
        <Avatar name={displayName(profile)} size={88} />
        <Text variant="title1" style={{ marginTop: sp.xl }}>{displayName(profile)}</Text>
        <Text variant="callout" color={c.mute} style={{ marginTop: sp.xs }}>
          {profile.village || profile.district}
        </Text>
      </View>
      <View style={{ marginTop: sp.huge }}>
        <Button title="Continue" onPress={onContinue} />
        <Button title="Not you?" kind="plain" onPress={onSwitch} style={{ marginTop: sp.xs }} />
      </View>
    </View>
  );
}
