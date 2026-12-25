<p align="center">
<img src="screenshots/banner.svg" width="100%" alt="Neon Ash: a neon sign in the rain, its last letter turning to ash. Somebody with an umbrella stands in front of it.">
</p>

<p align="center">
<b>A text RPG in your browser, in a dark cyberpunk city or in any world you can think of.</b><br>
Free, on your phone or PC, alone or with friends.
</p>

<p align="center">
<a href="#quickstart">Quickstart</a> ·
<a href="#how-it-plays">How it plays</a> ·
<a href="#playing-together">Multiplayer</a> ·
<a href="#your-own-world">Your own world</a> ·
<a href="#voices">Voices</a> ·
<a href="#which-model">Models</a> ·
<a href="docs/rules.md">Rules</a> (<a href="docs/rules.de.md">Deutsch</a>)
</p>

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

An AI model tells the story, and the game does the rest: it rolls the dice, runs fights and shops, keeps your money, wounds, gear and
jobs, draws the map, paints the places and reads every scene aloud with a voice for each character. Music and sounds follow what happens.

- **Made for smartphones first:** one column, big buttons, everything within reach of your thumb, and the voices keep going while you use
  another app. On a wide screen the quests and the character sheet open next to the story.
- **Any world you like:** write *"pirates in a sea of clouds"*, and the [world generator](#your-own-world) builds a playable world from it.
- **Up to four players,** in the same Wi-Fi or over the internet. Only the host installs the game.
- **Runs on** Android, Windows, macOS, Linux and a Raspberry Pi. It needs Python 3.9 or newer and nothing else.
- **English and German** built in. The story itself can be told in any language.

The included world is inspired by Cyberpunk RED and its rule set. The game is young and playable, so expect changes.

### Why I built this

***I was sick of all the expensive subscriptions and paywalls that such apps expect us to pay! I know that we can have the same kind of
fun FOR FREE, including voices, images and visual-novel-style storytelling. All without paying a dime!***

- It won't eat millions of tokens just for the setup!
- It won't greet you with a crash because some too weak model produced malformed JSON files!
- It won't require you to connect your expensive paid API! You *can* connect a paid provider if you want to. You just don't need one.
- And the game itself will NEVER charge you anything!

I've enjoyed playing Voyage a lot! And while they offer free multiplayer, which is really fair, playing solo with all the nice features
gets pretty expensive, fast! That's why I've built this. I hope you'll enjoy it :-)

---

# Quickstart

Four steps, and everything in them is free.

### 1. Install

**Android:** install [Termux](https://f-droid.org/packages/com.termux/) (the version from F-Droid), open it and paste this line.
**Linux, macOS, Raspberry Pi:** paste it in a terminal.

```sh
curl -fsSL https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.sh | sh
```

**Windows:** open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.ps1 | iex
```

The script gets Python if it is missing, creates the command `neon-ash` and opens the game at **http://127.0.0.1:8001/**.
Other ways to install it are [further down](#other-ways-to-install).

> [!IMPORTANT]
> On a phone, set the battery usage of Termux and of your browser to *Unrestricted* (Android's settings → Apps). Otherwise Android may
> stop the game or the voices in the background.

### 2. Get two free keys

One from [Google AI Studio](https://aistudio.google.com/apikey), one from [OpenRouter](https://openrouter.ai/settings/keys). With two
providers the game goes on when one of them is busy or out of quota.

### 3. Copy my setup

This is how I play. Everything here works without paying, and you find all of it in the game's settings.

| Setting | My choice |
|---|---|
| **Game master** | *First choice:* Google Gemini, `gemini-3.5-flash-lite`<br>*Fallback:* OpenRouter, `nvidia/nemotron-3.5-lightning:free` |
| **Decision model** | OpenRouter, `perplexity/pplx-decider-v1.3:free`. [Optional, but worth it](#the-decision-model): fewer pointless rolls, and the game forgets less |
| **Voices** | Press *Set up the free voices* and *Set up Kokoro large*. Then *Voice new scenes automatically*, *Read the whole scene*, Edge voices for the narrator, Kokoro large for the characters ([step by step](#voices)) |
| **Pictures** | on, with Pollinations (no key needed) |
| **Story** | on the stage, pace *relaxed*, difficulty *normal* |
| **Playing together** | 180 seconds for a round, so there is time to talk |
| **Language** | English, the voices are at their best there |

The game master is the only thing you really need. Press **Test** next to a model to see whether it answers; the rest can wait until
after your first scene.

### 4. Play

Choose a language and a world, create your character, and press one of the suggested actions or type your own.

| | |
|---|---|
| Start it again | `neon-ash` in the terminal, or the icon *Neon Ash* on the desktop (Linux: also in the app menu) |
| Start it in the background | `neon-ash --background` gives the terminal back, `neon-ash --stop` ends it |
| Take a break | *⏸ Pause* above the story, then *Continue* |
| End it | Settings → *End the game*, or Ctrl+C in the terminal |
| Update | `neon-ash update` (Windows: `py "$HOME\neon-ash\start.py" --update`) |

> [!TIP]
> Something in the story is wrong, a forgotten person or an item you can't use? AI makes mistakes. Ask **❔ Echo**, next to the text
> field: it checks the game and offers a correction that you can pass on to the game master.

---

# In detail

**The game:** [How it plays](#how-it-plays) · [Playing together](#playing-together) · [Your own world](#your-own-world)<br>
**The setup:** [Which model?](#which-model) · [Voices](#voices) · [Music and sounds](#music-and-sounds) · [Pictures](#pictures)<br>
**The rest:** [Other ways to install](#other-ways-to-install) · [Updates and home screen](#updates-and-home-screen) · [Your save and your keys](#your-save-and-your-keys) · [For developers](#for-developers)

## How it plays

**Actions and dice.** Risky buttons show your chance: 🟢 good (80 % and more), 🟡 open, 🔴 risky (below 35 %). The game rolls the dice and
shows them before the story goes on, and "Try again" after an error keeps the same roll. How hard rolls are is up to you: Settings →
*Difficulty of the rolls*. The [rules](docs/rules.md) are the same in every world.

**The stage.** The newest scene plays like a visual novel: the place behind, who speaks in front, one line per tap. With voices on, the
lines follow the recording. *Hide text* shows only the picture, a tap on a face shows it large, and *Log* shows everything told so far.
On a phone, ▴ above the story folds the values and tabs away. The settings can switch the stage off.

**People.** The faces above the text field are the people you can talk to, in the room or over the radio. Tap one and type, or put your
words in quotes. They answer at once, and you get three things to say next. Everyone you meet becomes a contact you can call from
anywhere, no roll needed. In Neon Ash you know two people from the start.

**Fights** have buttons for attack, cover and flight. Opponents have hit points and strike back. 🍀 uses a point of luck for the next roll.

**Your character** starts with 15 skills and 3 free points, and learns talents (30) and abilities (23, active and passive) later. You spend the experience yourself. Implants take a ripperdoc, and they cost humanity. Crimes have witnesses, witnesses call the police, and whoever is caught sits in a cell until they serve their time or find a way out.
Quests, character, inventory and map have their own tabs, and so does every shop, each with other goods. The map lifts its fog where the
story takes you.

**The pace** (Settings → *Pace of the story*) goes from calm, with time to rest, talk and plan, to hot, one threat after the other.

**The assistant** ❔ Echo answers questions about the rules, the world and your own game. It is no turn: nothing happens in the story. One
question is one request to your model.

## Playing together

Up to four play, each on a device of their own. Only the host installs the game, and only the host needs a model. The others just need a browser.

1. Settings → *Playing together* → *Let others in*. The others open the address shown there and type in the code.
2. **Not in the same Wi-Fi?** *Over the internet* gives the game a link of its own, without an account and without changing your router.
   *Share the link with the code* sends it. The first time it downloads [cloudflared](https://github.com/cloudflare/cloudflared).
3. Everybody makes a character. Then you play in rounds, see the [rules](docs/rules.md).

- Everybody can be at a place of their own. The map shows where the others are, and you meet again when you go there.
- You see what the others have chosen, with their name on the button they pressed, and who is writing just now. *💬 Chat* is for the
  players among themselves: it costs no turn, and the game master never reads it.
- *⏸ Pause* stops the clock of the round for all. When the host pauses, the game is paused on every device and goes on everywhere together.
- The link is another one each time. Whoever comes back with the same name gets their character back.
- What goes over the internet runs through Cloudflare, encrypted on the way. Only the page for guests can be reached.

> [!NOTE]
> On Android, host with Termux. Inside [Kai](#other-ways-to-install) multiplayer probably won't work.

## Your own world

*Neon Ash* is only the world that comes with the game. The **world generator** makes new ones:

1. Start a new game. After the language you choose the world: *Neon Ash*, one you made before, or the form for a new one.
2. Write down your idea. One sentence is enough, and there are buttons with ideas to begin with: fantasy, western, space, noir, wasteland,
   pirates. If you like, add the place and time, the mood, the opponents, and what must **not** appear.
3. The model invents the places and the roads between them, the roles, the opponents, the factions and the goods of the shops. The game
   checks all of it and adds the numbers, so every world is playable and fair by the same rules.

This needs a model that can write a longer list. If the result can't be used, try again or take a stronger model for it.

Your worlds are files in `neon-ash-save/worlds/`. You can play them again, change them in a text editor, or give them to a friend.

## Which model?

The game works with any AI provider that has an OpenAI-compatible address, or with a local model (Ollama). The two in [my setup](#3-copy-my-setup)
are free. Free offers have limits and change from time to time, so check the provider's page.

In Settings → *Game master*, pick a provider and enter your key. *Load models* shows what the provider has: type a part of the name (for
example `free`) and tap one. *+ Fallback model* adds the next one.

- **Small and fast is a good choice.** The model only writes the scene. It needs no tool calls, no big context window and no skill with
  numbers, and with a fast one a turn takes a few seconds. Paid models work too, but they are no real advantage here.
- **One request per turn**, sometimes a second one for a roll or a missing line. A request has about 5,000 characters, in the first turn
  and in the hundredth. Only the goods for the shops (once per game) and a world of your own (two longer requests) are asked for separately.
- **Nothing depends on the model's memory.** Every request carries the facts from your save. You can change the model in the middle of
  the game, or stop for a month.
- **Thinking only costs time.** The game switches it off where the provider allows it.
- **Avoid routers that pick a random model for you.** Sooner or later you get one that is too weak.

### The decision model

A second, tiny model that writes nothing and only judges. It answers short questions: does a roll make sense, was something handed over,
does somebody owe or resent something, where is everybody? The game decides and books. You get fewer pointless rolls, debts nobody
forgets, and a map that keeps up with the story, for about half a second per turn.

Settings → *Decision model* → *OpenRouter*, with `perplexity/pplx-decider-v1.3:free`. If OpenRouter is one of your models above, its key is
used here too: choose it, press *Test*, done. In our test it answered all 60 questions about 20 scenes correctly, half of them in German.
Google's `gemini-decision-1` works as well (57 of 60). Without a decision model, or when it does not answer, the game goes by its own rules.

## Voices

Settings → *Enable voice narration*. New scenes are read as soon as they are there, each character with a fitting voice. A scene is voiced
once and kept: hearing it again costs nothing.

**Our tip for English games: free, quick and good-sounding.**

1. Settings → *Set up the free voices* and *Set up Kokoro large*.
2. *Voices* → *Read the whole scene*.
3. *The narrator speaks with* → *Edge voices*.
4. *TTS engine* → *Offline on the device*, and under *Offline voices* → *Kokoro large*.

Edge has the narration ready within about 3 seconds, and meanwhile Kokoro voices the characters, ready by the time you reach their lines.
In German games the characters speak with Piper, as Kokoro speaks only English.

**Only conversations** is the standard until you change it: you read the narration, and each character speaks when you turn to their line on
the stage. The narration is mostly the biggest part of a scene, so this spares a lot of the free quotas.

| Engine | Cost | Needs |
|---|---|---|
| Gemini | generous free tier with a daily limit, shared with the game master if both use the same key | Gemini key |
| ElevenLabs | generous free tier with 10k credits | ElevenLabs key |
| Azure | free allowance, then per character | Azure Speech key |
| Edge | free, online | *Set up the free voices* |
| Piper, offline (German, English) | free, no network | *Set up the free voices* |
| Kokoro, offline (English, nicer) | free, no network, needs a strong device | *Set up Kokoro small* (98 MB) or *large* (333 MB) |
| Your own speech server | free, runs on your PC | a server with the OpenAI interface, see below |

*Set up the free voices* downloads extra packages into your save folder. On Debian and Ubuntu it needs the system package `python3-venv`.
Not every system can install both: if it fails on your phone, use one of the others.

<details>
<summary><b>Is my device strong enough for Kokoro?</b></summary>

Kokoro sounds better than Piper but needs a lot more computing: on a phone with a Snapdragon 865 one second of speech takes 1 to 2 seconds,
and several times as long while Android slows the game down in the background. The large one has the cleaner sound and 27 voices, takes
about as long as the small one and needs about 500 MB of memory while it speaks.

It runs fine on most devices. On a weaker one, take Kokoro small or switch on *Voice line by line*: the first line plays as soon as it is
ready, and the next ones are made while you listen or read.
</details>

<details>
<summary><b>Your own speech server (Chatterbox, Qwen TTS, Kokoro …)</b></summary>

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
</details>

## Music and sounds

The game plays what fits the moment: the background, a fight, a boss, a dangerous place, a bar, the start. Several files take turns at
random, a single one loops, and a voice makes the music quieter. On and off and the volume belong to the device, also for guests.

- **Your own files:** Settings → *Music and sounds* → *Add files*, or put them into `neon-ash-save/music/neon_ash/` yourself, in the folders
  `ambient`, `combat`, `boss`, `danger`, `bar` and `title`. An empty folder is no problem, something that fits plays instead.
- **Every world has folders of its own.** Until you fill them, the music of Neon Ash plays. The settings choose for each world which
  collection and which background it uses, and the form of the world generator takes files as well.
- **Background sounds** loop below the music: voices in a bar, traffic, a market, and the weather on top while you are outside. They have
  folders of their own in `neon-ash-save/sounds/` ([list](game/sounds/README.md)). An empty one is silent.
- MP3 is fine. With `ffmpeg` installed (Termux: `pkg install ffmpeg`), files you add are made smaller by themselves if that is worth it.

**Spotify stops while you play?** With *Voice new scenes automatically* on, the open game can pause other sound apps even when no voice is
playing, because the page has to keep the sound so that Android doesn't put it to sleep. Tap *⏸ Pause* when you take a break: the sound is
free for other apps and the battery is spared.

## Pictures

Settings → *Enable pictures*. A place is painted when you reach it for the first time, everyone who speaks gets a portrait. No turn waits
for a picture.

| Engine | Cost | Needs |
|---|---|---|
| Pollinations | free | nothing |
| Cloudflare Workers AI | free daily allowance | account ID and API token |
| Gemini | uses your Gemini key | Gemini key |

## Other ways to install

**By hand:** `git clone https://github.com/dtrail/Neon-Ash.git`, then `python3 Neon-Ash/start.py` (`--background` gives the terminal back,
`--stop` ends it, `--port 8010` uses another port).

<details>
<summary><b>Android without a shell: let an AI app do it, for example Kai 9000</b></summary>

Any AI app with a Linux sandbox should do, for example [Kai 9000](https://kai9000.com). Open a normal chat and paste this prompt:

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
Playing solo is fine. If you want to host a game for friends, install it with Termux.
</details>

## Updates and home screen

**Updating:** `neon-ash update` loads only if there is something new, and a running game goes on afterwards. Your save is not touched, and the
version before stays in `neon-ash.old`. Command unknown? Paste the install line once more.

**On the home screen of a phone:** open the game in your browser and choose *Add to home screen* in its menu. The link opens the page, but it
can't start the game: type `neon-ash --background` in Termux first. Is the command not found? Open a new terminal, or use the full path
that the installer shows at the end.

## Your save and your keys

Everything of yours is in the folder `neon-ash-save` in your home folder (another place: environment variable `NEON_ASH_SAVE`). To move the
game to another device, copy that folder.

- **API keys are in `settings.json` in there**, as plain text and only on your device. Don't share that file. A key is sent to the
  provider it belongs to and to nobody else.
- A new game archives the old one in `archive/`, nothing is deleted.
- The save is checked after every turn and repaired from a backup if it is damaged.
- The server answers only to the device it runs on. Playing together opens a second door for guests, which knows neither settings nor keys.

## Not there yet

- iPhone and iPad: no way to run the game on the device itself.
- World events while you are away.

## For developers

<details>
<summary><b>Files, a turn from the inside, tests and translations</b></summary>

```
start.py            starts server and browser
install.sh / .ps1   installers
game/web.py         small web server on Python's own http.server
game/server.py      addresses of the page: turns, voices, pictures, settings
game/gm.py          the game master: one request per turn, fallbacks, streaming
game/decide.py      the decision model: short questions, no text
game/engine.py      the rules; every change of the save is one of its commands
game/turn.py        takes the model's answer apart and books it
game/hud.py         builds the page from the save, as small nodes; page.html draws them
game/world.py       worlds, goods and the tables with all numbers
game/prompts/       the prompts: scene, world, goods
game/lang/          all texts the player sees (en.json, de.json)
game/data/          skills, voices
game/worlds/        the built-in world, in the format of every world
tests/              python3 -m unittest discover -s tests
```

A turn: `engine.py act` prints where things stand and rolls for the pressed button → one request → `turn.py` saves the scene and runs
its `DO:` line through `engine.py`. The model never touches a file and never sees a shell, and a button can only start known commands.

Another language for buttons and menus: translate `game/lang/en.json`, then `python3 game/i18n.py install <code> <file>`.
</details>

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md): use it, change it and share it for free, for any noncommercial purpose. Selling it is not allowed.
