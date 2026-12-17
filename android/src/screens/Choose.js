// The first thing after signing in: which part of the farm are you here for.
//
// A segmented control buried under a title made this feel like a setting. It is not
// a setting — it decides what the whole app is about — so it gets a screen, two
// large cards, and nothing else competing for attention.
import { useEffect } from 'react';
import { Animated, Easing, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Icon, Press, Text, lift, radius, sp, useAnimated, useTheme } from '../ui/kit';
import { displayName, greeting } from '../profile';
import { feedback } from '../feedback';

const CARDS = [
  {
    key: 'farming',
    icon: 'leaf',
    title: 'Farming',
    body: 'Crops, trees and vegetables — stages, feeding, water, pests and whether it suits your land.',
  },
  {
    key: 'livestock',
    icon: 'livestock',
    title: 'Livestock',
    body: 'Cattle, goats, poultry and more — feed, breeding, health, housing and what it earns.',
  },
];

export function Choose({ profile, onPick }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const a = useAnimated(0);

  useEffect(() => {
    Animated.timing(a, {
      toValue: 1, duration: 520,
      easing: Easing.bezier(0.33, 1, 0.68, 1), useNativeDriver: true,
    }).start();
  }, [a]);

  const rise = (from) => ({
    opacity: a,
    transform: [{ translateY: a.interpolate({ inputRange: [0, 1], outputRange: [from, 0] }) }],
  });

  function pick(key) {
    feedback.tap();
    onPick(key);
  }

  return (
    <View
      style={{
        flex: 1, backgroundColor: c.bg,
        paddingTop: insets.top, paddingBottom: insets.bottom,
        paddingHorizontal: sp.xl,
      }}
    >
      <Animated.View style={[{ paddingTop: sp.huge }, rise(20)]}>
        <Text variant="subhead" color={c.mute}>
          {greeting()}, {displayName(profile).split(' ')[0]}
        </Text>
        <Text variant="large" style={{ marginTop: sp.xs }}>What are we working on?</Text>
      </Animated.View>

      <View style={{ flex: 1, justifyContent: 'center', gap: sp.lg, paddingBottom: sp.huge }}>
        {CARDS.map((card, i) => (
          <Animated.View key={card.key} style={rise(28 + i * 10)}>
            <Press
              onPress={() => pick(card.key)}
              scaleTo={0.97}
              style={[
                {
                  backgroundColor: c.card,
                  borderRadius: radius.xl,
                  padding: sp.xl,
                  minHeight: 168,
                  justifyContent: 'space-between',
                },
                lift(c, 1.2),
              ]}
              accessibilityRole="button"
              accessibilityLabel={card.title}
            >
              <View
                style={{
                  width: 56, height: 56, borderRadius: 16,
                  backgroundColor: c.tint,
                  alignItems: 'center', justifyContent: 'center',
                }}
              >
                <Icon name={card.icon} size={30} color={c.onTint} filled />
              </View>
              <View style={{ marginTop: sp.lg }}>
                <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                  <Text variant="title2" style={{ flex: 1 }}>{card.title}</Text>
                  <Icon name="chevron" size={20} color={c.faint} />
                </View>
                <Text variant="subhead" color={c.mute} style={{ marginTop: sp.xs }}>{card.body}</Text>
              </View>
            </Press>
          </Animated.View>
        ))}
      </View>

      {/* Research sits apart: it is not a kind of farm, it is a way of working on one. */}
      <Animated.View style={[{ paddingBottom: sp.lg }, rise(16)]}>
        <Press
          onPress={() => pick('research')}
          scaleTo={0.98}
          style={{
            flexDirection: 'row', alignItems: 'center',
            paddingVertical: sp.lg, paddingHorizontal: sp.lg,
            borderRadius: radius.lg, backgroundColor: c.fill,
          }}
          accessibilityRole="button"
        >
          <Icon name="flask" size={22} color={c.tint} />
          <View style={{ flex: 1, marginLeft: sp.md }}>
            <Text variant="headline">Research</Text>
            <Text variant="footnote" color={c.mute}>
              Test a new idea, or find what already exists
            </Text>
          </View>
          <Icon name="chevron" size={16} color={c.faint} />
        </Press>
        <Text variant="caption" color={c.mute} center style={{ marginTop: sp.md }}>
          Come back here any time with the arrow at the top of the home screen.
        </Text>
      </Animated.View>
    </View>
  );
}
