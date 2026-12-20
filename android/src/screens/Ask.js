// Ask: a conversation about the crop currently open, with an optional photo.
//
// This screen manages its own scrolling and keyboard rather than using Screen,
// because a chat has to stay pinned to the bottom while the composer grows.
import { useRef, useState } from 'react';
import {
  ActivityIndicator, Image, Keyboard, KeyboardAvoidingView,
  ScrollView, StyleSheet, TextInput, View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { Appear, Icon, Press, Text, radius, sp, type, useTheme } from '../ui/kit';
import { callModel } from '../api';
import { ask as askFoundry, isConfigured as foundryConfigured } from '../foundry';
import { chatSystem } from '../prompts';

// Openers that fit any crop, so the first message is never a blank page.
const STARTERS = [
  'What should I do this month?',
  'The leaves are turning yellow. Why?',
  'Which organic manure should I use now?',
  'How much water does it need right now?',
  'When will it be ready to harvest?',
];

export function Ask({ guide, loc, provider, apiKey, model, chat, setChat, go, domain, profile }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const [q, setQ] = useState('');
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const scroll = useRef(null);

  async function pick(camera) {
    try {
      if (camera) {
        const perm = await ImagePicker.requestCameraPermissionsAsync();
        if (!perm.granted) return;
      }
      const opts = { mediaTypes: ['images'], quality: 0.5, base64: true };
      const r = camera
        ? await ImagePicker.launchCameraAsync(opts)
        : await ImagePicker.launchImageLibraryAsync(opts);
      if (!r.canceled && r.assets?.[0]?.base64) setPhoto(r.assets[0]);
    } catch { /* the picker was closed */ }
  }

  async function send(preset) {
    const text = (preset ?? q).trim() || (photo ? 'What is wrong with this plant in the photo?' : '');
    if (!text || busy) return;

    // Without a provider key, fall back to the knowledge server rather than
    // bouncing to Settings and answering nothing. Its coverage is narrower,
    // but every answer it gives carries its sources, and a cited answer from
    // collected extension material beats no answer at all for a grower who
    // cannot get hold of an API key.
    const useFoundry = !apiKey && (await foundryConfigured());
    if (!apiKey && !useFoundry) return go('settings');

    Keyboard.dismiss();

    const next = [...chat, { role: 'user', text, image: photo }];
    setChat(next);
    setQ('');
    setPhoto(null);
    setBusy(true);
    try {
      if (useFoundry) {
        // A photo cannot be used here: the server has no image model, and
        // quietly dropping it would leave the grower thinking it was read.
        const result = await askFoundry(text);
        setChat([
          ...next,
          {
            role: 'assistant',
            text: result.answer,
            citations: result.citations,
            // Shown so a quoted passage is never mistaken for a synthesis,
            // and an unanswered question is never mistaken for an answer.
            mode: result.mode,
            notice: result.verificationNotice,
            failed: !result.answered,
            photoIgnored: Boolean(photo),
          },
        ]);
        return;
      }
      // Only the newest photo goes as an image; earlier turns go as text to keep
      // the request small and the cost down.
      const messages = next.map((m, i) => ({
        role: m.role,
        text: m.text,
        image: i === next.length - 1 ? m.image : null,
      }));
      const { text: reply } = await callModel({
        provider, apiKey, model, system: chatSystem(guide, loc, domain, profile), messages, maxTokens: 1500,
      });
      setChat([...next, { role: 'assistant', text: reply.replace(/\*\*/g, '') || 'No answer came back. Try again.' }]);
    } catch (e) {
      setChat([...next, { role: 'assistant', text: e?.message || 'Something went wrong. Try again.', failed: true }]);
    } finally {
      setBusy(false);
    }
  }

  const canSend = !!(q.trim() || photo) && !busy;

  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: c.bg }}
      behavior="padding"
      keyboardVerticalOffset={0}
    >
      {/* A compact header — a chat should give its room to the conversation. */}
      <View
        style={{
          paddingTop: insets.top, paddingHorizontal: sp.lg, paddingBottom: sp.md,
          borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: c.line,
          backgroundColor: c.barBg,
        }}
      >
        <View style={{ flexDirection: 'row', alignItems: 'center', minHeight: 44 }}>
          <View style={{ flex: 1 }}>
            <Text variant="headline">Ask about {guide.plant}</Text>
            <Text variant="footnote" color={c.mute}>Answers are written for {loc}</Text>
          </View>
          {chat.length > 0 && !busy && (
            <Press onPress={() => setChat([])} hitSlop={10} accessibilityRole="button">
              <Text variant="subhead" color={c.tint}>Clear</Text>
            </Press>
          )}
        </View>
      </View>

      <ScrollView
        ref={scroll}
        style={{ flex: 1 }}
        contentContainerStyle={{ padding: sp.lg, paddingBottom: sp.xl }}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}
        showsVerticalScrollIndicator={false}
      >
        {chat.length === 0 && <Starters onPick={send} plant={guide.plant} />}

        {chat.map((m, i) => <Bubble key={i} m={m} />)}

        {busy && (
          <View
            style={{
              alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center',
              backgroundColor: c.card, borderRadius: radius.lg, paddingHorizontal: sp.lg,
              paddingVertical: sp.md, marginTop: sp.sm,
            }}
          >
            <ActivityIndicator color={c.tint} size="small" />
            <Text variant="subhead" color={c.mute} style={{ marginLeft: sp.sm }}>Thinking…</Text>
          </View>
        )}
      </ScrollView>

      {/* Composer */}
      <View
        style={{
          borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: c.line,
          backgroundColor: c.bgElevated,
          paddingHorizontal: sp.md, paddingTop: sp.md,
          paddingBottom: insets.bottom + sp.md,
        }}
      >
        {!!photo && (
          <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: sp.md }}>
            <Image source={{ uri: photo.uri }} style={{ width: 54, height: 54, borderRadius: radius.sm }} />
            <Text variant="footnote" color={c.mute} style={{ flex: 1, marginLeft: sp.md }}>
              Photo attached. Ask what is wrong with it, or just send.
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

        <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: sp.sm }}>
          <CircleButton icon="camera" onPress={() => pick(true)} label="Take a photo" />
          <CircleButton icon="image" onPress={() => pick(false)} label="Choose a photo" />

          <View
            style={{
              flex: 1, backgroundColor: c.fill, borderRadius: radius.xl,
              paddingHorizontal: sp.lg, justifyContent: 'center', minHeight: 44,
            }}
          >
            <TextInput
              style={[type.body, { color: c.ink, maxHeight: 120, paddingVertical: sp.md }]}
              value={q}
              onChangeText={setQ}
              placeholder="Ask anything"
              placeholderTextColor={c.faint}
              multiline
            />
          </View>

          <Press
            onPress={() => send()}
            disabled={!canSend}
            scaleTo={0.9}
            style={{
              width: 44, height: 44, borderRadius: 22,
              backgroundColor: canSend ? c.tint : c.fill,
              alignItems: 'center', justifyContent: 'center',
            }}
            accessibilityRole="button"
            accessibilityLabel="Send"
          >
            <View style={{ transform: [{ rotate: '-90deg' }] }}>
              <Icon name="chevron" size={22} color={canSend ? c.onTint : c.faint} />
            </View>
          </Press>
        </View>
      </View>
    </KeyboardAvoidingView>
  );
}

function CircleButton({ icon, onPress, label }) {
  const c = useTheme();
  return (
    <Press
      onPress={onPress}
      scaleTo={0.9}
      style={{
        width: 44, height: 44, borderRadius: 22, backgroundColor: c.fill,
        alignItems: 'center', justifyContent: 'center',
      }}
      accessibilityRole="button"
      accessibilityLabel={label}
    >
      <Icon name={icon} size={21} color={c.tint} />
    </Press>
  );
}

function Bubble({ m }) {
  const c = useTheme();
  const mine = m.role === 'user';
  return (
    <Appear
      style={{
        alignSelf: mine ? 'flex-end' : 'flex-start',
        maxWidth: '88%',
        marginTop: sp.sm,
      }}
    >
      <View
        style={{
          backgroundColor: mine ? c.tint : c.card,
          borderRadius: radius.lg + 2,
          // The squared-off corner on the sender's side is what makes a bubble
          // read as coming *from* someone.
          borderBottomRightRadius: mine ? radius.xs : radius.lg + 2,
          borderBottomLeftRadius: mine ? radius.lg + 2 : radius.xs,
          paddingHorizontal: sp.lg,
          paddingVertical: sp.md,
        }}
      >
        <Text variant="callout" color={mine ? c.onTint : m.failed ? c.bad : c.ink}>{m.text}</Text>
        {!!m.image && (
          <Image
            source={{ uri: m.image.uri }}
            style={{ width: 200, height: 150, borderRadius: radius.md, marginTop: sp.sm }}
          />
        )}
        {m.photoIgnored && (
          <Text variant="caption" color={c.sun} style={{ marginTop: sp.sm }}>
            The photo was not used. The knowledge server reads text only.
          </Text>
        )}
        {m.mode === 'extractive' && (
          <Text variant="caption" color={c.mute} style={{ marginTop: sp.sm }}>
            Quoted directly from the sources below, not rewritten.
          </Text>
        )}
        {!!m.citations?.length && (
          <View style={{ marginTop: sp.sm, gap: sp.xs }}>
            {m.citations.map((cite, i) => (
              <Text key={`${cite.citation}-${i}`} variant="caption" color={c.mute}>
                [{i + 1}] {cite.citation}
                {cite.source_name ? ` — ${cite.source_name}` : ''}
              </Text>
            ))}
          </View>
        )}
        {!!m.notice && (
          <Text variant="caption" color={c.mute} style={{ marginTop: sp.sm }}>
            {m.notice}
          </Text>
        )}
      </View>
    </Appear>
  );
}

function Starters({ onPick, plant }) {
  const c = useTheme();
  return (
    <Appear>
      <View style={{ alignItems: 'center', paddingVertical: sp.xl }}>
        <View
          style={{
            width: 64, height: 64, borderRadius: 32, backgroundColor: c.tintSoft,
            alignItems: 'center', justifyContent: 'center', marginBottom: sp.lg,
          }}
        >
          <Icon name="spark" size={30} color={c.tint} />
        </View>
        <Text variant="title3" center>Clear your doubt</Text>
        <Text variant="subhead" color={c.mute} center style={{ marginTop: sp.sm, paddingHorizontal: sp.lg }}>
          Ask anything about {plant} — a sick leaf, timing, a mineral, a pest.
          Add a photo and you will get the likely cause.
        </Text>
      </View>

      <View style={{ gap: sp.sm }}>
        {STARTERS.map((s) => (
          <Press
            key={s}
            onPress={() => onPick(s)}
            scaleTo={0.985}
            style={{
              backgroundColor: c.card, borderRadius: radius.md,
              paddingHorizontal: sp.lg, paddingVertical: sp.md,
              flexDirection: 'row', alignItems: 'center',
            }}
            accessibilityRole="button"
          >
            <Text variant="callout" style={{ flex: 1 }}>{s}</Text>
            <Icon name="chevron" size={16} color={c.faint} />
          </Press>
        ))}
      </View>
    </Appear>
  );
}
