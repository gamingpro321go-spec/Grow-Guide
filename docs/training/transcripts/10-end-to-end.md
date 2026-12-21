# From Agricultural Research to an Indian Farmer's Smartphone

*The complete GrowGuide journey, with the stages that do not yet work*  
Track: End to end

## Opening

This is the whole journey, followed on one real document. Where a stage does not work yet, this video says so rather than skipping it.

## 1. 1. Discover the source

The example is CGSpace, the CGIAR research repository. It was chosen because it publishes agricultural research about India and exposes a per-item licence field that can actually be checked.

On screen:

- Repository with India-relevant crop research
- Per-item licence exposed through its API
- Status: PASS

## 2. 2. Verify the licence, per document

Items were checked one at a time. One hundred and forty five were Creative Commons Attribution, which permits commercial reuse with attribution. Three hundred and forty had no licence, one hundred and thirty nine were all rights reserved, and forty eight were non-commercial. Only the attribution ones were taken.

On screen:

- Licence read per item, never assumed
- Share-alike and non-commercial excluded deliberately
- Status: PASS

> This is the step that makes everything after it defensible.

## 3. 3. Register the source and record permission

CGSpace was registered with a redistribution permission whose basis is the Creative Commons Attribution licence, with the licence URL as evidence. Image permission was left off, because a CC BY paper routinely embeds third-party figures.

On screen:

- redistribution_allowed, with a recorded legal basis
- download_images deliberately false
- Status: PASS

## 4. 4. Collect the documents

The web interface refused the crawler with HTTP 429, and testing showed it refuses any self-identified crawler. The user agent was not disguised. The repository's own API, which robots permits, served the same honest crawler identity and the PDFs with it.

On screen:

- 99 PDFs within the size limit submitted
- Sanctioned API used instead of defeating bot detection
- Status: PASS, by a different route than planned

## 5. 5. Ingest and extract

Documents were fetched and parsed with pypdf. Extraction produced sections carrying page numbers, and documents were automatically classified into categories including crop cultivation, irrigation, crop protection and seeds and varieties.

On screen:

- Over 1,700 sections with page-level provenance
- Automatic subject classification
- Status: PASS

## 6. 6. Extract claims and attach evidence

This is where the journey stops. Claim extraction had not been run against the newly extracted documents, so the claim count was zero. Sections and provenance exist; structured claims do not yet.

On screen:

- Sections: present with page numbers
- Structured claims: zero
- Status: PARTIAL

> Nothing downstream of this point has real content to work with yet.

## 7. 7 to 9. Review, approve, package

Review queue, approval and packaging are all implemented and reachable, but with no claims there is nothing to review, approve or package. These stages are untested with real content rather than broken.

On screen:

- Review queue: empty
- Approved claims: zero
- Packages: zero
- Status: BLOCKED by the stage above

## 8. 10. Publishing and backend delivery

The publishing endpoint works and answers honestly. The package catalogue returns an empty list with a note explaining that no package has been built and published yet, which it calls the correct state until a source records redistribution permission.

On screen:

- /api/v1/packages returns 200 with zero packages
- published_package_versions is zero
- Status: PASS for the mechanism, no content to carry

## 9. 11. The farmer-facing endpoint

The app's endpoints are live and unauthenticated. Asked when to sow rice in Tamil Nadu, the server answered in extractive mode, said plainly that no language model was reachable, quoted the nearest passage it held, and cited the document, repository and page number. It did not invent a date.

On screen:

- mobile/ask returned 200 with real citations from the ingested PDFs
- generated: false, mode: extractive
- Retrieved passage was about chilli, not rice sowing
- Status: PASS, with narrow coverage

> A weak match is visible and fixable. A fabricated sowing date would be neither.

## 10. 12. The app itself

The Android application could not be run during this build. There is no connected device and no emulator image, and the project's dependencies are not installed. Rather than simulate a farmer experience, this course documents the app from its source code and from verified responses of the endpoints it calls.

On screen:

- adb present, zero devices, zero emulator images
- node_modules absent
- Status: NOT VERIFIED on a device

> The connection from Foundry to the app is proven at the API. The on-screen experience is not.
