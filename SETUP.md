# Set up your own Sagit

This guide is for video editors who have never used Fly.io. You copy a few commands and click through a few pages. At the end you have your own private Sagit, which checks your project against the video your client approved.

Each editor runs their own Sagit. Your footage stays in your Box account and on your own Sprite, a small computer in the cloud that only you can open.

## Before you start

**You need**
- a [Fly.io](https://fly.io) account. We ran Sagit on the Free plan, with a card on file.
- a [Box](https://www.box.com) account.
- a Kdenlive project, its clips, and the video your client approved.
- a computer where you can install one small program.

**Check that your project fits**
- Sagit supports **one video track with simple hard cuts**. It refuses projects with effects or transitions.
- It does **not check audio, titles or logos**.
- The project and the approved video must have the **same length**. Sagit doesn't repair changed timing.
- It may miss a shift of only a few frames in a slow shot.
- It has **not been tested on real client projects, or on folders of more than 40 clips**. We tested it with our own short projects, saved in Kdenlive 26.12.0.

**What it costs**

These are our own measurements, at Fly.io's list price and before any credits. Your costs depend on your footage.

| What | Our measurement |
|---|---|
| Installing Sagit, two checks, a repair and one hourly look | about $0.01 |
| One check with a repair (a 10-second project) | about $0.002 |
| Watching a folder of ten files, with a look every hour | about $0.03 a day, or $0.85 a month |
| A Sprite that only sleeps | about $0.01 a day |

## Part 1: Put your files in Box

1. **In Box, make one folder for the job.**
   You should see an empty folder, for example `My film`.
2. **Upload your Kdenlive project into that folder.**
   You should see a file that ends in `.kdenlive`.
3. **Upload the clips, in the same folders as on your computer.**
   All clips must be in the project's folder, or in folders inside it. Sagit refuses a project that uses files from anywhere else.
4. **Upload the approved video next to the project.**
   **The project and the approved video must be in the same Box folder.** The result should look like this:
   ```
   My film
   ├── my-film.kdenlive
   ├── my-film-approved.mp4
   ├── day1
   │   └── VID_0002.mp4
   └── day2
       └── VID_0002.mp4
   ```

## Part 2: Create your Sprite

Type the commands in a terminal on your own computer: PowerShell on Windows, or Terminal on a Mac or Linux.

5. **Install Fly.io's program, flyctl.** Follow [Fly.io's instructions](https://fly.io/docs/flyctl/install/), then open a new terminal and check it:
   ```
   fly version
   ```
   You should see a version number. It must be 0.5.34 or higher. If your terminal doesn't know `fly`, type `flyctl` instead, here and in every step below.
6. **Log in.**
   ```
   fly auth login
   ```
   Your browser opens. After you log in there, the terminal shows your account.
7. **Create the Sprite.**
   ```
   fly sprites create sagit -o personal --max-cpus 4 --max-ram-gb 4 --max-disk-gb 10 --idle-timeout 30s --skip-console
   ```
   You should see `Created sprite sagit` and its address.
8. **Set a monthly spending limit.** The `2` means $2. Choose your own amount.
   ```
   fly sprites spend-limit set sagit 2 -o personal
   ```
   You should see `Spend limit set to $2.00 for Sprite sagit`. Fly.io stops the Sprite when the month's usage reaches the limit.
9. **Make sure the page is private.**
   ```
   fly sprites config update sagit -o personal --url-auth sprite
   ```
   You should see `Updated sagit`. Now only someone who logs in as an admin of your Fly.io organization can open the page.

## Part 3: Connect Box

Fly.io keeps the Box login. Your Sprite never sees it. The names on Fly.io's pages may differ slightly from the ones here.

10. **In your browser, log in to the Box account that holds your folder.**
    The connection covers everything that account can open, so use the right one.
11. **Open the [Fly.io dashboard](https://fly.io/dashboard), open your organization, then click Connectors.**
    You should see a page with an **Add connection** button.
12. **Click Add connection, choose Box, and approve it.**
    Box asks for permission to read and write, because it offers nothing smaller. Sagit's code only reads. You should see Box under **Your connections**.
13. **Open the Box connection and find Access Configuration. Turn off "Allow all sprites", set Name Prefix to `sagit`, and save.**
    You should see `sagit` under **Authorized Sprites**. Other Sprites can't use the connection.

## Part 4: Connect Gemini (optional)

You can skip this. An AI model can suggest which clips to look at first, but it never decides a match. In our tests it did not improve the search.

14. **Get a Gemini key from [Google AI Studio](https://aistudio.google.com).**
    Keep it on your clipboard. Don't put it in a file, a chat or a command.
15. **In Connectors, click Add connection, choose Google Gemini and paste the key. Then set its access as in step 13.**
    You should see Google Gemini under **Your connections**. The free tier was enough for us. Sagit sends it at most 350 requests a day, and only text: no pictures and no file names.

## Part 5: Install Sagit

16. **Copy Sagit to your Sprite.**
    ```
    fly sprites exec -s sagit -o personal -- git clone https://github.com/YakiUdoph/Sagit.git
    ```
    You should see `Cloning into 'Sagit'...`.
17. **Install it.** This took under a minute for us. It can take longer.
    ```
    fly sprites exec -s sagit -o personal -- bash Sagit/sagit/install.sh
    ```
    You should see three numbered lines, and then:
    ```
    Box:     connected. Sagit can read your folder list.
    Gemini:  not connected. That is fine, Sagit works without it.
    Sagit is installed.
    ```
    If Box is not connected yet, finish part 3 and run this command again. Running it again is always safe.

## Part 6: Your first check

18. **Ask for your page's address.**
    ```
    fly sprites url sagit -o personal
    ```
    You should see an address that ends in `.sprites.app`, and `Private: only signed-in org admins can open it`.
19. **Open that address in your browser and log in to Fly.io.**
    You should see "Choose the project Sagit should watch". Save the address as a bookmark.
20. **Click your folder.** If it is inside another folder, open that one first.
    You should see two lists: your Kdenlive projects, and the videos in the same folder.
21. **Choose your project and the approved video, then press "Use this folder".**
    After a few seconds you should see "Ready to check your project".
22. **Press "Check my project".**
    You can watch each step. Our 10-second project took 38 seconds. You should then see one of these results:

    | You see | It means |
    |---|---|
    | No swapped shots found | Every shot matches the approved video |
    | Shot 2 is not the one your client approved, with **Save repaired project** | Sagit found the right clip |
    | The same, but without **Save repaired project** | Sagit found no reliable match, so it won't guess |
    | Sagit couldn't finish this check | The reason is written below it |

## Part 7: Save a repair

23. **Compare the three rows: the approved video, your project, and the repair.**
    Press play, or click a shot. All rows move together.
24. **If the repair is right, press "Save repaired project".** If you changed the shot on purpose, press "Keep this change" instead.
    You should see "Your repaired project is ready". Sagit saved a separate copy and checked it against the approved video again.
25. **Press "Download repaired project" and unzip the file.**
    You should see the repaired project, and the clips it uses in their folders. Open the `.kdenlive` file in Kdenlive. Your original project in Box is not changed, and Sagit never writes to Box. If you want the repaired copy there, upload it yourself.

## Part 8: Let Sagit watch the folder

26. **Further down the page, press "Turn on watching".**
    The line at the top should say when the next look is. Sagit looks at 17 minutes past every hour, and then the Sprite goes back to sleep. If the project or a clip it uses has changed, Sagit starts a check by itself. It never repairs anything without you.
27. **Press "Pause watching" when the job is done.**
    The line at the top should say "Watching is off".

Sagit doesn't send messages. Open your page to see what it found.

## Update Sagit

Your settings, approved videos and checks are kept.

28. **Get the newest version.**
    ```
    fly sprites exec -s sagit -o personal -- git -C Sagit pull
    ```
    You should see a list of changed files, or `Already up to date.`
29. **Install it.**
    ```
    fly sprites exec -s sagit -o personal -- bash Sagit/sagit/install.sh
    ```
    You should see `Sagit is installed.` Reload your page.

## Remove everything

30. **Delete the Sprite.** This deletes its approved videos, checks and repaired copies at once, without asking again, and it can't be undone. Download what you want to keep first.
    ```
    fly sprites destroy sagit -o personal --yes --wait
    ```
    You should see `Sprite sagit destroyed`. Your files in Box stay as they are.
31. **In the Fly.io dashboard, open Connectors and delete the Box and Gemini connections.**
    You should no longer see them under **Your connections**.

## If something goes wrong

| You see | Do this |
|---|---|
| `Box: not connected yet` | Check step 13: the name prefix must be `sagit`. Then repeat step 17 |
| "Sagit can't open this Box folder" | Check that the folder is still in Box, and that Box is still connected in the Fly.io dashboard. Then press "Check again" |
| "Sagit needs a Kdenlive project and an approved video in the same folder" | Move both into one Box folder, then open it again |
| "This project uses a file outside its own folder" | Put every clip in the project's folder, save the project in Kdenlive and upload it again |
| "Your project uses footage that is missing from the folder" | Upload the missing clips to the same place as on your computer |
| "Sagit's disk is full" | Give the Sprite more room, as shown below |
| The page doesn't open | Repeat step 17. If it still doesn't open, use the tunnel below |

**More room for footage.** With a 10 GB disk, about 2.5 GB is free for copies of your clips. To make the disk larger, run these two commands. A disk can't be made smaller again.
```
fly sprites config update sagit -o personal --max-disk-gb 20
fly sprites stop sagit -o personal --cold
```

**Another way to open the page.** This command makes a private tunnel from your computer. Leave it running and open http://localhost:8080 in your browser.
```
fly sprites proxy 8080 -s sagit -o personal
```

## What we tested

On January 1, 2027, we followed this guide on new, empty Sprites, with a fresh copy of Sagit from GitHub and real files in Box, and then deleted them. That covered creating the Sprite, the limit, the private address, the installation, choosing the folder, project and approved video, a check, a repair, the download, watching with a real hourly look, an update, a larger disk and removing the Sprite. We ran the commands in PowerShell on Windows.

**Not part of that test:**
- **Logging in to Fly.io and connecting Box and Gemini** (steps 5, 6 and 10 to 15). Sagit's maker did these once, for the first Sagit, and the new Sprites used the same connections.
- **The Fly.io login page in step 19.** We checked that a visitor who isn't logged in is sent there, and then opened the page through the tunnel above.
- **Deleting the connections** (step 31).
- **The commands on a Mac or Linux computer.**

If a step doesn't work for you, please [open an issue](https://github.com/YakiUdoph/Sagit/issues).
