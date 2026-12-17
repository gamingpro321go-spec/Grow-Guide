// Settings: which AI provider to use, its API key, the model, and what the app
// does with your data.
//
// Claude and Gemini are both supported. Each keeps its own key and model, so a
// grower can switch to whichever they can get hold of without losing the other.
import { useState } from 'react';
import { Keyboard, Linking, View } from 'react-native';
import {
  Appear, Badge, Button, Caption, Field, Group, Icon, Press, Row,
  SectionTitle, Screen, Segmented, Text, ToggleRow, radius, sp, useTheme,
} from '../ui/kit';
import { DEFAULT_MODEL, MODELS, PROVIDER_INFO } from '../api';
import { getFeedbackPrefs, setFeedbackPrefs } from '../feedback';

const PROVIDER_OPTIONS = [
  { value: 'claude', label: 'Claude' },
  { value: 'gemini', label: 'Gemini' },
];

export function Settings({ provider, onProvider, keys, models, onSave, err, onBack }) {
  const c = useTheme();
  const info = PROVIDER_INFO[provider];

  // Drafts are keyed by provider so switching tabs shows that provider's own key
  // rather than carrying the text you typed for the other one.
  const [draftKeys, setDraftKeys] = useState(keys);
  const [draftModels, setDraftModels] = useState(models);
  const [show, setShow] = useState(false);
  const [savedFor, setSavedFor] = useState(null);
  const [feel, setFeel] = useState(getFeedbackPrefs);

  const k = draftKeys[provider] ?? '';
  const m = draftModels[provider] ?? DEFAULT_MODEL[provider];
  const dirty = k.trim() !== (keys[provider] || '') || m.trim() !== (models[provider] || '');
  const justSaved = savedFor === provider && !dirty;

  const setK = (v) => { setDraftKeys({ ...draftKeys, [provider]: v }); setSavedFor(null); };
  const setM = (v) => { setDraftModels({ ...draftModels, [provider]: v }); setSavedFor(null); };

  async function save() {
    await onSave(provider, k.trim(), m.trim() || DEFAULT_MODEL[provider]);
    setSavedFor(provider);
    Keyboard.dismiss();
  }

  return (
    <Screen title="Settings" onBack={onBack}>
      <Appear>
        {!!err && !keys[provider] && (
          <View
            style={{
              marginHorizontal: sp.lg, marginTop: sp.md, padding: sp.lg,
              backgroundColor: c.card, borderRadius: radius.lg,
              flexDirection: 'row', alignItems: 'flex-start',
            }}
          >
            <Icon name="alert" size={20} color={c.bad} />
            <Text variant="callout" style={{ flex: 1, marginLeft: sp.md }}>{err}</Text>
          </View>
        )}

        <SectionTitle>Which AI writes your guides</SectionTitle>
        <View style={{ paddingHorizontal: sp.lg }}>
          <Segmented options={PROVIDER_OPTIONS} value={provider} onChange={onProvider} />
        </View>
        <Caption>
          Use whichever key you can get. Gemini keys are free to create at Google AI Studio;
          Claude keys are pay-as-you-go. Each one is kept separately on this phone, so you can
          switch back and forth without typing it again.
        </Caption>

        <SectionTitle>{info.label} API key</SectionTitle>
        <Field
          icon="key"
          value={k}
          onChangeText={setK}
          placeholder={info.keyPlaceholder}
          secureTextEntry={!show}
          autoCapitalize="none"
          autoCorrect={false}
          style={{ marginHorizontal: sp.lg }}
        />
        <View style={{ flexDirection: 'row', alignItems: 'center', marginHorizontal: sp.lg, marginTop: sp.sm }}>
          <Press onPress={() => setShow(!show)} hitSlop={10} accessibilityRole="button">
            <Text variant="footnote" color={c.tint}>{show ? 'Hide key' : 'Show key'}</Text>
          </Press>
          <View style={{ flex: 1 }} />
          {!!keys[provider] && !dirty && <Badge label="Key saved" tone={c.tint} icon="check" />}
        </View>
        <Press
          onPress={() => Linking.openURL(info.keyUrl).catch(() => {})}
          style={{ marginHorizontal: sp.lg + sp.xs, marginTop: sp.sm }}
          accessibilityRole="link"
        >
          <Text variant="footnote" color={c.tint}>{info.keyUrlLabel}</Text>
        </Press>
        <Caption>
          Stored in this phone’s keystore and sent only to {info.host} — never to us, because
          there is no “us” server. Each guide and each answer uses a little of your own credit.
        </Caption>

        <SectionTitle>Model</SectionTitle>
        <Group>
          {MODELS[provider].map(([id, label]) => {
            const on = m === id;
            const [name, note] = label.split(' · ');
            return (
              <Row
                key={id}
                onPress={() => setM(id)}
                right={on ? <Icon name="check" size={18} color={c.tint} /> : <View style={{ width: 18 }} />}
              >
                <Text variant="body" color={on ? c.tint : c.ink}>{name}</Text>
                {!!note && <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }}>{note}</Text>}
              </Row>
            );
          })}
        </Group>
        <Field
          label="Or type a model name"
          value={m}
          onChangeText={setM}
          autoCapitalize="none"
          autoCorrect={false}
          style={{ marginHorizontal: sp.lg, marginTop: sp.lg }}
          hint="Useful when a newer model comes out before this app is updated."
        />

        <Button
          title={justSaved ? 'Saved' : 'Save'}
          icon={justSaved ? 'check' : undefined}
          onPress={save}
          disabled={justSaved}
          style={{ marginHorizontal: sp.lg, marginTop: sp.xl }}
        />

        <SectionTitle>Feel</SectionTitle>
        <Group>
          <ToggleRow
            label="Vibration"
            hint="A short tick when you choose something, a firmer one when a guide arrives."
            icon="gear"
            iconBg={c.tint}
            value={feel.haptics}
            onChange={(v) => setFeel(setFeedbackPrefs({ haptics: v }))}
          />
          <ToggleRow
            label="Sounds"
            hint="Quiet taps and a soft chime. Turn off if you work somewhere you need to listen."
            icon="chat"
            iconBg={c.mute}
            value={feel.sounds}
            onChange={(v) => setFeel(setFeedbackPrefs({ sounds: v }))}
          />
        </Group>

        <SectionTitle>Privacy</SectionTitle>
        <Group>
          <Row align="top" icon="key" iconBg={c.tint}>
            <Text variant="body">Your key never leaves the phone</Text>
            <Text variant="footnote" color={c.mute} style={{ marginTop: 2 }}>
              Stored in the device keystore, sent only to {info.host}.
            </Text>
          </Row>
          <Row align="top" icon="person" iconBg={c.mute}>
            <Text variant="body">Your profile is local</Text>
            <Text variant="footnote" color={c.mute} style={{ marginTop: 2 }}>
              Name, village and land are saved on this phone only. There is no account and no server.
            </Text>
          </Row>
          <Row align="top" icon="camera" iconBg={c.sun}>
            <Text variant="body">Photos are sent only when you ask</Text>
            <Text variant="footnote" color={c.mute} style={{ marginTop: 2 }}>
              A photo goes to {info.label} with that one question and is not stored by this app.
            </Text>
          </Row>
        </Group>

        {!!keys[provider] && (
          <>
            <SectionTitle>Danger zone</SectionTitle>
            <Group>
              <Row
                label={`Remove ${info.label} key from this phone`}
                icon="close"
                iconBg={c.bad}
                danger
                onPress={async () => {
                  setDraftKeys({ ...draftKeys, [provider]: '' });
                  setSavedFor(null);
                  await onSave(provider, '', m.trim() || DEFAULT_MODEL[provider]);
                }}
              />
            </Group>
          </>
        )}

        <Caption style={{ marginTop: sp.xxl, marginBottom: sp.lg }}>
          Grow Guide 1.1 · Built for growers in India. Advice is general guidance — always confirm
          chemicals, doses and safety with your local KVK or agriculture officer.
        </Caption>
      </Appear>
    </Screen>
  );
}
