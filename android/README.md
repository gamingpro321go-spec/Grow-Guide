# Grow guide – Android app

Type any plant, tree or crop and get:
- minerals needed at each growth stage, with organic sources and **plants that supply each mineral**
- water and care tasks per stage
- likely diseases, pests and deficiencies, with organic treatment first
- tips for more growth and mistakes to avoid
- an **Ask** tab to clear doubts, with **camera or gallery photos** of a sick plant

Answers come from Claude, using **your own Claude API key** (stored only on the phone).
A built-in coconut example (TNAU data) works without a key.

Built with Expo SDK 58 (React Native 0.88).

---

## 1. What you need

- A computer with **Node.js 20 or newer** (https://nodejs.org)
- An Android phone
- A **Claude API key** from https://console.anthropic.com (add a little credit; each guide costs a few rupees' worth of tokens)
- A free **Expo account** (https://expo.dev/signup) — only for building the APK

## 2. Try it on your phone (no build needed)

```bash
cd growguide-android
npm install
npx expo start
```

Install **Expo Go** from the Play Store, scan the QR code shown in the terminal, and the app opens.
Go to **Settings**, paste your API key, tap **Save**, then search a plant.

## 3. Build an installable APK

The `android/` folder is generated — never edit it by hand. Recreate it any time with
`npx expo prebuild -p android` (see the warning under "Signing" below if you do).

### On this computer (no Expo account needed)

Needs the Android SDK (platform 36 + build-tools 36) and JDK 21.

```bash
npx expo prebuild -p android     # only if android/ is missing
cd android
./gradlew assembleRelease
```

The APK lands at `android/app/build/outputs/apk/release/app-release.apk`.
Copy it to your phone and install it (allow "install unknown apps" when asked).

Install straight onto a phone plugged in with USB debugging on:

```bash
adb install -r android/app/build/outputs/apk/release/app-release.apk
```

### In the cloud instead

```bash
npx eas-cli@latest login
npx eas-cli@latest build -p android --profile preview
```

For the Play Store later, use `--profile production` (makes an `.aab`).

### If you build on Windows

React Native's C++ codegen produces file paths around 348 characters long. The
ninja that ships inside the Android SDK's CMake 3.22.1 is version 1.10.2, which
refuses anything over 260 characters, so the build stops at
`:app:buildCMakeRelWithDebInfo` with:

```
ninja: error: Stat(...ComponentDescriptors.cpp.o): Filename longer than 260 characters
```

Moving the project to a shorter folder does **not** fix it — even `S:\g` only
gets the path down to about 277 characters. You need a newer ninja:

1. Turn on Windows long paths if it is off (admin PowerShell, then reboot):
   `Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' LongPathsEnabled 1`
2. Copy `%LOCALAPPDATA%\Android\Sdk\cmake\3.22.1` to `../.toolchain/cmake`.
3. Download [ninja 1.12.1](https://github.com/ninja-build/ninja/releases) and
   overwrite `../.toolchain/cmake/bin/ninja.exe` with it.
4. Point the build at that copy in `android/local.properties`:

   ```
   sdk.dir=C\:/Users/<you>/AppData/Local/Android/Sdk
   cmake.dir=S\:/Agri-Guide/.toolchain/cmake
   ```

Use forward slashes there. `local.properties` is a Java properties file, so a
backslash is an escape character and a path written `C:\Users\...` is read as a
broken path and the build fails while configuring `:app`.

The Android SDK's own copy of ninja is left alone on purpose — it is shared with
every other Android project on this machine. `.toolchain/` sits outside this
project, so a fresh clone on another Windows machine needs these steps again.
Linux, macOS and `eas build` are unaffected.

### Signing

`credentials/` holds the release key this APK is signed with.
**Back that folder up.** If you lose it you cannot ship an update to anyone who
already installed the app — Android will refuse it as a different app.
It is listed in `.gitignore`, so it is never committed.

`android/app/build.gradle` is patched to read that key. `expo prebuild --clean`
rewrites that file and drops the patch — the build still works (it falls back to
the debug key) but the APK is then signed with a throwaway key. Re-apply the
`signingConfigs.release` block if that happens.

## 4. Files

| File | What it does |
|---|---|
| `App.js` | All screens: Guide, Stages, Problems, Ask, Settings |
| `src/api.js` | Calls the Claude Messages API, parses the JSON guide, adds photos |
| `src/prompts.js` | The instructions sent to Claude (edit these to change what the guide covers) |
| `src/example.js` | Built-in coconut example from TNAU recommendations |
| `src/store.js` | Saves the key in the phone keystore, and prefs + the last guide in app storage |
| `app.json` | App name, package id `com.suriya.growguide`, camera permission text |
| `eas.json` | Build profiles (`preview` = APK) |
| `credentials/` | Release signing key (not in git — back it up) |
| `android/` | Generated native project (not in git) |

## 5. Ideas for the next version (good tasks for Claude Code)

- Save every guide offline, not just the most recent one
- Your own verified plant database (start from the "Manure inventor's data book" sheet)
- Enter your soil test results so advice fits your land
- Tamil language option
- Reminders for feeding and watering dates per stage

## Important

AI advice can be wrong for your exact soil, variety or local pests. The app never gives chemical doses —
check any spray product and dose with your local KVK or agriculture officer.

Don't share your built APK with your API key saved in it — the key lives in phone storage, not in the APK,
so others who install your APK must enter their own key.
