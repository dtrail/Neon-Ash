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
| `title/Onycs - In Memoriam.opus` | In Memoriam | Onycs | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), music powered by BreakingCopyright | [YouTube](https://www.youtube.com/watch?v=6OdwGfJAR1U) |
| `ambient/Karl Casey - City of Drones.opus` | City of Drones | Music by Karl Casey @ White Bat Audio | free in any creative project with credit, not to be sold or passed on as a product of its own | [YouTube](https://www.youtube.com/watch?v=qYTHZCBpycg) |
| `combat/Karl Casey - The Kill Crew.opus` | The Kill Crew | Music by Karl Casey @ White Bat Audio | the same | [YouTube](https://www.youtube.com/watch?v=HlfQ56S2lck) |

Changed for the game: cover pictures taken out, evened out in loudness (-16 LUFS), some of them compressed anew. The licences above are those of the artists, not that of the game.
