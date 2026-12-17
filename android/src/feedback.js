// Touch feedback: a haptic tick and an optional sound on the moments that matter.
//
// The rule followed throughout the app is that feedback marks a *transition*, not a
// touch. Every tap buzzing would be noise; a tick when you commit to something, a
// soft chord when a guide lands, a low thud when it fails — that is what makes an
// interface feel built rather than assembled.
//
// Both channels are independently switchable because this app is used outdoors: a
// grower in a field may want the buzz with the sound off, or neither.
import { Platform, Vibration } from 'react-native';
import * as Haptics from 'expo-haptics';
import { createAudioPlayer, setAudioModeAsync } from 'expo-audio';
import { store } from './store';

const SOUNDS = {
  tap: require('../assets/sounds/tap.wav'),
  success: require('../assets/sounds/success.wav'),
  error: require('../assets/sounds/error.wav'),
};

let prefs = { haptics: true, sounds: true };
let players = null;

export async function initFeedback() {
  const saved = await store.get('feedback', null);
  if (saved) prefs = { ...prefs, ...saved };

  try {
    // Mix with whatever else is playing — a grower listening to the radio while
    // working should not have it ducked by a 50ms tick.
    await setAudioModeAsync({ interruptionMode: 'mixWithOthers', playsInSilentMode: false });
    players = Object.fromEntries(
      Object.entries(SOUNDS).map(([k, src]) => {
        const p = createAudioPlayer(src);
        p.volume = k === 'tap' ? 0.25 : 0.4;
        return [k, p];
      }),
    );
  } catch {
    players = null; // sound is a nicety; never let it break the app
  }
  return prefs;
}

export function getFeedbackPrefs() {
  return { ...prefs };
}

export function setFeedbackPrefs(next) {
  prefs = { ...prefs, ...next };
  store.set('feedback', prefs);
  return { ...prefs };
}

function playSound(name) {
  if (!prefs.sounds || !players?.[name]) return;
  try {
    const p = players[name];
    p.seekTo(0);
    p.play();
  } catch { /* a missed sound is never worth an error */ }
}

function buzz(kind) {
  if (!prefs.haptics) return;
  try {
    if (Platform.OS === 'android') {
      // Expo's docs steer Android to the platform haptic constants rather than
      // impactAsync, which maps onto the OS's own feedback curves.
      const map = {
        tap: Haptics.AndroidHaptics.Keyboard_Press,
        select: Haptics.AndroidHaptics.Clock_Tick,
        commit: Haptics.AndroidHaptics.Confirm,
        toggle: Haptics.AndroidHaptics.Toggle_On,
      };
      if (map[kind]) return Haptics.performAndroidHapticsAsync(map[kind]);
    }
    if (kind === 'select') return Haptics.selectionAsync();
    if (kind === 'commit') return Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    return Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
  } catch { /* device without a motor */ }
}

export const feedback = {
  // A light tick when a choice changes — chips, segments, tabs.
  select() {
    buzz('select');
  },
  // Pressing something that commits: a search, a save, sending a question.
  tap() {
    buzz('tap');
    playSound('tap');
  },
  // A guide arrived, settings saved, onboarding finished.
  success() {
    if (prefs.haptics) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
    }
    playSound('success');
  },
  // A request failed or a key was rejected.
  error() {
    if (prefs.haptics) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
      // A short double pulse reads as "stop and look" even in a noisy field.
      Vibration.vibrate([0, 18, 60, 18]);
    }
    playSound('error');
  },
};
