import { useCallback, useEffect, useRef, useState } from 'react';
import { BackHandler, Keyboard, StyleSheet, View, useColorScheme } from 'react-native';
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { callModel, currentModel, parseJson, DEFAULT_MODEL } from './src/api';
import { GUIDE_SYSTEM, guidePrompt, livestockPrompt } from './src/prompts';
import { secret, store } from './src/store';
import { DEFAULT_LOC } from './src/constants';
import { EMPTY, profileStore } from './src/profile';
import { DOMAIN, domainOf } from './src/domains';
import { feedback, initFeedback } from './src/feedback';
import { Icon, Press, Text, ThemeProvider, radius, sp, useTheme } from './src/ui/kit';
import { SignIn, Welcome } from './src/screens/Welcome';
import { Home } from './src/screens/Home';
import { Stages } from './src/screens/Stages';
import { Problems } from './src/screens/Problems';
import { Ask } from './src/screens/Ask';
import { Profile } from './src/screens/Profile';
import { Settings } from './src/screens/Settings';
import { Schemes } from './src/screens/Schemes';
import { Choose } from './src/screens/Choose';
import { Tools } from './src/screens/Tools';
import { Breeding } from './src/screens/Breeding';
import { Research } from './src/screens/Research';
import { Knowledge } from './src/screens/Knowledge';

// Five tabs is the most a thumb can hit reliably, so Settings is reached from
// Profile and Schemes from the nav bar rather than either taking a slot.
//
// The two middle tabs are named by the domain: a goat keeper gets Care and Health
// where a grower gets Stages and Problems, and the Research part replaces them with
// its own single screen.
function tabsFor(domain) {
  const d = domainOf(domain);
  if (domain === 'research') {
    return [
      { key: 'home', label: 'Study', icon: 'flask' },
      { key: 'ask', label: 'Ask', icon: 'chat' },
      { key: 'profile', label: 'Profile', icon: 'person' },
    ];
  }
  return [
    { key: 'home', label: 'Home', icon: d.icon },
    { key: 'stages', label: d.stagesTab, icon: 'stages' },
    { key: 'problems', label: d.problemsTab, icon: 'alert' },
    { key: 'ask', label: 'Ask', icon: 'chat' },
    { key: 'profile', label: 'Profile', icon: 'person' },
  ];
}

// Where each provider's key and model are kept. Claude uses the original, unprefixed
// names so anyone upgrading keeps the key they already saved.
const BLANK_GUIDE = { plant: '', facts: {}, stages: [], problems: [] };

const KEY_SLOT = { claude: 'apiKey', gemini: 'apiKeyGemini' };
const MODEL_SLOT = { claude: 'model', gemini: 'modelGemini' };

export default function App() {
  return (
    <SafeAreaProvider>
      <ThemeProvider>
        <Root />
      </ThemeProvider>
    </SafeAreaProvider>
  );
}

function Root() {
  const c = useTheme();
  const scheme = useColorScheme();

  const [ready, setReady] = useState(false);
  const [gate, setGate] = useState('loading'); // 'loading' | 'welcome' | 'signin' | 'choose' | 'app'
  const [profile, setProfile] = useState(EMPTY);

  const [tab, setTab] = useState('home');
  const [overlay, setOverlay] = useState(null); // 'settings' | 'schemes' | 'tools' | 'breeding' | null

  // Each domain keeps its own guide, search box and history, so switching from a
  // crop to a goat and back does not lose where you were.
  const [domain, setDom] = useState('farming');
  const [guides, setGuides] = useState({ farming: null, livestock: null });
  const [study, setStudyState] = useState(null);
  // A study costs the farmer real credit, so it is kept on the phone rather than
  // lost the moment they switch away.
  const setStudy = useCallback((next) => {
    setStudyState((prev) => {
      const value = typeof next === 'function' ? next(prev) : next;
      store.set('lastStudy', value);
      return value;
    });
  }, []);

  // Both parts start genuinely empty. Nothing is pre-loaded, so the first thing a
  // farmer sees is their own land being asked about rather than someone else's crop.
  const guide = guides[domain] || BLANK_GUIDE;
  const hasGuide = !!guides[domain];
  const [plant, setPlant] = useState('');
  const [loc, setLoc] = useState(DEFAULT_LOC);
  const [soil, setSoil] = useState('Not sure');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  // History is per part of the app: a tomato has no business appearing in the
  // list of animals to switch to.
  const [recents, setRecents] = useState({ farming: [], livestock: [] });
  const recent = recents[domain] || [];
  const [chat, setChat] = useState([]);
  const [schemes, setSchemes] = useState(null);
  // Suggestions are per domain and worth keeping while the app is open.
  const [ideas, setIdeas] = useState(null);

  // Each provider keeps its own key and model, so switching between them never
  // throws away the key you already entered for the other.
  const [provider, setProv] = useState('claude');
  const [keys, setKeys] = useState({ claude: '', gemini: '' });
  const [models, setModels] = useState({ ...DEFAULT_MODEL });

  const apiKey = keys[provider] || '';
  const model = models[provider] || DEFAULT_MODEL[provider];

  const job = useRef(null); // AbortController for the guide request in flight

  useEffect(() => {
    (async () => {
      const [prov, kC, kG, mC, mG, prefs, saved, prof] = await Promise.all([
        secret.get('provider'),
        secret.get('apiKey'),
        secret.get('apiKeyGemini'),
        secret.get('model'),
        secret.get('modelGemini'),
        store.get('prefs', null),
        store.get('lastGuide', null),
        profileStore.load(),
        initFeedback(),
      ]);
      const [savedDomain, savedStudy] = await Promise.all([
        store.get('domain', 'farming'),
        store.get('lastStudy', null),
      ]);
      if (savedStudy?.ideas?.length) setStudy(savedStudy);
      setDom(DOMAIN[savedDomain] ? savedDomain : 'farming');

      setProv(prov === 'gemini' ? 'gemini' : 'claude');
      setKeys({ claude: kC || '', gemini: kG || '' });
      setModels({
        claude: currentModel('claude', mC),
        gemini: currentModel('gemini', mG),
      });
      setProfile(prof);

      if (prefs) {
        setLoc(prefs.loc || prof.district || DEFAULT_LOC);
        setSoil(prefs.soil || prof.soil || 'Not sure');
        // Older installs saved a single flat list, which was all farming.
        setRecents(Array.isArray(prefs.recent)
          ? { farming: prefs.recent, livestock: [] }
          : { farming: [], livestock: [], ...(prefs.recent || {}) });
      } else {
        // First run — seed the search from what onboarding collected.
        setLoc(prof.district || DEFAULT_LOC);
        setSoil(prof.soil || 'Not sure');
      }

      // The last guide is kept so the app still opens with something when offline.
      if (saved?.guide?.plant && Array.isArray(saved.guide.stages)) {
        setGuides((g) => ({ ...g, [saved.domain || 'farming']: saved.guide }));
        setPlant(saved.guide.plant);
      }

      setGate(prof.onboarded ? 'signin' : 'welcome');
      setReady(true);
    })();
  }, []);

  // Stop a request that is still running if the app goes away.
  useEffect(() => () => job.current?.abort(), []);

  // Android's back button should walk back through the app before it leaves it:
  // close Settings, then return to Home, and only then let the system exit.
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (overlay) { setOverlay(null); return true; }
      if (tab !== 'home') { setTab('home'); return true; }
      if (gate === 'app') { setGate('choose'); return true; }
      return false;
    });
    return () => sub.remove();
  }, [overlay, tab, gate]);

  const go = useCallback((name) => {
    Keyboard.dismiss();
    if (
      name === 'settings' || name === 'schemes' || name === 'tools'
      || name === 'breeding' || name === 'knowledge'
    ) {
      return setOverlay(name);
    }
    setOverlay(null);
    setTab(name);
  }, []);

  async function search(name) {
    const p = (name ?? plant).trim();
    if (!p || busy) return;
    Keyboard.dismiss();
    setPlant(p);
    setErr('');
    setBusy(true);
    const ctrl = new AbortController();
    job.current = ctrl;
    try {
      // Crops and animals share a JSON shape, so only the prompt differs here.
      const ask = domain === 'livestock' ? livestockPrompt : guidePrompt;
      const { text, truncated } = await callModel({
        provider, apiKey, model, system: GUIDE_SYSTEM,
        maxTokens: 8000, timeoutMs: 120000, controller: ctrl,
        messages: [{ role: 'user', text: ask(p, loc, soil === 'Not sure' ? '' : soil, profile) }],
      });
      const g = parseJson(text, truncated);
      if (!Array.isArray(g.stages) || !g.stages.length) {
        throw new Error('No stages came back for that name. Check the spelling and try again.');
      }
      setGuides((prev) => ({ ...prev, [domain]: g }));
      setChat([]);
      setTab('home');
      // Store the name the guide came back with, not the raw query — a typo or a
      // long phrase should not become a permanent shortcut.
      const name = (g.plant || p).trim();
      const r = [name, ...(recents[domain] || []).filter((x) => x !== name)].slice(0, 8);
      const nextRecents = { ...recents, [domain]: r };
      setRecents(nextRecents);
      store.set('prefs', { loc, soil, recent: nextRecents });
      setPlant(name);
      store.set('lastGuide', { guide: g, domain, savedAt: Date.now() });
      feedback.success();
    } catch (e) {
      const msg = e?.message || 'Something went wrong. Try again.';
      if (msg !== 'Cancelled.') { setErr(msg); feedback.error(); }
      if (!apiKey) setOverlay('settings');
    } finally {
      job.current = null;
      setBusy(false);
    }
  }

  // Switching part of the app resets where you are inside it, so Livestock never
  // opens on a crop's stage list.
  function switchDomain(next) {
    setDom(next);
    setErr('');
    setIdeas(null);
    setPlant('');
    setTab('home');
    setChat([]);
    store.set('domain', next);
  }

  async function saveProfile(p) {
    setProfile(p);
    await profileStore.save(p);
    // Keep the search location in step with the farm, which is what people expect
    // after editing their district.
    if (p.district) setLoc(p.district);
    if (p.soil) setSoil(p.soil);
  }

  async function switchProvider(next) {
    setProv(next);
    setErr('');
    await secret.set('provider', next);
  }

  async function saveCredentials(forProvider, key, mdl) {
    setKeys((k) => ({ ...k, [forProvider]: key }));
    setModels((m) => ({ ...m, [forProvider]: mdl }));
    await secret.set(KEY_SLOT[forProvider], key);
    await secret.set(MODEL_SLOT[forProvider], mdl);
  }

  if (!ready) return <View style={{ flex: 1, backgroundColor: c.bg }} />;

  if (gate === 'welcome') {
    return (
      <>
        <StatusBar style={scheme === 'dark' ? 'light' : 'dark'} />
        <Welcome
          initial={profile}
          onDone={async (p) => {
            await saveProfile(p);
            feedback.success();
            setGate('choose');
          }}
        />
      </>
    );
  }

  if (gate === 'signin') {
    return (
      <>
        <StatusBar style={scheme === 'dark' ? 'light' : 'dark'} />
        <SignIn
          profile={profile}
          onContinue={() => setGate('choose')}
          onSwitch={() => setGate('welcome')}
        />
      </>
    );
  }

  if (gate === 'choose') {
    return (
      <>
        <StatusBar style={scheme === 'dark' ? 'light' : 'dark'} />
        <Choose
          profile={profile}
          onPick={(key) => {
            switchDomain(key);
            setGate('app');
          }}
        />
      </>
    );
  }

  const screens = {
    home: domain === 'research' ? (
      <Research
        {...{ profile, provider, apiKey, model, study, setStudy, go,
              onExit: () => setGate('choose') }}
      />
    ) : (
      <Home
        {...{ guide, hasGuide, busy, err, search,
              cancel: () => job.current?.abort(), recent, apiKey,
              profile, plant, setPlant, loc, setLoc, soil, setSoil, go,
              domain, onExit: () => setGate('choose'),
              provider, model, ideas, setIdeas }}
      />
    ),
    // Keyed on domain + subject: a new guide remounts these, resetting the selected
    // stage and the problem filter to the top.
    stages: <Stages key={domain + guide.plant} guide={guide} domain={domain} go={go} />,
    problems: <Problems key={domain + guide.plant} guide={guide} domain={domain} go={go} />,
    ask: <Ask {...{ guide, loc, provider, apiKey, model, chat, setChat, go, domain, profile }} />,
    profile: (
      <Profile
        profile={profile}
        onSave={saveProfile}
        onReset={async () => {
          await profileStore.clear();
          setProfile(EMPTY);
          setGate('welcome');
        }}
        recent={recent}
        guide={guide}
        domain={domain}
        go={go}
      />
    ),
  };

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <StatusBar style={scheme === 'dark' ? 'light' : 'dark'} />
      <View style={{ flex: 1 }}>{screens[tab]}</View>

      <TabBar tab={tab} onChange={go} domain={domain} />

      {overlay === 'tools' && (
        <View style={StyleSheet.absoluteFill}>
          <Tools domain={domain} onBack={() => setOverlay(null)} />
        </View>
      )}

      {overlay === 'breeding' && (
        <View style={StyleSheet.absoluteFill}>
          <Breeding guide={guide} go={go} onBack={() => setOverlay(null)} />
        </View>
      )}

      {overlay === 'schemes' && (
        <View style={StyleSheet.absoluteFill}>
          <Schemes
            profile={profile}
            provider={provider}
            apiKey={apiKey}
            model={model}
            result={schemes}
            setResult={setSchemes}
            go={go}
            onBack={() => setOverlay(null)}
          />
        </View>
      )}

      {overlay === 'knowledge' && (
        <View style={StyleSheet.absoluteFill}>
          <Knowledge onBack={() => setOverlay(null)} />
        </View>
      )}

      {overlay === 'settings' && (
        <View style={StyleSheet.absoluteFill}>
          <Settings
            provider={provider}
            onProvider={switchProvider}
            keys={keys}
            models={models}
            onSave={saveCredentials}
            err={err}
            onBack={() => setOverlay(null)}
          />
        </View>
      )}
    </View>
  );
}

// The tab bar carries the whole app's navigation, so it gets real estate: a 25pt
// icon over a label that is always legible, and the gesture inset added underneath
// rather than eaten into. The selected tab sits in a tinted pill, which reads at a
// glance in sunlight far better than a colour change on its own.
function TabBar({ tab, onChange, domain }) {
  const c = useTheme();
  const insets = useSafeAreaInsets();
  const tabs = tabsFor(domain);
  return (
    <View
      style={{
        flexDirection: 'row',
        backgroundColor: c.bgElevated,
        borderTopWidth: StyleSheet.hairlineWidth,
        borderTopColor: c.line,
        paddingTop: sp.sm,
        paddingHorizontal: sp.xs,
        paddingBottom: Math.max(insets.bottom, sp.md),
        // Same reason as the nav bar: elevated cards in the screen above would
        // otherwise draw over this on Android.
        zIndex: 10, elevation: 10,
      }}
    >
      {tabs.map((t) => {
        const on = tab === t.key;
        return (
          <Press
            key={t.key}
            onPress={() => { feedback.select(); onChange(t.key); }}
            dim={false}
            scaleTo={0.92}
            style={{ flex: 1, alignItems: 'center', paddingVertical: 2 }}
            accessibilityRole="tab"
            accessibilityLabel={t.label}
            accessibilityState={{ selected: on }}
          >
            <View
              style={{
                width: 58, height: 32, borderRadius: radius.pill,
                alignItems: 'center', justifyContent: 'center',
                backgroundColor: on ? c.tintSoft : 'transparent',
              }}
            >
              <Icon name={t.icon} size={24} color={on ? c.tint : c.mute} filled={on} />
            </View>
            <Text
              variant="caption"
              color={on ? c.tint : c.mute}
              numberOfLines={1}
              style={{ marginTop: 4, fontSize: 11, lineHeight: 14, fontWeight: on ? '600' : '400' }}
            >
              {t.label}
            </Text>
          </Press>
        );
      })}
    </View>
  );
}
