# Security

Sagit opens project files and video that could be damaged or hostile, and the public demo can be used by anyone. This page says what protects it, what was tested, and what is still possible.

## Protection
| Risk | What protects against it |
|---|---|
| A hostile project file | Read as plain XML with no external entities, a list of allowed features, and a size limit. Paths outside the project's folder are refused |
| A file that attacks Kdenlive or FFmpeg | These programs run without network access, without a way to gain rights, and with time and file size limits |
| Commands hidden in names | Programs are started with argument lists, never through a shell |
| Stolen logins | The Box login and the AI key stay in Fly.io's connectors. They are never on the Sprite, in the code or in this repository |
| Data sent elsewhere | The Sprites can't reach the internet, except through Fly.io's connection gateway |
| Changed originals | Sagit's code never writes to Box. Originals are checksummed before and after each check |
| A repair nobody asked for | Nothing is written without a stored approval for that exact result |
| Private names or pictures sent to the AI model | It gets text only, with labels in place of file and folder names. It can't decide a match |
| Requests from other websites | Every action needs a header that only Sagit's page sends, and the page has a strict content policy |

To report a problem, open an issue in this repository. Please leave out private footage and links.

## The public demo
- A visitor can check one fixed sample and approve its repair. There are no uploads, text fields or file names to change, and no way to browse Box.
- Before every run, the list of files in Box and their checksums must match a fixed list. Every downloaded file is checked again. If anything differs, the run stops.
- Each visitor works in a temporary copy. It is deleted once it is an hour old, the next time someone uses the page. Visitors can't open each other's results.
- One run at a time, up to four waiting, 3 runs an hour for each visitor and 60 a day for everyone. After that, the page shows the last completed run, labelled as recorded.
- Everyone can view two recorded checks: the last completed run, and one that the private Sagit started by itself. Neither can be changed or repaired from the demo.
- The Box account holds only the ten sample files. The connection allows only the paths of those files and their folders.

**What is still possible**
- **The demo's Sprite could technically write to this Box account.** Box's connection needs permission to write, even for downloads. Creating folders and uploading new files are refused by the path limit (tested). Uploading a new version of one of the ten files may still be possible for someone who takes over the Sprite. The checksum check would then stop the demo, and the originals are kept elsewhere.
- Someone determined could use up the day's runs or keep the page busy for a while.

## What was tested
On December 30, 2026, against the running demo:
- 36 hostile requests, such as other visitors' results, paths outside the page, oversized or broken input, requests from other sites, and actions that belong to the private page. All were refused.
- From the Sprite, all paths outside the ten files and their four folders were refused by the Box connection. Other internet addresses could not be reached.
- 110 idle connections at once blocked the page for up to half a minute. It then recovered by itself.

One finding was fixed: a report contained the ID of the Box folder. It opened nothing, but visitors don't need it.

This was our own review, not an independent audit.
