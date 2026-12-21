# What the Farmer Actually Sees

*The GrowGuide Android client, from its code and its live endpoints*  
Track: GrowGuide Farmer App

## Opening

This track is for product and support staff who need to understand the farmer's experience. Everything here comes from the application's source and from live responses, because the app could not be run on a device during this build.

## 1. Two ways the app answers

The app has a paid path and a free path. The paid path answers through a model provider using the grower's own API key. The free path queries Foundry directly, needs no key at all, and answers only from material the server has collected and cleared, with citations.

On screen:

- Model provider path: needs the grower's own key
- Foundry path: no credential anywhere in the app
- Foundry answers cite their sources; the model path does not

> No credential is involved in the Foundry path, so there is nothing an APK could leak.

## 2. The three endpoints it calls

The app calls mobile slash ask for questions, mobile slash sources for attributions, and mobile slash version to check compatibility. All three are unauthenticated by design and serve only redistributable, human-verified material. All three returned 200 during this build.

On screen:

- /api/v1/mobile/ask
- /api/v1/mobile/sources
- /api/v1/mobile/version
- Verified live: all 200, no authentication

## 3. How an answer is displayed

When the server answers in extractive mode, the app tells the farmer so, with the words: quoted directly from the sources below, not rewritten. Citations are then listed and numbered beneath the answer.

On screen:

- Extractive answers are labelled as quotes, not rewrites
- Citations numbered [1], [2] under the answer
- Each citation carries document, source and page

> The farmer can see which organisation published the figure they are about to act on.

## 4. Offline knowledge packages

A knowledge package is a single SQLite file built by Foundry. The app asks the server which packages exist, downloads one, verifies its SHA-256 checksum, checks the schema, and then searches it with no network at all. Only a public read-only file is downloaded.

On screen:

- catalogue, install, offline search, uninstall
- SHA-256 verified before it is swapped in
- No server credential ever reaches the phone

> Verified live: the catalogue endpoint returns 200 with zero packages, because none has been published yet.

## 5. Languages, and the honest limit

The server reports fifteen languages with vernacular names, including Tamil, Hindi and Telugu. Tamil holds forty one names. But there is no translation pipeline anywhere in this platform, so Tamil agricultural guidance can only come from sources that already publish in Tamil.

On screen:

- Tamil names present and correctly encoded
- Tamil guidance content: none yet
- The main Tamil source is permission-blocked

> Do not promise bilingual coverage. The species names are Tamil; the advice is not.

## 6. How new knowledge reaches an existing user

Online answers are live, so a newly published claim is available immediately on the next question. Offline packages are versioned files, so a farmer gets new content by installing a newer package. Neither requires a new version of the application.

On screen:

- Online: immediate, no app update
- Offline: install a newer package file
- Version endpoint declares schema compatibility
