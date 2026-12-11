# PPoker

PPoker is a nine-seat no-limit Texas Hold'em tournament on SCREEN 5, built with
Fusion-C for any MSX2 (64 KB VRAM is enough). It is PChess's sibling: the same
MSXPi link code, the same VRAM tile cache and blitter, the same header/panel
look. The rules are not in here at all - the Pi deals every card, and this
program draws what its Pi sends back. `documents/POKER-TOURNAMENT.md` has the
protocol and the server side.

```text
PPOKER             play, using POKERNICK / POKERROOM / POKERRELAY from msxpi.ini
```

The first screen offers `J` join a table, `H` host a table and `N` set a
nickname; a host starts the relay its table answers on, and everyone else only
needs their Pi pointed at it with `POKERRELAY`.

## Keys

| Screen | Keys |
| --- | --- |
| Lobby | `J` join, `H` host, `N` nickname, `TAB` chat, `ESC` menu |
| Table | `F` fold, `C` check/call, `A` all in, `B` bet, `R` raise, `TAB` chat, `ESC` menu |
| Action menu | arrows move, `ENTER`/`SPACE` choose, or the letter above |
| Chat | `ENTER` sends (text is uppercased to what the font can draw), `ESC` closes |
| Nickname/amount prompts | type, `BACKSPACE` corrects, `ENTER` accepts, `ESC` cancels |

The table itself can be driven with `UP`/`DOWN` and `ENTER` on the action menu,
so the game is playable without remembering a key.

## The screen

```text
y=1    room, level, blinds, hand number, players left
y=9    panel: seat, stack, to call, minimum raise, pot, action clock
y=23   two of the nine pods, on the top edge of the table
x=0    three pods down the left side; x=210 three down the right side
y=44   pot, on the felt
y=54   the board, five shared cards
y=96   your hole cards
y=146  your own pod, the bottom one of the nine
y=164  your stack and hand name
y=174  the five actions, only while it is your turn
y=205  the status line
```

The table is the oval of `## The oval table` below; the pods rotate so that your
seat is always the bottom one.

Pods light their frame when they act, show `FOLD`, `ALLIN`, `WIN` for the
champion once the tournament is over, `-` for a
disconnected player and dim a stack of zero. Cards are drawn from 26x36 2bpp
tiles kept off screen: `software/tools/make_poker_cards.py` regenerates
`ppoker_cards.h` from David Bellot's vector deck (LGPL-2.1), building the suit
pips out of each ace and a 3x5 doubled rank font for the corners. The build uses
the committed header, so the deck is only needed to change the art.

Startup caches the 53 card tiles (13,356 bytes) and the 50-glyph font at VRAM
page 1 lines 256-496, then never reloads them; a refresh copies only the cells
whose card or character changed, exactly as PChess does with its board.

## The oval table

The table is the X68000 Poker Tournament's oval at a third of its size.
`code/poker/src/ui_x68k.c` in the book (branch `thread/poker`) centres it at
(384,236) with four ellipses and nine 156x44 pods; here the centre is (128,88).

| what | where |
| --- | --- |
| header | y=1: room, level, blinds, hand number, players left |
| panel | y=9: `SEAT n STK n CALL n MIN n` from x 0, then the pot and the clock from x 202; `OVER` joins the left part when the tournament ends, because only 54 pixels are left to the right edge |
| rail, rim, felt | three ellipses at (128,88): rail 162x112, rim 152x102, felt 140x92, so the table is x 47..209, y 32..144 |
| nine pods | 46x16, clockwise from the bottom: (128,154), (233,134), (233,104), (233,74), (170,23), (86,23), (23,74), (23,104), (23,134) |
| pot | `POT n` at (107,44), on the felt |
| board | five 26x36 cards at x 59+28i, y 54: x 59..197, y 54..90 |
| own cards | two 26x36 cards at x 102+28i, y 96: x 102..156, y 96..132 |
| my stack, hand name | one line at (0,164), under the bottom pod |
| actions | y 174, 183, 192, drawn only while it is your turn |
| status | y 205, unchanged |

Pod `pos` shows seat `(pos + seat - 1) % 9`, so your pod is always the bottom
one, gold framed, and the others rotate with it; the player on the clock gets a
yellow frame. Line 1 is `n NICK`: the seat digit, a space, a `>` for your own pod
and up to six letters of nickname, seven characters in 46 pixels. Line 2 is the
stack and then either a bet (`1460+20`) or one letter: `W` waiting, `F` folded,
`A` all in, `D` disconnected, `OUT` for a stack of zero, and `WIN` for the
champion once the tournament is over (that line shows WIN instead of the stack,
because the pod holds seven characters).

The pods sit outside the rail: the side pods touch the screen edges and the two
top pods are above the rail's top row, so no pod cuts into the rim and no pod's
stack line crosses the rail.

The screenshots of the shuffle-free table scene are
`documents/PPOKER-OVAL-DEFAULT-1.png` (seat 1 on the clock, the action menu
showing), `-2.png` (seat 9, whose pod is the bottom one) and `-3.png` (after the
key, no menu). `documents/PPOKER-OVAL-TABLE-1.png` and `-2.png` are the earlier
prototype, kept for comparison.

### Drawing the oval

`draw_all()` draws the rings row by row only while `oval_drawn` is 0, which is
when a table appears and again after every popup: `popup_close()` and the chat
window clear the screen, so they reset the flag. Each row is one LMMV fill with
its own three segment boundaries (black outside the rail, grey rail, the lighter
rim, felt).

The band behind the board and behind your cards is cleared with `oval_clear()`,
which draws the same rings for the rows of that band instead of one colour. That
is what removes the stray line: when the board shrinks, the cards' old right edge
used to stay as a 2-pixel line on the rim.

### Measured drawing cost

The bench behind `-DOVAL_TIMING` (`TIMING=1` in `make.bat`, `TIMING=1` before
`make.sh ppoker`) draws a full table ten times with a fake table and prints three
counts on the status line: `O` the oval alone from scratch, `R` a whole redraw
with nothing changed, `P` a whole redraw with the pot changing (as it does on a
bet). A jiffy is 20 ms. Canon V-25 profile in openMSX, the machine the other
scenes use, 100 % speed.

| what | 10 draws | one draw |
| --- | --- | --- |
| `O` the oval alone, from scratch | 1,462 jiffies | 146.2 jiffies = 2.92 s |
| `R` a full redraw, nothing changed | 219 jiffies | 21.9 jiffies = 438 ms |
| `P` a full redraw, the pot changing | 213 jiffies | 21.3 jiffies = 426 ms |
| the grid's full redraw, before this card | 125 jiffies | 12.5 jiffies = 250 ms |

- The oval is about 340 LMMV row fills, so a row costs about 9 ms: one VDP
  command per row, set up by the Z80 through Fusion-C. Any row-wise drawing
  costs the same, and on the X68000 four ellipses are 1,268 line calls and 1.1 s
  on a 10 MHz 68000, so the shape is not what is expensive.
- A redraw costs about 430 ms whether the pot changes or not: the fixed rows
  (header, panel, actions, status) are drawn every time and they dominate. Each
  pod remembers its two lines and each card its tile, so an unchanged pod, card
  or board is not redrawn; a pod that changes adds about 6 ms. A poll period is
  60 jiffies (1.2 s), so a redraw fits in it with room for the link.
- The oval cannot be cached off screen and restored with one HMMM: the visible
  screen is 212 of the 256 lines (27,136 of 32,768 bytes) and the card cache and
  the font live from line 256 on, so the free run is lines 212-255 = 5,632 bytes,
  while the oval's bounding box is 164x114 = 18,696 bytes. It is redrawn when it
  is needed, which costs 3 s once per table and once per popup.
- `poker_table_openmsx.py` checks the oval: the nine pods by ring position (with
  the rotation, for both clients), that no pod rectangle crosses the rail, the
  pot, the board strip, your two cards, the one-row panel, the hand name at y=164
  and the action menu only on your turn.

### What the screen gives up

The 3x3 grid's 62x56 panel column at x 194..255 is where the rim pods now sit, so
the eight panel rows are one 42-column line at y=9. Every field stays (seat,
stack, to call, minimum raise, pot, clock, `OVER`); none gets a second line.
Nicknames lose two letters in the pod's first line, and the action word becomes
one letter on the second. The stack and the hand name are one line, under the
bottom pod, instead of three lines beside your cards. Nothing else is dropped:
seat, nick, stack, action, your cards, hand name, pot, board, level, hand number,
players left, actions, clock, status.

The glyph tiles are 6x7 with a black background, so every string on the felt
paints a black patch: 46x10 for the pot, 150x9 for the stack and hand name, 54x7
for the pot column of the panel. A transparent text mode would need a second
50-glyph set (50 x 42 = 2,100 bytes of VRAM) and a transparent logical op; it is
not in this card.

## Building

`make.bat ppoker` on the normal tree (Fusion-C at
`Dev/MSX/MSX-C/WorkingFolder/fusion-c`). By hand, from `software/`:

```text
python tools/build_fusion46.py C-common/lib --fusion-c <fusion-c>
sdcc -mz80 -c C-common/lib/msxpi-bios.c
sdar -rc C-common/lib/msxpi-bios.lib msxpi-bios.rel
sdcc --code-loc 0x106 --data-loc 0x0 --disable-warning 196 -mz80 --no-std-crt0 \
     --opt-code-size fusion46.lib C-common/lib/msxpi-bios.lib -L C-common/lib \
     <fusion-c>/include/crt0_msxdos.rel Client/src/ppoker.c
hex2bin -e com ppoker.ihx
```

The result is about 34 KB, ending below `0x8900`, well inside the TPA of every
disk in `software/Client/tests/pchess_memory_test.py` (`PPOKER.COM` is checked
there too).

One switch builds the alternative: `TIMING=1` adds `-DOVAL_TIMING` (the oval
bench, which prints its jiffy counts at y=205 and waits for a key). It takes
effect as `set "TIMING=1"` before `make.bat ppoker`, or `TIMING=1 bash make.sh
ppoker`; the default build is the oval table and matches the committed
`target/ppoker.com` byte for byte.

## Tests

* `Server/Python/tests/test_poker.py` - the tournament rules, the packet and
  the relay (`python -m unittest tests.test_poker` from `Server/Python`).
* `Client/tests/poker_smoke_openmsx.py` - runs PPOKER.COM on an emulated Canon
  V-25 with no MSXPi: the lobby must draw, the join must fail with
  `NO MSXPI - CHECK THE INTERFACE` instead of hanging, and `ESC`/`EXIT TO DOS`
  must return to the prompt. It writes a PNG of every VRAM dump it takes.
* `Client/tests/poker_table_openmsx.py` - two emulated MSXPis on two servers:
  one hosts a room, the relay fills seats 2-8, the second joins as the ninth
  seat in the middle of a hand, and both act with `C`. It checks the drawn
  table (names, stacks, hole cards, board, hand name) and keeps the frames in
  their own folder under `work/ppoker-art/` (or `--art DIR`). `--ports A,B
  --relay-port N` (or `POKER_TEST_PORTS` / `POKER_TEST_RELAY_PORT`) replace
  the default ports 5071,5072 and 5090, so two runs can share one PC.
* `Client/tests/poker_champion_openmsx.py` - the same two MSXPis play a
  heads-up tournament to a champion (stack 60, fast blinds, both always all
  in) and check the end on the relay and as both MSXes draw it: the winner
  on the status line, `OVER` in the panel, the loser's seat `OUT`. Ports
  5075,5076 and relay 5092 by default, so it runs next to the table scene;
  the same `--ports`/`--relay-port`/`--art` options.
