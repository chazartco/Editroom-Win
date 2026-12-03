# How to run Editroom

Turn a few phone clips into a finished video, step by step.

---

## Part 1: Start Editroom

1. Click the **Start** menu, type **Ubuntu**, and open it. A black terminal window appears.
2. Type this and press **Enter**:
   ```
   cd ~/dev/editroom
   ```
3. Type this and press **Enter**:
   ```
   ./start.sh
   ```
4. Wait until it says **"Editroom is at http://localhost:7860/"**. This takes a few seconds.
5. Open your web browser (Edge or Chrome) and go to **http://localhost:7860**

> **Is it already running?** Skip to step 5. If the page opens, you're good.
>
> **Is the badge at the top still busy?** The first time, Editroom downloads some AI pieces in the background.
> Let it finish before you continue.

---

## Part 2: Get the clips off your phone

1. Plug your phone into the computer with its cable, or use however you normally move photos.
2. Copy the 5 video files somewhere easy to find, such as your **Desktop** or **Downloads** folder.

---

## Part 3: Put the clips into Editroom

1. In Editroom, find the **MEDIA** panel on the left.
2. Open the folder with your 5 clips in File Explorer.
3. Select all 5 clips (click the first, hold **Shift**, click the last).
4. **Drag them onto the MEDIA panel** and let go.
5. Wait for the upload to finish. A message at the bottom shows the percentage.

> **Other way:** click the **⇪** button at the top of the MEDIA panel and pick the files.

---

## Part 4: Wait for the clips to be processed

Each clip gets little labels on its picture: **copy**, **speech**, **tags**, **shots**, **beat**.
These show what Editroom is still working on: making a preview, writing down what's said, noting what's in
each shot, and finding the best moments.

1. **Wait until all the labels disappear from all 5 clips.** That means they're done.
   This usually takes a minute or two per clip.
2. If a label turns red with an **✕**, that step failed. Magic still works, just with less information.

> Don't skip this. Magic makes much better choices once the clips are processed.

---

## Part 5: Make the Magic happen

1. Click **✦ Magic** at the top right (or press **Ctrl+K**).
2. Type what you want in plain words. Copy one of these if you're not sure:
   - `A 30 second montage of the best moments, cut to the beat, vertical`
   - `A 60 second video of the best moments with a Film print look, vertical`
   - `A short highlight reel, 20 seconds, fast cuts, vertical`
3. Click **Make it** (or press **Enter**).
4. Wait. It says **"Reading your request…"** while it works.
5. Your video appears on the **timeline** at the bottom.

> **Tip:** say **vertical** for TikTok, Reels and Shorts. Say **horizontal** for YouTube.
>
> **Tip:** to put a specific clip in the edit, type **@** and pick the clip from the list.

**Magic can also:**
- `Add a slow zoom to the shots` (or `punch in on the shots`)
- `Put 4 videos over the main one in the middle` (or `split screen with two videos at the end`, `picture in picture`)
- `Duck the music under the talking`
- `Make a clickbait thumbnail` (it writes the title for you), or `make a thumbnail of the drums saying "WAIT FOR IT"`
- `Add captions word by word` (or `add subtitles in a white box`)
- `Add a clickbait title`, or `make the title neon` (other styles: comic, gradient, red box, handwritten, minimal)

Each of these changes the edit you already have, so run Magic for the main cut first.

---

## Part 6: Watch it

1. Press **Space** (or click **▶**) to play it.
2. **Don't like it?** Press **Ctrl+Z** to undo, then go back to Part 5 and try different words.
3. **Want to change a clip?** Click a clip on the timeline. Drag its edges to make it shorter or longer.
   Press **Delete** to remove it.

---

## Part 7: Save it as a video file

1. Click **Export** at the top right (or press **Ctrl+E**).
2. Fill in the boxes:
   - **Name:** whatever you want to call the video.
   - **Shape:** **Vertical 9:16** for phones, or **Horizontal 16:9** for YouTube.
   - **Resolution:** **1080p** is a good choice.
   - **Captions (CC):** pick a style to put subtitles of what's said into the video (or leave it **Off**).
   - Leave everything else as it is.
3. Click **Export** and wait for the bar to fill up.
4. When it's done, click **Download to this computer**. The video goes to your Downloads folder.

5. **Want a thumbnail?** In the same Export window, click **Design a thumbnail…**:
   - The preview on the right updates as you change things.
   - **FRAMES:** click **Pick the best** (choose 1–4), or **+ Frame** and slide to the exact moment.
   - **TEXT:** type your title, then pick a **Style**, **Font**, **Colour**, **Size**, where it sits (**Across** / **Down**),
     **Outline**, **Tilt** and words to **Highlight**. **+ Text** adds more text.
   - Text that's too big shrinks to stay inside the picture (untick **shrink to fit** to stop that).
   - Click **Save thumbnail**, then the download link. Your design is remembered for next time.
6. If you turned captions on, click **Download the captions (.srt)** too. YouTube accepts that file as subtitles.

> The video is also saved in the `exports` folder next to the start script. If you installed it in WSL, that's
> `\\wsl.localhost\Ubuntu-24.04\home\<your Linux user name>\dev\editroom\exports` (paste it into the File Explorer
> address bar, with your own user name).

---

## Part 8: When you're finished

You can leave Editroom running. If you want to stop it, open **Ubuntu** again and type:
```
cd ~/dev/editroom
./stop.sh
```
Your projects and videos are kept.

---

## Part 9: Have Claude make the edit (instead of Magic)

Magic uses the AI on your own computer (Qwen). Claude Desktop can do the edit instead: it looks at your
clips, reads what's said, and cuts the video itself. It's slower, but it understands your shots better.

1. Do Parts 1–4 first (Editroom running, clips imported, labels gone).
2. Open **Claude Desktop** and start a **new chat**.
3. Check that **editroom** shows in the tools menu (the **+** or sliders icon under the chat box).
4. Copy this into the chat and press **Enter**:
   ```
   Using Editroom, make a 30-second vertical highlight reel from my clips.
   Do the edit yourself: look at each clip and its transcript, pick the best moments,
   place and trim them on the timeline, and add a short title at the start.
   Don't use auto_edit. Show me a frame of the cut when you're done.
   ```
   > The **"Don't use auto_edit"** part matters. Without it, Claude may hand the job to Magic (Qwen).
5. If Claude asks to use an Editroom tool, click **Allow**.
6. Watch Editroom in your browser. The timeline updates as Claude works.
7. Ask for changes in the same chat, in plain words:
   - `Make the second shot shorter`
   - `End on the clip where we're laughing`
   - `Give it a warmer look`
8. When you're happy, type `Export it vertical at 1080p`, or do Part 7 yourself.

**More things you can ask Claude for:**
- `Put four of my clips in the corners over the main video from 10 to 14 seconds`
- `Make a 2x2 grid of my clips for 4 seconds at the start`
- `Zoom in on the right side of the second shot and crop the edges`
- `Slowly zoom in on every shot`
- `Lower the music whenever someone is talking`
- `Bring the music up at the end, then fade it out`
- `Add another video track and put my logo clip on it`
- `Make me a clickbait YouTube thumbnail from my best frames, then improve it`
- `Add a big yellow title that pops in at the start, with the word INSANE in red`
- `Add word-by-word captions, then export it vertical with captions`

To change text yourself, click it on the timeline: the right-hand panel has **Style**, **Font**, **Animation**,
**Colour**, **Outline**, **Shadow / Glow / Box**, **Tilt** and **Highlight** (words in another colour).

> **Only one project?** Fine. **More than one?** Tell Claude the project name, or it may edit the wrong one.
>
> **Ctrl+Z** in Editroom undoes anything Claude did.

---

## Part 10: Voiceovers and music (ElevenLabs)

**One-time setup**
1. Get an API key at **elevenlabs.io** › **Developers** › **API keys**.
2. In Editroom, click **⚙** (top right). Under **ELEVENLABS**, paste the key and click **Save and check**.
   It should say how many voices you have. Pick a **Default voice** if you like, then **Save**.

**Add a voiceover yourself**
1. Click **+ Audio** at the bottom of the track list if you want a new track for it.
2. Move the playhead to where the voice should start.
3. Click **🎙** on that audio track, type what to say, pick a voice (**▶ Hear it** plays a sample), click **Generate voiceover**.
4. It lands on that track as a normal clip: drag it, trim it, split it (**S**), or change its **Speed** in the right-hand panel.

**Add music yourself**
1. Click **♫** on an audio track.
2. Describe the music, or click **✦ Write one for me** to have it written from your video.
3. Set the length, click **Generate music**, and wait a minute or two.

**Or ask Magic / Claude**
- Magic: `make some music that matches the vibe`, `add a voiceover saying "Welcome to my office"`,
  `add a british female narration at the end`
- Claude: `Write a short intro voiceover and record it with a calm male voice, then make music that fits and duck it under the talking`

> Suno has no public API yet (only an invite-only partner program), so music comes from ElevenLabs.

---

## Part 11: Save a copy of a project

1. Click **☰** (top left) to open **Projects**.
2. Under **SAVE … AS…**, type a new name.
3. Tick **Start with an empty timeline** if you want the same media (with all its tags and transcripts) but nothing edited yet.
4. Click **Save As**. The copy opens.

---

## Part 12: Handy extras

- **Make panels bigger or smaller:** drag the thin lines between the media panel, the viewer, the right-hand panel and
  the timeline. Double-click a line to put it back.
- **Speed ramp:** click a clip, then in the right-hand panel under **TIMING** click **Speed up out** or
  **Fast → slow-mo** (or set **Ramp from** / **Ramp to** yourself). Magic: `add speed ramps`.
- **Change just one clip with Magic:** click the clip first, then say `make this clip black and white`. Or put the
  playhead somewhere and say `add a title here`.
- **Make the edit better without starting over:** Magic: `improve it` or `tighten it up`.
- **Music too loud under talking:** click the music clip, then **Duck under talking** in the right-hand panel.
- **Sound levels:** the little green bars next to the loop button show how loud it is while it plays (red at the end
  means too loud).
- **Your own colour look (.cube LUT):** click a clip, then under **GRADE** click **Load .cube LUT…**.
- **Change keyboard shortcuts:** ⚙ › **KEYBOARD SHORTCUTS**, click one, press the new key.
- **Move a project to another computer:** ☰ › **Project + media (.editroom.zip)**. On the other computer:
  ☰ › **Open an Editroom project file…**.
- **Transitions:** open the **Transitions** tab on the right and drag a card onto the cut between two clips (see Part 13).
  Magic: `add a mix of transitions`, `add circle transitions`, `remove the transitions`.
- **Video and audio effects:** open the **Effects** tab and drag a card onto a clip (see Part 13). Magic:
  `add a subtle VHS effect`, `remove the background noise`, `add reverb`, `remove the effects`.
- **Use a different AI for Magic:** ⚙ › **Service**: Claude, ChatGPT, Grok, MiniMax, or a local server such as LM Studio.
  Paste the key, click **Save and test**, then pick a model from the list.

---

## Part 13: Edit by hand (no AI)

Everything works like Premiere. Right-click almost anything for a menu of what you can do with it.

**Look at a clip before using it**
1. Click a file in **MEDIA**. It opens in the little player at the top of the panel.
2. Press **▶** (or move the mouse over the player and press **Space**) to watch it.
3. At the moment you want it to start, click **In**. Where you want it to end, click **Out**.
4. Put the red playhead on the timeline where it should go, then click **Overwrite** (or **Insert** to push everything
   after it along). Or drag the **⠿** handle onto the timeline. Only the part between In and Out goes in.

**Cut, copy and paste**
1. Click a clip. Press **Ctrl+C** (copy) or **Ctrl+X** (cut).
2. Move the playhead to where you want it. Press **Ctrl+V**. It lands on the **targeted** track: the one whose name
   (V1, A1…) is lit up. Click a track's name to target it.

**Speed up, slow down, reverse**
- Right-click a clip › **Speed** › pick one (slow motion 25% … faster 400%, or **Custom…**). The clips after it move
  to make room.
- Right-click › **Reverse** plays it backwards.

**Add an effect**
1. Click the **Effects** tab on the right.
2. Drag a card (Blur, VHS, Glow… or an audio one: Reverb, Echo, Compressor, Noise reduction…) onto a clip.
3. The **Media** tab opens on that effect. Slide **Amount** to make it stronger or weaker.
4. To see or change a clip's effects later: click the clip, then the **Effects** tab (they're at the top), or
   right-click the clip › **Effects**.

**Add a transition**
1. Click the **Transitions** tab. Move the mouse over a card to see it play.
2. Drag a card onto the line between two clips on the timeline.
3. To change it later, click the small tab at the bottom of that cut on the timeline. It shows at the top of the
   Transitions tab: change the kind or the length, or **Remove** it. Press **Delete** to remove it too.
4. **Ctrl+D** puts the default transition (Dissolve) into the selected clips.

**More room for the tracks**
- Drag the bottom edge of a track's name box to make it taller or shorter. When there are more tracks than fit, use
  the scrollbar on the right of the timeline (or the mouse wheel).
- Right-click a track's name › **Height** to set one size for it (or for every track).

**Handy keys:** **Q** / **W** trims the start / end of the clip under the playhead and closes the gap · **Alt+←/→**
nudges the selected clips a frame · **X** marks the clip under the playhead. The **M** / **S** buttons on an audio
track mute or solo it, even while the video plays.

---

## If something goes wrong

| Problem | Fix |
|---|---|
| The page at localhost:7860 won't open | Make sure **Docker Desktop** is open, then do Part 1 again. |
| Magic says **"No Ollama yet"** | Make sure Docker Desktop is running and the `ai-ollama` container is started, then refresh the page. |
| The labels on a clip never go away | Refresh the page. If they're still stuck after a few minutes, run `./stop.sh` then `./start.sh`. |
| iPhone colors look washed out in the export | iPhone records HDR by default, and the export doesn't convert HDR yet. Turn **HDR Video** off in Settings › Camera › Record Video for future clips. |
| Made a mistake | **Ctrl+Z** undoes it. |
