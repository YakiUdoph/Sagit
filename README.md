# Sagit

**Sagit checks that every shot in your video project is still the one your client approved.**

Two different clips can share a file name. If the wrong one ends up in an approved Kdenlive project, the project can open without any warning. Sagit is a personal agent for one video editor. It compares the project with the approved video, finds the right clip and prepares a repair for you to approve.

## Try the demo
**https://sagitdemo-1-cae53.sprites.app** (no login needed, about two minutes)

1. Press **Check the sample project**. Sagit fetches the sample from Box and compares it with the approved video. This takes about 35 seconds.
2. Look at shot 2: the project uses `day2/VID_0002.mp4`, but the approved shot matches `day1/VID_0002.mp4`. Two different clips, one file name.
3. Press **Save repaired project**. Sagit repairs a separate copy and checks it again, in about 10 seconds.
4. Open the proof report to see every clip tested and its score.

Every check is live. The demo allows 3 checks an hour for each visitor and 30 a day for everyone. After that, it shows the last completed run, labelled as recorded.

## What it does
1. **Watches** one Box folder. It looks every hour and starts a check when the project, or footage it uses, has changed. You can also start a check yourself.
2. **Checks** the project: renders it from its source files and compares it with the approved video, shot by shot.
3. **Searches** the folder when a shot is different. It takes a quick look at every clip and fully renders the most likely ones.
4. **Asks you.** You see the approved video, your project and the repair side by side. Nothing is repaired without your approval.
5. **Repairs a separate copy**, checks that copy against the approved video again and gives you a report. Your original project and footage are never changed.

If no clip clearly matches, Sagit says so and offers no repair.

## What we measured
**Sagit found the right clip in 40 of 40 searches of a 40-clip folder, with no wrong matches.**

- This was the same footage used in earlier tests, so it does not show how Sagit does on footage it has never seen.
- When the right clip was removed from the folder, Sagit correctly found no match, in 40 of 40 searches.
- Each search took about 13 to 15 seconds on average, without the time to fetch the clips from Box.

The demo passed 10 of 10 runs in a row with real Box files, at about $0.002 each.

All results and limits: [RESULTS.md](RESULTS.md).

## How a match is decided
Measured frame comparison decides every match, with fixed thresholds. An AI model may suggest up to three clips to look at first. It can't decide a match, and Sagit works without it. **In our tests the model did not improve the search:** a simple ranking found the same clips.

## Limits
- Kdenlive projects with one video track and simple hard cuts.
- Audio and titles are not checked.
- Sagit may miss a shift of a few frames in a slow shot.
- Changed timing is not repaired. If the lengths differ, Sagit only says so.
- Folders of more than 40 clips and real client projects have not been tested.

## How it runs
Sagit runs on a [Fly.io Sprite](https://docs.fly.io/sprites/), a small computer in the cloud that sleeps when idle and wakes on a schedule. Its disk remembers approved versions and decisions between checks.

It uses two Fly.io connectors: **Box** for the footage and **Google Gemini** for the suggestions. Neither login enters the Sprite. The Box connection also allows writing, but Sagit's code never writes to Box. More: [SECURITY.md](SECURITY.md).

| Folder | What is in it |
|---|---|
| [sagit](sagit) | The product: check, search, repair, page and demo |
| [demo](demo) | The demo's file list with checksums, and its tools |
| [tests](tests) | Automated tests |
| [foundation](foundation) | The measured tests, and their raw results |

It uses Kdenlive 26.12.0, MLT 7.43.0 and FFmpeg 9.1. `sagit/setup_sprite.sh` installs them on a Sprite.

Run the tests with Python, NumPy and FFmpeg:
```
python tests/test_engine.py
python tests/test_web.py
python tests/test_demo.py
```

The tests use made-up files, so they need no Box account, Kdenlive or real footage. Private planning notes are not in this repository, so some older commit messages mention files that are not here.
