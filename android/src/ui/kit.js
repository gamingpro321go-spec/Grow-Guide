// The shared component kit. Everything visual in the app is built from these,
// so spacing, press feedback and type stay identical on every screen.
import { createContext, useContext, useEffect, useState } from 'react';
import {
  ActivityIndicator, Animated, Easing, Keyboard, Linking, Modal, Platform,
  Pressable, ScrollView, StyleSheet, Switch, Text as RNText, TextInput, View,
  useColorScheme,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { DARK, LIGHT, lift, radius, sp, type } from '../theme';
import { Icon } from './Icon';
import { feedback } from '../feedback';

/* ─────────────────────────── theme ─────────────────────────── */

const ThemeCtx = createContext(LIGHT);
export const useTheme = () => useContext(ThemeCtx);

// A stable Animated.Value. `useState` with an initialiser creates it exactly once,
// where `useRef(new Animated.Value(0))` would allocate a throwaway on every render.
export function useAnimated(initial = 0) {
  const [v] = useState(() => new Animated.Value(initial));
  return v;
}

export function ThemeProvider({ children }) {
  const scheme = useColorScheme();
  const c = scheme === 'dark' ? DARK : LIGHT;
  return <ThemeCtx.Provider value={c}>{children}</ThemeCtx.Provider>;
}

/* ─────────────────────────── text ─────────────────────────── */

// One Text component with named styles beats ad-hoc fontSize everywhere.
export function Text({ variant = 'body', color, center, style, ...rest }) {
  const c = useTheme();
  return (
    <RNText
      style={[type[variant], { color: color || c.ink }, center && { textAlign: 'center' }, style]}
      {...rest}
    />
  );
}

/* ─────────────────────────── press ─────────────────────────── */

// Every tappable surface dips slightly and springs back. The scale is small on
// purpose — it should register as physical, not bouncy.
//
// The animation lives on the Pressable itself rather than on a view inside it, so
// layout styles the caller passes (`flex: 1` above all) actually reach the element
// taking part in the parent's layout.
const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

export function Press({ onPress, children, style, scaleTo = 0.97, disabled, dim = true, ...rest }) {
  const a = useAnimated(0);
  const to = (v) =>
    Animated.spring(a, { toValue: v, useNativeDriver: true, speed: 50, bounciness: 4 }).start();

  return (
    <AnimatedPressable
      onPress={disabled ? undefined : onPress}
      onPressIn={() => !disabled && to(1)}
      onPressOut={() => to(0)}
      disabled={disabled}
      style={[
        style,
        {
          opacity: disabled ? 0.4 : dim ? a.interpolate({ inputRange: [0, 1], outputRange: [1, 0.82] }) : 1,
          transform: [{ scale: a.interpolate({ inputRange: [0, 1], outputRange: [1, scaleTo] }) }],
        },
      ]}
      {...rest}
    >
      {children}
    </AnimatedPressable>
  );
}

/* ─────────────────────────── screen shell ─────────────────────────── */

// A screen with the large title that shrinks into the nav bar as you scroll,
// which is the single strongest cue that this is a native-feeling app.
export function Screen({ title, subtitle, right, onBack, children, scrollRef, contentStyle, stickyFooter }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const y = useAnimated(0);

  // The large title fades out over the first 40pt; the compact one fades in after it.
  const bigOpacity = y.interpolate({ inputRange: [0, 34, 52], outputRange: [1, 1, 0], extrapolate: 'clamp' });
  const bigShift = y.interpolate({ inputRange: [-120, 0, 60], outputRange: [0, 0, -14], extrapolate: 'clamp' });
  const smallOpacity = y.interpolate({ inputRange: [44, 68], outputRange: [0, 1], extrapolate: 'clamp' });

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      {/* The bar takes real layout space rather than floating over the content.
          An overlaid bar needs a blur or a guaranteed stacking order to stay
          readable, and on Android neither is reliable here — elevation does not
          settle z-order between an animated overlay and elevated cards inside the
          scroll view, so content showed through. An opaque bar in the flow is
          both correct and what the platform bars actually look like. */}
      <View
        style={{
          paddingTop: insets.top,
          height: insets.top + 50,
          flexDirection: 'row',
          alignItems: 'center',
          paddingHorizontal: sp.sm,
          backgroundColor: c.bg,
        }}
      >
        {onBack ? (
          <Press onPress={onBack} style={{ padding: sp.sm, width: 56 }} hitSlop={8} accessibilityRole="button" accessibilityLabel="Back">
            <Icon name="back" size={22} color={c.tint} />
          </Press>
        ) : (
          <View style={{ width: 56 }} />
        )}
        <Animated.View style={{ flex: 1, alignItems: 'center', opacity: smallOpacity }} pointerEvents="none">
          <Text variant="headline" numberOfLines={1}>{title}</Text>
        </Animated.View>
        <View style={{ width: 56, alignItems: 'flex-end' }}>{right}</View>
      </View>
      {/* The rule only appears once there is content scrolled up behind the bar. */}
      <Animated.View
        style={{ height: StyleSheet.hairlineWidth, backgroundColor: c.line, opacity: smallOpacity }}
      />

      <Animated.ScrollView
        ref={scrollRef}
        style={{ flex: 1 }}
        scrollEventThrottle={16}
        onScroll={Animated.event([{ nativeEvent: { contentOffset: { y } } }], { useNativeDriver: true })}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        contentContainerStyle={[
          { paddingTop: sp.md, paddingBottom: sp.huge + (stickyFooter ? 72 : 0) },
          contentStyle,
        ]}
        showsVerticalScrollIndicator={false}
      >
        <Animated.View
          style={{
            paddingHorizontal: sp.lg,
            paddingBottom: sp.sm,
            opacity: bigOpacity,
            transform: [{ translateY: bigShift }],
          }}
        >
          <Text variant="large" style={{ fontWeight: '700' }}>{title}</Text>
          {!!subtitle && (
            <Text variant="subhead" color={c.mute} style={{ marginTop: 2 }}>{subtitle}</Text>
          )}
        </Animated.View>
        {children}
      </Animated.ScrollView>

      {stickyFooter}
    </View>
  );
}

/* ─────────────────────────── grouped lists ─────────────────────────── */

// Section header above an inset group, in the uppercase-free style iOS uses now.
export function SectionTitle({ children, style }) {
  const c = useTheme();
  return (
    <Text
      variant="footnote"
      color={c.mute}
      style={[{ marginHorizontal: sp.lg + sp.xs, marginTop: sp.xl, marginBottom: sp.sm }, style]}
    >
      {children}
    </Text>
  );
}

// The inset card that rows live inside. Children are separated by hairlines that
// start past the row's left padding, exactly like Settings.app.
export function Group({ children, style, inset = true }) {
  const c = useTheme();
  const items = Array.isArray(children) ? children.filter(Boolean) : [children].filter(Boolean);
  return (
    <View
      style={[
        {
          backgroundColor: c.card,
          borderRadius: radius.lg,
          marginHorizontal: inset ? sp.lg : 0,
          overflow: 'hidden',
        },
        lift(c, 0.6),
        style,
      ]}
    >
      {items.map((child, i) => (
        <View key={i}>
          {i > 0 && (
            <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: c.line, marginLeft: sp.lg }} />
          )}
          {child}
        </View>
      ))}
    </View>
  );
}

// A single list row: optional leading icon tile, label, value, chevron.
export function Row({ label, value, icon, iconBg, onPress, right, danger, children, align = 'center' }) {
  const c = useTheme();
  const body = (
    <View
      style={{
        flexDirection: 'row', alignItems: align === 'top' ? 'flex-start' : 'center',
        paddingHorizontal: sp.lg, paddingVertical: sp.md, minHeight: 50,
      }}
    >
      {!!icon && (
        <View
          style={{
            width: 30, height: 30, borderRadius: 8, marginRight: sp.md,
            alignItems: 'center', justifyContent: 'center',
            backgroundColor: iconBg || c.tint,
          }}
        >
          <Icon name={icon} size={18} color="#fff" />
        </View>
      )}
      <View style={{ flex: 1 }}>
        {!!label && (
          <Text variant="body" color={danger ? c.bad : c.ink} numberOfLines={align === 'top' ? 0 : 1}>
            {label}
          </Text>
        )}
        {children}
      </View>
      {!!value && (
        <Text variant="body" color={c.mute} numberOfLines={1} style={{ maxWidth: '45%', marginLeft: sp.sm }}>
          {value}
        </Text>
      )}
      {right}
      {!!onPress && !right && <Icon name="chevron" size={18} color={c.faint} />}
    </View>
  );
  if (!onPress) return body;
  return (
    <Press onPress={() => { feedback.select(); onPress(); }} scaleTo={0.995} accessibilityRole="button">
      {body}
    </Press>
  );
}

// Explanatory text under a group — where iOS puts the "why" for a setting.
export function Caption({ children, style }) {
  const c = useTheme();
  return (
    <Text
      variant="footnote"
      color={c.mute}
      style={[{ marginHorizontal: sp.lg + sp.xs, marginTop: sp.sm }, style]}
    >
      {children}
    </Text>
  );
}

/* ─────────────────────────── controls ─────────────────────────── */

export function Button({ title, onPress, kind = 'primary', loading, disabled, icon, style, full = true }) {
  const c = useTheme();
  // Buttons commit to something, so they get the firmer of the two cues.
  const press = () => { feedback.tap(); onPress?.(); };
  const tone = {
    primary: { bg: c.tint, fg: c.onTint, border: 'transparent' },
    secondary: { bg: c.fill, fg: c.tint, border: 'transparent' },
    outline: { bg: 'transparent', fg: c.tint, border: c.tint },
    plain: { bg: 'transparent', fg: c.tint, border: 'transparent' },
    danger: { bg: c.fill, fg: c.bad, border: 'transparent' },
  }[kind];

  return (
    <Press
      onPress={press}
      disabled={disabled || loading}
      style={[
        {
          backgroundColor: tone.bg,
          borderColor: tone.border,
          borderWidth: kind === 'outline' ? 1.5 : 0,
          borderRadius: radius.md,
          minHeight: 50,
          paddingHorizontal: sp.xl,
          alignItems: 'center', justifyContent: 'center', flexDirection: 'row',
          alignSelf: full ? 'stretch' : 'flex-start',
        },
        style,
      ]}
      accessibilityRole="button"
      accessibilityLabel={title}
      accessibilityState={{ disabled: !!(disabled || loading), busy: !!loading }}
    >
      {loading ? (
        <ActivityIndicator color={tone.fg} />
      ) : (
        <>
          {!!icon && <View style={{ marginRight: sp.sm }}><Icon name={icon} size={19} color={tone.fg} /></View>}
          <Text variant="headline" color={tone.fg}>{title}</Text>
        </>
      )}
    </Press>
  );
}

// A labelled text field sized for thumbs — 52pt tall, 17pt text.
export function Field({ label, hint, icon, style, inputStyle, inputRef, ...rest }) {
  const c = useTheme();
  const [focus, setFocus] = useState(false);
  return (
    <View style={style}>
      {!!label && (
        <Text variant="footnote" color={c.mute} style={{ marginBottom: 6, marginLeft: sp.xs }}>{label}</Text>
      )}
      <View
        style={{
          flexDirection: 'row', alignItems: 'center',
          backgroundColor: c.card,
          borderRadius: radius.md,
          borderWidth: 1.5,
          borderColor: focus ? c.tint : 'transparent',
          paddingHorizontal: sp.md,
        }}
      >
        {!!icon && <View style={{ marginRight: sp.sm }}><Icon name={icon} size={19} color={c.mute} /></View>}
        <TextInput
          ref={inputRef}
          style={[{ flex: 1, minHeight: 52, color: c.ink, paddingVertical: sp.md }, type.body, inputStyle]}
          placeholderTextColor={c.faint}
          onFocus={() => setFocus(true)}
          onBlur={() => setFocus(false)}
          {...rest}
        />
      </View>
      {!!hint && <Caption style={{ marginHorizontal: sp.xs }}>{hint}</Caption>}
    </View>
  );
}

// iOS segmented control: the selected pill slides between options.
export function Segmented({ options, value, onChange, style }) {
  const c = useTheme();
  const [w, setW] = useState(0);
  const ix = Math.max(0, options.findIndex((o) => o.value === value));
  const x = useAnimated(0);
  const seg = w ? (w - 4) / options.length : 0;

  // Keep the pill glued to the selection, including when it changes from elsewhere.
  useEffect(() => {
    Animated.timing(x, {
      toValue: ix * seg,
      duration: 220,
      easing: Easing.bezier(0.33, 1, 0.68, 1),
      useNativeDriver: true,
    }).start();
  }, [ix, seg, x]);

  return (
    <View
      onLayout={(e) => setW(e.nativeEvent.layout.width)}
      style={[{ flexDirection: 'row', backgroundColor: c.fill, borderRadius: radius.sm + 1, padding: 2 }, style]}
    >
      {!!seg && (
        <Animated.View
          style={{
            position: 'absolute', top: 2, left: 2, width: seg, bottom: 2,
            backgroundColor: c.bgElevated, borderRadius: radius.sm,
            transform: [{ translateX: x }],
            ...lift(c, 0.4),
          }}
        />
      )}
      {options.map((o) => (
        <Press
          key={o.value}
          onPress={() => { feedback.select(); onChange(o.value); }}
          dim={false}
          scaleTo={0.98}
          style={{ flex: 1, minHeight: 34, alignItems: 'center', justifyContent: 'center' }}
          accessibilityRole="button"
          accessibilityState={{ selected: o.value === value }}
        >
          <Text variant="subhead" style={{ fontWeight: o.value === value ? '600' : '400' }} numberOfLines={1}>
            {o.label}
          </Text>
        </Press>
      ))}
    </View>
  );
}

// A selectable pill, used for crop suggestions and soil types.
export function Chip({ label, selected, onPress, tone }) {
  const c = useTheme();
  return (
    <Press
      onPress={() => { feedback.select(); onPress?.(); }}
      style={{
        paddingHorizontal: sp.lg, minHeight: 38, justifyContent: 'center',
        borderRadius: radius.pill,
        backgroundColor: selected ? (tone || c.tint) : c.card,
        borderWidth: selected ? 0 : StyleSheet.hairlineWidth,
        borderColor: c.line,
      }}
      accessibilityRole="button"
      accessibilityState={{ selected: !!selected }}
    >
      <Text variant="subhead" color={selected ? c.onTint : c.ink} style={{ fontWeight: selected ? '600' : '400' }}>
        {label}
      </Text>
    </Press>
  );
}

// The circular monogram used wherever a person is shown.
export function Avatar({ name, size = 64, style }) {
  const c = useTheme();
  const initials = (name || '')
    .trim().split(/\s+/).slice(0, 2).map((p) => p[0] || '').join('').toUpperCase() || '·';
  return (
    <View
      style={[
        {
          width: size, height: size, borderRadius: size / 2,
          backgroundColor: c.tint, alignItems: 'center', justifyContent: 'center',
        },
        style,
      ]}
    >
      <RNText style={{ color: c.onTint, fontSize: size * 0.38, fontWeight: '600', letterSpacing: 0.5 }}>
        {initials}
      </RNText>
    </View>
  );
}

// A level meter, 1–5, used for how much a mineral matters at a stage.
export function Meter({ level, max = 5, color }) {
  const c = useTheme();
  return (
    <View style={{ flexDirection: 'row', gap: 3, alignItems: 'center' }}>
      {Array.from({ length: max }, (_, i) => (
        <View
          key={i}
          style={{
            flex: 1, height: 5, borderRadius: 3,
            backgroundColor: i < level ? (color || c.tint) : c.fill,
          }}
        />
      ))}
    </View>
  );
}

// A bottom sheet that slides up — used for pickers so nothing navigates away.
export function Sheet({ visible, onClose, title, children }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const a = useAnimated(0);
  const [kb, setKb] = useState(0);

  // A sheet that opens the keyboard has to lift clear of it, or the field you are
  // typing into and the button you are reaching for are both behind the keys.
  // KeyboardAvoidingView is unreliable inside a translucent Modal on Android, so
  // the height is measured directly.
  useEffect(() => {
    const show = Keyboard.addListener('keyboardDidShow', (e) => setKb(e.endCoordinates.height));
    const hide = Keyboard.addListener('keyboardDidHide', () => setKb(0));
    return () => { show.remove(); hide.remove(); };
  }, []);

  useEffect(() => {
    Animated.timing(a, {
      toValue: visible ? 1 : 0,
      duration: visible ? 280 : 200,
      easing: Easing.bezier(0.32, 0.72, 0, 1),
      useNativeDriver: true,
    }).start();
  }, [visible, a]);

  return (
    <Modal visible={visible} transparent animationType="none" onRequestClose={onClose} statusBarTranslucent>
      <Animated.View style={{ flex: 1, backgroundColor: c.scrim, opacity: a }}>
        <Pressable style={{ flex: 1 }} onPress={onClose} accessibilityLabel="Close" />
      </Animated.View>
      <Animated.View
        style={{
          position: 'absolute', left: 0, right: 0, bottom: 0,
          backgroundColor: c.bgElevated,
          borderTopLeftRadius: radius.xl, borderTopRightRadius: radius.xl,
          paddingBottom: (kb ? kb + sp.lg : insets.bottom + sp.lg),
          maxHeight: kb ? '92%' : '82%',
          transform: [{ translateY: a.interpolate({ inputRange: [0, 1], outputRange: [600, 0] }) }],
        }}
      >
        <View style={{ alignItems: 'center', paddingTop: sp.sm }}>
          <View style={{ width: 36, height: 5, borderRadius: 3, backgroundColor: c.faint }} />
        </View>
        <View
          style={{
            flexDirection: 'row', alignItems: 'center',
            paddingHorizontal: sp.lg, paddingVertical: sp.md,
          }}
        >
          <Text variant="title3" style={{ flex: 1 }}>{title}</Text>
          <Press onPress={onClose} style={{ padding: sp.sm }} hitSlop={10} accessibilityRole="button" accessibilityLabel="Close">
            <View
              style={{
                width: 30, height: 30, borderRadius: 15, backgroundColor: c.fill,
                alignItems: 'center', justifyContent: 'center',
              }}
            >
              <Icon name="close" size={16} color={c.mute} />
            </View>
          </Press>
        </View>
        <ScrollView keyboardShouldPersistTaps="handled">{children}</ScrollView>
      </Animated.View>
    </Modal>
  );
}

// Shown when a tab has nothing to display yet, so the screen is never just blank.
export function Empty({ icon = 'leaf', title, body, action }) {
  const c = useTheme();
  return (
    <View style={{ alignItems: 'center', paddingHorizontal: sp.xxl, paddingVertical: sp.huge }}>
      <View
        style={{
          width: 72, height: 72, borderRadius: 36, backgroundColor: c.fill,
          alignItems: 'center', justifyContent: 'center', marginBottom: sp.lg,
        }}
      >
        <Icon name={icon} size={34} color={c.mute} />
      </View>
      <Text variant="title3" center>{title}</Text>
      {!!body && <Text variant="subhead" color={c.mute} center style={{ marginTop: sp.sm }}>{body}</Text>}
      {!!action && <View style={{ marginTop: sp.xl }}>{action}</View>}
    </View>
  );
}

// A settings row carrying a switch instead of a chevron.
export function ToggleRow({ label, hint, icon, iconBg, value, onChange }) {
  const c = useTheme();
  return (
    <Row
      icon={icon}
      iconBg={iconBg}
      align={hint ? 'top' : 'center'}
      right={
        <Switch
          value={value}
          onValueChange={(v) => { feedback.select(); onChange(v); }}
          trackColor={{ true: c.tint, false: c.fill }}
          thumbColor="#fff"
          accessibilityLabel={label}
        />
      }
    >
      <Text variant="body">{label}</Text>
      {!!hint && <Text variant="footnote" color={c.mute} style={{ marginTop: 2 }}>{hint}</Text>}
    </Row>
  );
}

// A small status pill — "Example", confidence, problem kind.
export function Badge({ label, tone, icon }) {
  const c = useTheme();
  const fg = tone || c.tint;
  return (
    <View
      style={{
        flexDirection: 'row', alignItems: 'center',
        alignSelf: 'flex-start', borderRadius: radius.pill, maxWidth: '100%',
        paddingHorizontal: sp.md, paddingVertical: 5,
        backgroundColor: c.mode === 'dark' ? c.fill : fg + '1A',
      }}
    >
      {!!icon && <View style={{ marginRight: 5 }}><Icon name={icon} size={13} color={fg} /></View>}
      <Text variant="caption" color={fg} style={{ fontWeight: '600' }} numberOfLines={1}>{label}</Text>
    </View>
  );
}

/* ─────────────────────────── links and charts ─────────────────────────── */

// A list of outside resources. Every one opens in the browser, and the host is
// shown so a farmer can see where a tap is about to send them before it does.
export function LinkList({ links, title = 'Useful links' }) {
  const c = useTheme();
  if (!links?.length) return null;
  const host = (url) => String(url).replace(/^https?:\/\//, '').split('/')[0];
  return (
    <>
      <SectionTitle>{title}</SectionTitle>
      <Group>
        {links.map((l) => (
          <Row
            key={l.url}
            icon="doc"
            iconBg={c.tint}
            align="top"
            onPress={() => { feedback.tap(); Linking.openURL(l.url).catch(() => {}); }}
          >
            <Text variant="body">{l.title}</Text>
            {!!l.what && (
              <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }}>{l.what}</Text>
            )}
            <Text variant="caption" color={c.faint} style={{ marginTop: 3 }}>{host(l.url)}</Text>
          </Row>
        ))}
      </Group>
    </>
  );
}

// A phone number worth more than any web page when something is going wrong today.
export function CallCard({ title, number, what }) {
  const c = useTheme();
  return (
    <Press
      onPress={() => { feedback.tap(); Linking.openURL('tel:' + String(number).replace(/[^0-9+]/g, '')).catch(() => {}); }}
      style={{
        marginHorizontal: sp.lg, padding: sp.lg,
        backgroundColor: c.tintSoft, borderRadius: radius.lg,
        flexDirection: 'row', alignItems: 'center',
      }}
      accessibilityRole="button"
      accessibilityLabel={`Call ${title} on ${number}`}
    >
      <View
        style={{
          width: 38, height: 38, borderRadius: 19, backgroundColor: c.tint,
          alignItems: 'center', justifyContent: 'center',
        }}
      >
        <Icon name="chat" size={19} color={c.onTint} filled />
      </View>
      <View style={{ flex: 1, marginLeft: sp.md }}>
        <Text variant="headline" color={c.mode === 'dark' ? c.ink : c.tint}>{title}</Text>
        <Text variant="footnote" color={c.mute} style={{ marginTop: 1 }}>{what}</Text>
      </View>
      <Text variant="headline" color={c.tint}>{number}</Text>
    </Press>
  );
}

// A horizontal bar chart drawn from Views. Values are normalised against the
// largest, so it shows relative standing — which is all a comparison needs.
export function Bars({ data, unit = '', color }) {
  const c = useTheme();
  if (!data?.length) return null;
  const max = Math.max(...data.map((d) => Math.abs(d.value) || 0), 1);
  return (
    <View style={{ gap: sp.md }}>
      {data.map((d, i) => (
        <View key={d.label + i}>
          <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 5 }}>
            <Text variant="subhead" style={{ flex: 1 }} numberOfLines={1}>{d.label}</Text>
            <Text variant="subhead" color={d.highlight ? c.tint : c.mute} style={{ fontWeight: '600' }}>
              {d.display ?? (d.value + unit)}
            </Text>
          </View>
          <View style={{ height: 8, borderRadius: 4, backgroundColor: c.fill, overflow: 'hidden' }}>
            <View
              style={{
                width: `${Math.max(3, (Math.abs(d.value) / max) * 100)}%`,
                height: 8, borderRadius: 4,
                backgroundColor: d.highlight ? (color || c.tint) : c.faint,
              }}
            />
          </View>
        </View>
      ))}
    </View>
  );
}

// Twelve months across the screen, with the sowing and harvest windows marked.
// A grower can see "can I start this now?" without reading a sentence.
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function CalendarStrip({ sow = [], harvest = [], note }) {
  const c = useTheme();
  const norm = (list) => (list || []).map((m) => String(m).slice(0, 3).toLowerCase());
  const sowSet = norm(sow);
  const harvestSet = norm(harvest);
  if (!sowSet.length && !harvestSet.length) return null;
  const now = new Date().getMonth();

  return (
    <>
      <SectionTitle>Sowing and harvest</SectionTitle>
      <View style={{ marginHorizontal: sp.lg }}>
        <View style={{ flexDirection: 'row', gap: 2 }}>
          {MONTHS.map((m, i) => {
            const key = m.toLowerCase();
            const isSow = sowSet.includes(key);
            const isHarvest = harvestSet.includes(key);
            const bg = isSow && isHarvest ? c.sun : isSow ? c.tint : isHarvest ? c.soil || c.sun : c.fill;
            return (
              <View key={m} style={{ flex: 1, alignItems: 'center' }}>
                <View
                  style={{
                    width: '100%', height: 34, borderRadius: 5,
                    backgroundColor: isSow || isHarvest ? bg : c.fill,
                    borderWidth: i === now ? 2 : 0, borderColor: c.ink,
                  }}
                />
                <Text
                  variant="caption"
                  color={i === now ? c.ink : c.mute}
                  style={{ marginTop: 4, fontSize: 9, fontWeight: i === now ? '700' : '400' }}
                >
                  {m[0]}
                </Text>
              </View>
            );
          })}
        </View>
        <View style={{ flexDirection: 'row', gap: sp.lg, marginTop: sp.md, flexWrap: 'wrap' }}>
          {!!sowSet.length && <Key color={c.tint} label="Sow or plant" />}
          {!!harvestSet.length && <Key color={c.sun} label="Harvest" />}
          <Key color={c.fill} label="This month is outlined" border />
        </View>
        {!!note && (
          <Text variant="footnote" color={c.mute} style={{ marginTop: sp.md }}>{note}</Text>
        )}
      </View>
    </>
  );
}

function Key({ color, label, border }) {
  const c = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center' }}>
      <View
        style={{
          width: 12, height: 12, borderRadius: 3, backgroundColor: color,
          borderWidth: border ? 1.5 : 0, borderColor: c.ink, marginRight: 6,
        }}
      />
      <Text variant="caption" color={c.mute}>{label}</Text>
    </View>
  );
}

// Videos are offered as searches, never as links. A specific video URL goes dead or
// was never real; a search phrase always lands somewhere useful, and it lets the
// farmer pick a channel in a language and accent they actually follow.
export function VideoList({ videos, title = 'Watch how it is done' }) {
  const c = useTheme();
  const list = (videos || []).filter((v) => v?.search);
  if (!list.length) return null;
  const open = (q) =>
    Linking.openURL('https://www.youtube.com/results?search_query=' + encodeURIComponent(q)).catch(() => {});

  return (
    <>
      <SectionTitle>{title}</SectionTitle>
      <View style={{ marginHorizontal: sp.lg, gap: sp.sm }}>
        {list.map((v, i) => (
          <View key={i} style={{ backgroundColor: c.card, borderRadius: radius.lg, padding: sp.lg }}>
            <View style={{ flexDirection: 'row', alignItems: 'flex-start' }}>
              <View
                style={{
                  width: 44, height: 32, borderRadius: 6, marginRight: sp.md,
                  backgroundColor: c.fill, alignItems: 'center', justifyContent: 'center',
                }}
              >
                {/* A play triangle, built the same way as the other glyphs. */}
                <View
                  style={{
                    width: 0, height: 0,
                    borderTopWidth: 7, borderBottomWidth: 7, borderLeftWidth: 12,
                    borderTopColor: 'transparent', borderBottomColor: 'transparent',
                    borderLeftColor: c.bad, marginLeft: 3,
                  }}
                />
              </View>
              <Text variant="callout" style={{ flex: 1 }}>{v.title || v.search}</Text>
            </View>
            <View style={{ flexDirection: 'row', gap: sp.sm, marginTop: sp.md }}>
              <Button title="Search" kind="secondary" onPress={() => { feedback.tap(); open(v.search); }} style={{ flex: 1 }} />
              {!!v.search_local && (
                <Button
                  title="In your language"
                  kind="secondary"
                  onPress={() => { feedback.tap(); open(v.search_local); }}
                  style={{ flex: 1 }}
                />
              )}
            </View>
          </View>
        ))}
      </View>
      <Caption>
        These open a YouTube search rather than one chosen video, so you can pick a channel you
        trust — and so a link can never be dead or made up.
      </Caption>
    </>
  );
}

// Type a name, press add, and it becomes a tag. Replaces the fixed pick-lists the
// app used to ship: a farmer in Punjab and one in Kerala should not be handed the
// same six crops to choose from, and nobody should be stuck if their crop is not
// on somebody else's list.
export function TagInput({ values = [], onChange, placeholder, label, hint }) {
  const c = useTheme();
  const [text, setText] = useState('');

  const add = () => {
    const v = text.trim();
    if (!v) return;
    if (!values.some((x) => x.toLowerCase() === v.toLowerCase())) {
      feedback.select();
      onChange([...values, v]);
    }
    setText('');
  };

  return (
    <View>
      {!!label && (
        <Text variant="footnote" color={c.mute} style={{ marginBottom: 6, marginLeft: sp.xs }}>{label}</Text>
      )}
      <View style={{ flexDirection: 'row', gap: sp.sm }}>
        <Field
          value={text}
          onChangeText={setText}
          placeholder={placeholder}
          autoCapitalize="words"
          returnKeyType="done"
          onSubmitEditing={add}
          style={{ flex: 1 }}
        />
        <Button title="Add" kind="secondary" onPress={add} disabled={!text.trim()} full={false} />
      </View>
      {!!hint && <Caption style={{ marginHorizontal: sp.xs }}>{hint}</Caption>}

      {values.length > 0 && (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: sp.sm, marginTop: sp.md }}>
          {values.map((v) => (
            <Press
              key={v}
              onPress={() => { feedback.select(); onChange(values.filter((x) => x !== v)); }}
              style={{
                flexDirection: 'row', alignItems: 'center',
                paddingLeft: sp.lg, paddingRight: sp.md, minHeight: 38,
                borderRadius: radius.pill, backgroundColor: c.tint,
              }}
              accessibilityRole="button"
              accessibilityLabel={`Remove ${v}`}
            >
              <Text variant="subhead" color={c.onTint} style={{ fontWeight: '600' }}>{v}</Text>
              <View style={{ marginLeft: sp.sm }}>
                <Icon name="close" size={13} color={c.onTint} />
              </View>
            </Press>
          ))}
        </View>
      )}
    </View>
  );
}

// Content fades and rises slightly on mount. Used once per screen body, never
// on individual rows — staggered entrances get tiring on a tool people use daily.
export function Appear({ children, delay = 0, style }) {
  const a = useAnimated(0);
  useEffect(() => {
    Animated.timing(a, {
      toValue: 1, duration: 320, delay,
      easing: Easing.bezier(0.33, 1, 0.68, 1), useNativeDriver: true,
    }).start();
  }, [a, delay]);
  return (
    <Animated.View
      style={[
        style,
        { opacity: a, transform: [{ translateY: a.interpolate({ inputRange: [0, 1], outputRange: [10, 0] }) }] },
      ]}
    >
      {children}
    </Animated.View>
  );
}

export { Icon, sp, radius, type, lift, Platform };
