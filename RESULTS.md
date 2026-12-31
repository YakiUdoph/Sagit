# What we tested, and what it doesn't show

All footage is our own: short phone clips. The projects are simple edits written by a script, then opened and saved by Kdenlive 26.12.0. No real client project has been tested.

## Summary
| Test | Result |
|---|---|
| Unseen footage, thresholds fixed before we saw it | 25 of 25 cases as expected, no wrong clip accepted |
| Searches of a 40-clip folder, same footage as earlier tests | 40 of 40 right clips found, no wrong matches |
| The same searches with the right clip removed | 40 of 40 correctly found no match |
| Damaged or unsafe project files | 14 of 14 refused with a clear reason |
| The demo with real Box files, 10 runs in a row | 10 of 10 passed |
| Watching, with a real change in Box | Noticed at the next hourly look, and a check started by itself |
| A missing title | **Not detected.** Sagit does not check titles |
| Benefit from the AI model | **None measured** |

## Rules for a match
Fixed on December 27, 2026, before the unseen test, and not changed since. A clip must pass all four, measured on every frame of the shot.

| Rule | Value |
|---|---|
| Average similarity (SSIM) | at least 0.75 |
| Similarity of the weakest tenth of frames | at least 0.65 |
| Fingerprint distance, of 64 | at most 6 |
| Lead over the next-best clip | at least 0.15 |

The values are in `sagit/thresholds.json`.

## Unseen footage
Five new clips each took a turn as the approved shot, with another clip as the wrong one under the same name. The rules and the expected results were written down before any picture or score was seen. The test ran once, and nothing was tuned afterward.

- The right clip scored 0.844 to 0.991. The best wrong clip scored 0.246.
- **Limits:** five clips are a small sample. They were filmed in the same place as the first set, and no two of them look alike.

## Searches of a 40-clip folder
20 searches, then 20 more with new names, dates, folders and pieces of footage. We ran them on December 28 and again on December 29 after a code change, with the same outcome. These are the December 29 figures.

| Searches | Order | Right clip found | Wrong matches | Full renders | Average time |
|---|---|---|---|---|---|
| First 20 | Simple ranking | 20 of 20 | 0 | 3 | 13.1 s |
| First 20 | With the AI model's suggestion | 20 of 20 | 0 | 3 | 14.7 s |
| Second 20 | Simple ranking | 20 of 20 | 0 | 3 | 13.1 s |
| Second 20 | With the AI model's suggestion | 20 of 20 | 0 | 3 | 14.0 s |
| All 40, right clip removed | Simple ranking | none, correctly | 0 | 3 | 12.7 s |

- **The footage had been used in earlier tests,** and the names and dates were made up. This does not show how Sagit does on footage it has never seen.
- **The model did not improve the search.** A simple ranking found the same clips, about a second faster.
- Before a quick look at every clip was added, the first 20 searches found only 11 to 14 of 20.
- The files were on the Sprite's own disk. Fetching 40 clips from Box takes longer; we estimate about 35 seconds.
- Folders of more than 40 clips have not been tested.

Raw results: `foundation/evidence/search-*.json`.

## The demo with real Box files
December 30, 2026, on Fly.io, ten runs one after another. A run passes only if all ten files arrive with the right checksums, only shot 2 is found to be swapped, the right clip is found, the repaired copy matches the approved video, and the originals are unchanged.

| | Average | Range |
|---|---|---|
| Check, including fetching 38.5 MB from Box | 33.1 s | 27.3 to 38.3 s |
| Repair and second check | 10.1 s | 9.6 to 11.2 s |
| Cost at Fly.io's list prices | $0.0021 | $0.0020 to $0.0022 |

- In one run the AI model was unavailable. Sagit used its own order and passed.
- An earlier start of ten runs stopped at once each time, because the demo still pointed to a folder that had been replaced in Box. No check ran. We corrected the setting and started again.

Raw results: `foundation/evidence/demo-runs-dec30.json`.

## Watching, with a real change in Box
On December 30, 2026, we replaced one of the project's clips in Box, `day2/VID_0004.mp4`, with different footage under the same name. One test, on the private Sagit with its normal hourly schedule.

- At the next look, 23:17 UTC (00:17 WAT on December 31), Sagit noticed the change and started a check without being asked. The look before it had found nothing new.
- The check took 42 seconds. It reported shot 3, which uses that clip, as wrong. The right footage was no longer in the folder, so Sagit found no reliable match and offered no repair for it. The best other clip scored 0.51, and 0.75 is needed.
- Shot 2, the swapped shot in our sample, was found as before.

The demo page shows these looks with their real dates (`demo/watching.json`), and the whole check, labelled as recorded.

## Known limits
- One video track with simple hard cuts. Other projects are refused with a reason.
- Audio and titles are not checked. Small changes inside a shot, such as a logo, can go unnoticed.
- A shift of a few frames in a slow shot can go unnoticed: the same clip moved by five frames still scored up to 0.84.
- If the project and the approved video have different lengths, Sagit only says so.
- If two copies of the right clip exist, Sagit does not choose between them.
- A finished export with an ordinary name may be treated as footage.
- The page was tested in Chrome at phone, tablet and computer sizes, by keyboard and with an automatic accessibility checker (axe-core 4.10.3, no violations). It was not tested on a real phone or with a screen reader.
