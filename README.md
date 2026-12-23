# Neon Ash

A text RPG in your browser, in a dark cyberpunk city **or in any world you can think of**. An AI model tells the story, the game
does the rest: it rolls the dice, runs fights and shops, keeps your money, wounds, gear and jobs, draws the map, and can read every
scene aloud with a voice for each character.
Driven by great sounds and music the game offers an immersive and free experience for everyone. 
Play solo or with friends! 

**🌍 Generate your own worlds:** write down one idea, for example *"pirates in a sea of clouds"*, and the world generator builds a playable
world from it: places with a map, roles to choose from, opponents, factions and shops full of fitting goods. [How it works](#your-own-world)

**Made for smartphones first:** one column, big buttons, everything within reach of your thumb, and the voices keep going while
you use another app. On a wide screen the quests and the character sheet open next to the story.

***************************************************************************************
***I was sick of all the expensive subscriptions and paywalls that such apps expect us to pay! I know that we can have the same kind of fun - FOR FREE!
Including voices, images, visual-novel-style story telling, etc. All without paying a dime!***

- It won't eat millions of tokens just for the setup!
- It won't greet you with a crash because some too weak model produced malformed json files/structures!
- It won't require you to connect your expensive paid API!
- And the game itself will NEVER charge you anything! (You *can* connect a paid provider if you want to. You just don't need one.)
- Keep attention to the [model recommendations](#which-model) to make sure it stays free - with all the features we love for a good solo RPG! Or MP, with up to four friends! Lan or online! 
- The included world is inspired by Cyberpunk RED and its rules set. It comes with an immersive atmosphere, supported by a great soundtrack and sounds. 

NOTE: I've done my best to prevent the game master from inventing irrelevant or non-existent stuff. And it works fine in most cases. But it lies within AI's nature to make mistakes occasionally. For such cases there are tools to fix them directly in the game and keep going. 

***I've enjoyed playing Voyage a lot! And while they offer free multiplayer, which is really fair, playing solo with all the nice features gets pretty expensive - fast! That's why I've built this! I hope you'll enjoy it :-)***

****************************************************************************************

- Runs on Android, Windows, macOS, Linux and a Raspberry Pi. It needs **Python 3.9 or newer and nothing else**.
- Works with any AI provider that has an OpenAI-compatible address, free ones included, or with a local model (Ollama).
- English and German built in. The story itself can be told in any language.

> **Status:** young and playable. Expect changes.

<p align="center">
<a href="screenshots/UI_Story.png"><img src="screenshots/UI_Story.png" width="24%" alt="The story with a picture of the place"></a>
<a href="screenshots/UI_Fight.png"><img src="screenshots/UI_Fight.png" width="24%" alt="A fight with its buttons and chances"></a>
<a href="screenshots/UI_Character.png"><img src="screenshots/UI_Character.png" width="24%" alt="Character sheet with 15 skills"></a>
<a href="screenshots/UI_Map.png"><img src="screenshots/UI_Map.png" width="24%" alt="Map"></a>
</p>

<details>
<summary>More screenshots: dice, quests, inventory and settings</summary>
<p align="center">
<a href="screenshots/UI_Scene.png"><img src="screenshots/UI_Scene.png" width="24%" alt="A roll, the scene and a spoken line"></a>
<a href="screenshots/UI_Quests.png"><img src="screenshots/UI_Quests.png" width="24%" alt="Quests"></a>
<a href="screenshots/UI_Inventory.png"><img src="screenshots/UI_Inventory.png" width="24%" alt="Inventory: the body with its slots and the bag"></a>
<a href="screenshots/UI_Settings_Game.png"><img src="screenshots/UI_Settings_Game.png" width="24%" alt="Settings: game and language"></a>
</p>
<p align="center">
<a href="screenshots/UI_Settings_Models.png"><img src="screenshots/UI_Settings_Models.png" width="24%" alt="Settings: AI models"></a>
<a href="screenshots/UI_Settings_Voices.png"><img src="screenshots/UI_Settings_Voices.png" width="24%" alt="Settings: voices"></a>
<a href="screenshots/UI_Settings_Pictures.png"><img src="screenshots/UI_Settings_Pictures.png" width="24%" alt="Settings: pictures"></a>
</p>
</details>

---

## Install

The script gets Python if it is missing, downloads the game, creates the command `neon-ash` and, where there is a desktop, an icon for
it, and opens the page.

**Android:** install [Termux](https://f-droid.org/packages/com.termux/) (the version from F-Droid), open it and paste:

```sh
curl -fsSL https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.sh | sh
```

**Linux, macOS, Raspberry Pi:** the same line in a terminal.

**Windows:** open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.ps1 | iex
```

**Android without a shell:** let an AI app with a Linux sandbox do it, for example [Kai 9000](https://kai9000.com). Open a normal chat and
paste this prompt:

```text
Install the game "Neon Ash" in your Linux sandbox, with your shell tool:
1. Run: curl -fsSL https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.sh | NEON_ASH_NO_START=1 sh
   If curl or tar is missing, install it first.
2. Run: python3 ~/neon-ash/start.py --background --no-browser
3. Check that http://127.0.0.1:8001/ answers. If not, show me the error message.
Then tell me to open http://127.0.0.1:8001/ in the browser of my phone. Change no files and do not play the game yourself.
```

Kai only installs and starts the game here, you play in the browser with the model from the game's own settings. Keep Kai open in the
background (its setting *Daemon Mode* helps). If the page is gone later, tell Kai: *Run python3 ~/neon-ash/start.py --background --no-browser*.

**Multiplayer probably won't work in Kai.** In our tests, connections from other devices never got through to the game inside the sandbox.
Playing solo is fine. If you want to host a game for friends, install it with Termux as shown above. Your friends only need a browser.

The game then runs at **http://127.0.0.1:8001/**.

| | |
|---|---|
| Start it again | the icon *Neon Ash* on the desktop (Linux: also in the app menu), or `neon-ash` in the terminal |
| Start it in the background | `neon-ash --background` gives the terminal back, `neon-ash --stop` ends it |
| Take a break | *⏸ Pause* above the story, then *Continue* |
| End it | Settings → *End the game*, or Ctrl+C in the terminal |
| Update | `neon-ash update` (Windows: `py "$HOME\neon-ash\start.py" --update`). It loads only if there is something new, and a running game goes on afterwards. Your save is not touched, the version before stays in `neon-ash.old`. Command unknown? Paste the install line once more |

**On the home screen of a phone:** open the game in your browser and choose *Add to home screen* in its menu. The link opens the page, but
it can't start the game: type `neon-ash --background` in Termux first. Is the command not found? Open a new terminal, or use the full
path that the installer shows at the end.

**By hand:** `git clone https://github.com/dtrail/Neon-Ash.git`, then `python3 Neon-Ash/start.py`
(`--background` gives the terminal back, `--stop` ends it, `--port 8010` uses another port).

---

## First steps

1. **Settings → Game master:** pick a provider and enter your API key. *Load models* shows what the provider has: type a part of
   the name (for example `free`) and tap one. **Test** tells you whether it answers.
2. Add a second model as a fallback. If the first one is busy or out of quota, the next one steps in.
3. Choose a language and a world, create your character, play.

On a phone, set the battery usage of Termux and of your browser to *Unrestricted* (Android's settings → Apps). Otherwise Android
may stop the game or the voices in the background.

**Music from other apps:** while the game is open with *Voice new scenes automatically* on, it can pause other sound apps such as Spotify, even when
no voice is playing. The page has to keep the sound so that Android doesn't put it to sleep. Tap **⏸ Pause** above the story when you take
a break: the sound is free for other apps, the battery is spared, and *Continue* goes on at the same place.

---

## Which model?

The model only writes the scene. It needs no tool calls, no big context window and no skill with numbers, so a small, fast model is a
good choice. With a fast one a turn takes a few seconds.

**A free setup that works:**

| | Provider | Model |
|---|---|---|
| First | Google Gemini | `gemini-3.5-flash-lite` |
| Fallback | OpenRouter | `nvidia/nemotron-3.5-lightning:free` |

Free offers have limits and change from time to time, so check the provider's page. With two providers the game goes on when one of
them is out of quota. **Paid models work too**, if you want to connect one: the game charges nothing, the provider does. They are no
real advantage here, because the model only has to write a short scene.

- **One request per turn**, sometimes a second one for a roll or a missing line. A request has about 5,000 characters, in the
  first turn and in the hundredth.
- Two things are asked for separately: the goods for the shops (once per game) and a world of your own (two longer requests).
- **Nothing depends on the model's memory.** Every request carries the facts from your save. You can change the model in the middle
  of the game, or stop for a month.
- **Thinking only costs time.** The game switches it off where the provider allows it.
- Avoid routers that pick a random model for you. Sooner or later you get one that is too weak.

### The decision model (optional, but worth it)

A second, tiny model that writes nothing and only judges. After each scene it answers short questions: does a roll make sense, was
something handed over, does somebody owe or resent something, where is everybody? The game decides and books. **It makes the game clearly
more robust:** fewer pointless rolls, debts nobody forgets, and a map that keeps up with the story. It takes about half a second per turn.

**Our tip, free of charge:** Settings → *Decision model* → *OpenRouter*, with the model `perplexity/pplx-decider-v1.3:free`. In our test it
answered all 60 questions about 20 scenes correctly, half of them in German. If OpenRouter is one of your models above, its key is used
here too: choose it, press *Test*, done. Google's `gemini-decision-1` works as well (57 of 60). Without a decision model, or when it does
not answer, the game goes by its own rules.

### How the author plays

As an inspiration, everything here works without paying:

| | Setting |
|---|---|
| Game master | Google Gemini `gemini-3.5-flash-lite`, then OpenRouter `nvidia/nemotron-3.5-lightning:free` as the fallback |
| Decision model | OpenRouter `perplexity/pplx-decider-v1.3:free` |
| Voices | *Read the whole scene*, new scenes automatically: Edge for the narrator, Kokoro large for the characters ([how to](#voices-optional)) |
| Pictures | on, with Pollinations |
| Story | on the stage, pace *relaxed*, difficulty *normal* |
| Playing together | 180 seconds for a round, so there is time to talk |
| Language | English, the voices are at their best there |

---

## How it plays

- Press one of the suggested actions or type your own. Risky buttons show your chance: 🟢 good (80 % and more), 🟡 open, 🔴 risky (below 35 %). How hard rolls are is up to you: **Settings → Difficulty of the rolls**.
- **The stage:** the newest scene plays like a visual novel: the place behind, who speaks in front, one line per tap. *Hide text* shows only the picture, a tap on a face shows it large. With voices on, the
  lines follow the recording. *Log* shows everything told so far (the same button leads back), and the settings can switch the stage off.
  On a phone, ▴ above the story folds the values and tabs away, so the text gets more room; ▾ brings them back.
- **Conversations:** the faces above the text field are the people you can talk to, in the room or over the radio. Tap one and type, or
  put your words in quotes. They answer at once, and you get three things to say next.
- **Contacts:** in Neon Ash you know two people from the start, and everyone you meet is added. Call them from anywhere, no roll needed.
- **The assistant** (❔ Echo, next to the text field) answers questions about the rules, the world and your own game. It is no turn: nothing happens
  in the story. Ask it as well when something seems wrong: a wrong place, a forgotten person, an item you cannot use. It checks
  the game, and if the game master got something wrong, it offers a correction that you can pass on. One question is one request to your model.
- Fights have buttons for attack, cover and flight. Opponents have hit points and strike back. 🍀 uses a point of luck for the next roll.
- Shops and traders have their own tab. Every one has other goods.
- The dice are rolled by the game and shown before the story goes on. "Try again" after an error keeps the same roll.
- Quests, character, inventory and map have their own tabs. The map lifts its fog where the story takes you.
- Your character has 15 skills and 3 free points at the start, and learns talents later (there are 30). You spend the experience yourself.
- *Pace of the story* (Settings) goes from calm (time to rest, talk and plan, danger mostly when you look for it) to hot (one threat
  after the other). The dice and the rules stay the same.
- The rules are the same in every world: [English](docs/rules.md), [Deutsch](docs/rules.de.md).

---

## Playing together

Up to four play, each on a device of their own. Only the host installs the game, and only the host needs a model.
On Android, host with Termux: inside [Kai](#install) multiplayer probably won't work.

1. Settings → *Playing together* → *Let others in*. The others open the address shown there and type in the code.
2. **Not in the same Wi-Fi?** *Over the internet* gives the game a link of its own, without an account and without changing your router.
   *Share the link with the code* sends it. The first time it downloads [cloudflared](https://github.com/cloudflare/cloudflared).
3. Everybody makes a character. Then you play in rounds, see the [rules](docs/rules.md).

- Everybody can be at a place of their own: the map shows where the others are, and you meet again when you go there.
- **Making plans:** you see what the others have chosen, their name is on the button they pressed, and who is writing just now. *💬 Chat* is for the
  players among themselves: it costs no turn, and the game master never reads it.
- *⏸ Pause* stops the clock of the round for all. When the host pauses, the game is paused on every device and goes on everywhere together.
- The link is another one each time. Whoever comes back with the same name gets their character back.
- What goes over the internet runs through Cloudflare, encrypted on the way. Only the page for guests can be reached.

---

## Your own world

*Neon Ash* is only the world that comes with the game. The **world generator** makes new ones:

1. Start a new game. After the language you choose the world: take *Neon Ash*, one you made before, or fill in the form for a new one.
2. Write down your idea. One sentence is enough, and there are buttons with ideas to begin with: fantasy, western, space, noir, wasteland,
   pirates. If you like, add the place and time, the mood, the opponents, and what must **not** appear.
3. The model invents the places and the roads between them, the roles, the opponents, the factions and the goods of the shops. The game checks
   all of it and adds the numbers, so every world is playable and fair by the same rules.
4. Create your character and play.

This needs a model that can write a longer list. If the result can't be used, try again or take a stronger model for it.

Your worlds are files in `neon-ash-save/worlds/`. You can play them again, change them in a text editor, or give them to a friend.

---

## Voices (optional)

Settings → *Enable voice narration*. New scenes are read as soon as they are there, each character with a fitting voice.

**Only conversations** is the standard: you read the narration, and each character speaks when you turn to their line on the stage.
The narration is mostly the biggest part of a scene, so this spares a lot of the free quotas. Settings → *Voices* → *Read the whole
scene* brings the narrator back. A scene is voiced once and kept: hearing it again costs nothing.

**A narrator with an engine of its own:** with *Read the whole scene*, choose one under *The narrator speaks with*. Both engines
work at the same time.

**Our tip for English games: free, quick and good-sounding.**
1. Settings → *Set up the free voices* and *Set up Kokoro large*.
2. *Voices* → *Read the whole scene*.
3. *The narrator speaks with* → *Edge voices*.
4. *TTS engine* → *Offline on the device*, and under *Offline voices* → *Kokoro large*.

Edge has the narration ready within about 3 seconds, and meanwhile Kokoro voices the characters, ready by the time you reach their
lines. Kokoro large runs fine on most devices; on a weaker one, take Kokoro small or switch on *Voice line by line*. In German
games the characters speak with Piper, as Kokoro speaks only English.

| Engine | Cost | Needs |
|---|---|---|
| Gemini | generous free tier with a daily limit (*) | Gemini key |
| ElevenLabs | generous free tier with 10k credits | ElevenLabs key |
| Azure | free allowance, then per character | Azure Speech key |
| Edge | free, online | Settings → *Set up the free voices* |
| Offline voices, Piper (German, English) | free, no network | Settings → *Set up the free voices* |
| Offline voices, Kokoro (English, nicer) | free, no network, needs a strong device | Settings → *Set up Kokoro small* (98 MB) or *large* (333 MB) |
| Your own speech server (Chatterbox, Qwen TTS, Kokoro …) | free, runs on your PC | a server with the OpenAI interface, see below |

*Set up the free voices* downloads extra packages into your save folder. On Debian and Ubuntu it needs the system package
`python3-venv`. The game runs without all this, and not every system can
install both: if it fails on your phone, use one of the others.

Kokoro sounds better than Piper but needs a lot more computing: on a phone with a Snapdragon 865 one second of speech takes 1 to 2
seconds, and several times as long while Android slows the game down in the background. The large one has the cleaner sound and 27
voices, takes about as long as the small one and needs about 500 MB of memory while it speaks. Choose one under *Offline voices*. On weaker devices, switch on *Voice line by line*: the first
line plays as soon as it is ready, and the next ones are made while you listen or read the narration.

(*) If you use Gemini for both the game master and the voices, they share the limits of your key.

### Your own speech server

On a PC with a good graphics card, speech models like Chatterbox or Qwen3-TTS run for free and without a limit. The game doesn't install
them, it only talks to them: any server with the OpenAI interface (`/v1/audio/speech`) should do, for example
[Chatterbox-TTS-Server](https://github.com/devnen/Chatterbox-TTS-Server) or
[Qwen3-TTS-Openai-Fastapi](https://github.com/groxaxo/Qwen3-TTS-Openai-Fastapi).

1. Start the speech server on the PC.
2. Settings → *TTS engine* → *Your own speech server*, type in its address, for example `http://127.0.0.1:8004/v1`.
3. *Load voices*, listen to them, check who is male and who is female, save.

- **Playing on the phone?** Then take the address the PC has in your Wi-Fi, for example `http://192.168.0.10:8004/v1`. The speech server must
  allow access from your network. The connection is not encrypted, so use it only at home.
- **German or another language:** Chatterbox *Turbo* speaks only English, choose Chatterbox *Multilingual* in its settings.
- The model field can usually stay as it is. If the server wants another name, its error message says so.

## Music and sounds (optional)

The game plays what fits the moment: the background, a fight, a boss, a dangerous place, a bar, the start. Several files take turns at random, a
single one loops, and a voice makes the music quieter.

- **Your own files:** Settings → *Music and sounds* → *Add files*, or put them into `neon-ash-save/music/neon_ash/` yourself, in the folders `ambient`, `combat`,
  `boss`, `danger`, `bar` and `title`. An empty folder is no problem, something that fits plays instead.
- **Every world has folders of its own.** Until you fill them, the music of Neon Ash plays. The settings choose for each world which collection
  and which background it uses.
- MP3 is fine. With `ffmpeg` installed (Termux: `pkg install ffmpeg`), files you add are made smaller by themselves if that is worth it.
- **Background sounds** loop below the music: voices in a bar, traffic, a market, and the weather on top while you are outside. They have folders of
  their own in `neon-ash-save/sounds/` ([list](game/sounds/README.md)). An empty one is silent.
- **For a world of your own** you can choose files right in the form of the world generator, or leave it and add them later.
- On and off and the volume belong to the device, also for guests.

## Pictures (optional)

Settings → *Enable pictures*. A place is painted when you reach it for the first time, everyone who speaks gets a portrait.
No turn waits for a picture.

| Engine | Cost | Needs |
|---|---|---|
| Pollinations | free | nothing |
| Cloudflare Workers AI | free daily allowance | account ID and API token |
| Gemini | uses your Gemini key | Gemini key |

---

## Your save and your keys

Everything of yours is in the folder `neon-ash-save` in your home folder (another place: environment variable `NEON_ASH_SAVE`).
To move the game to another device, copy that folder.

- **API keys are in `settings.json` in there**, as plain text and only on your device. Don't share that file. A key is sent to the
  provider it belongs to and to nobody else.
- A new game archives the old one in `archive/`, nothing is deleted.
- The save is checked after every turn and repaired from a backup if it is damaged.
- The server answers only to the device it runs on. Other devices can't reach it. Playing together opens a second door for guests, which knows neither settings nor keys.

---

## Not there yet

- iPhone and iPad: no way to run the game on the device itself.
- World events while you are away.

**Planned next:**

---

## For developers

```
start.py            starts server and browser
install.sh / .ps1   installers
game/web.py         small web server on Python's own http.server
game/server.py      addresses of the page: turns, voices, pictures, settings
game/gm.py          the game master: one request per turn, fallbacks, streaming
game/engine.py      the rules; every change of the save is one of its commands
game/turn.py        takes the model's answer apart and books it
game/hud.py         builds the page from the save, as small nodes; page.html draws them
game/world.py       worlds, goods and the tables with all numbers
game/prompts/       the prompts: scene, world, goods
game/lang/          all texts the player sees (en.json, de.json)
game/data/          skills, voices              game/worlds/     the built-in world, in the format of every world
tests/              python3 -m unittest discover -s tests
```

A turn: `engine.py act` prints where things stand and rolls for the pressed button → one request → `turn.py` saves the scene and runs
its `DO:` line through `engine.py`. The model never touches a file and never sees a shell, and a button can only start known commands.

Another language for buttons and menus: translate `game/lang/en.json`, then `python3 game/i18n.py install <code> <file>`.

---

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md): use it, change it and share it for free, for any noncommercial purpose. Selling it is not
allowed.
