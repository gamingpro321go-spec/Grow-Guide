# GrowGuide Foundry Training Library

A training course for operating GrowGuide Foundry, built from the running
system rather than from its documentation.

Every screenshot is a real capture of the production dashboard. Every figure
quoted was read from the live API while the course was being built. Where a
stage of the pipeline does not work yet, the course says so and shows where it
stops.

## Two tracks

| Track | For | Modules |
|---|---|---|
| **Foundry Operations** | administrators, collectors, reviewers, publishers | 01-09 |
| **GrowGuide Farmer App** | product and support staff | 11 |
| **End to end** | everyone, once | 10 |

## Start here

New operator? Watch in this order:

1. `videos/01-introduction.mp4` — what the system is for and why it refuses things
2. `videos/02-data-sources.mp4` — permissions, the gate everything depends on
3. `videos/10-end-to-end.mp4` — the whole journey, including what is missing
4. Then your own role's module from the catalogue

## What is in here

| Path | Contents |
|---|---|
| `videos/` | 11 narrated MP4s with `.srt` captions |
| `screenshots/` | 30 real dashboard captures, redacted |
| `workflow-diagrams/` | architecture and knowledge lifecycle |
| `modules/` | module definitions the videos are built from |
| `build/` | the generators: `make_video.py`, `make_diagrams.py` |
| `transcripts/` | full narration text per module |
| `troubleshooting/` | real failures and what they meant |

## Rebuilding a video

Edit the module JSON, then:

```
python docs/training/build/make_video.py docs/training/modules/02-data-sources.json docs/training/videos
```

Narration uses the Windows speech engine, frames are composed with Pillow, and
encoding is ffmpeg. Nothing is installed, purchased or sent anywhere.

## A note on the screenshots

Real captures show real infrastructure. Before any frame was written to disk,
a redaction pass rewrote email addresses, the database connection string, the
Supabase project reference, pooler hostnames, IP addresses and anything
token-shaped. The dashboard itself already hides secret values; what needed
removing was identifying detail.
