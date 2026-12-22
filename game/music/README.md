# Music that comes with the game

One folder per world, in it one folder per situation. Several files: one after the other at random. One file: it loops.

| Folder | Plays |
|---|---|
| `ambient` | in the background, whenever nothing else fits |
| `combat` | in a fight |
| `boss` | in a fight against a boss (empty: `combat`) |
| `danger` | in dangerous places, 4 or 5 of 5 (empty: the background) |
| `bar` | in bars (empty: the background) |
| `title` | while a world and a character are made (empty: `ambient`) |

MP3, M4A, OGG, Opus, FLAC and WAV work. `python3 game/music.py shrink game/music` makes big files smaller (needs ffmpeg). M4A and MP3 play in every browser.
Players put their own music into `neon-ash-save/music/`, not here: an update replaces this folder.

## Where the music is from

Everything in here is published with the game, so only add what may be passed on, and name it here.

| File | Title | Artist | Licence | Source |
|---|---|---|---|---|
