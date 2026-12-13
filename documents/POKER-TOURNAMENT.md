# Poker Tournament (PPOKER)

A nine-seat no-limit Texas Hold'em tournament for MSXPi: one Pi hosts the table,
every other Pi forwards its player's commands to it, and each MSX draws the
table it is dealt. The rules, the cards and every chip move live on the host Pi;
a client cannot deal itself a card or bet chips it does not have.

## Why not PLAYNET

PLAYNET's link is a two-player lockstep channel: both sides run the same code and
exchange inputs so they see identical states. A nine-seat tournament is
server-authoritative - the dealer must keep hidden cards hidden, decide side pots
and expel a player who stops answering - which lockstep cannot express. PPOKER
therefore uses PLAYNET's *transport*, the MSXPi LINK2/C9 link the client already
speaks (`link_command`/`link_recv`, the same code as `transport_msxpi.asm` and
`c9link.asm`), and puts the shared state in one authoritative tournament on the
host Pi instead of in every MSX.

## Where things live

| File | What |
| --- | --- |
| `software/Client/src/ppoker.c` | MSX client (PChess-derived UI, SCREEN 5, Fusion-C) |
| `software/Server/Python/src/msxpi_poker.py` | tournament rules, packet snapshot, HTTP relay |
| `software/Server/Python/src/msxpi_cmd_web.py` | `poker` MSXPi command |
| `software/Server/Python/src/msxpi_poker_irc.py` | PKR1 IRC lobby: table announcements and chat in `#msxpi` |
| `software/Server/Python/tests/test_poker.py` | rules, packet, join/drop and relay tests |
| `software/Server/Python/tests/test_poker_lobby.py` | PKR1 parsing, table TTL, SEEK rate, chat routing |
| `software/Client/tests/poker_table_openmsx.py` | two emulated MSXPis: host, relay bots, ninth-seat late join, drawn table |
| `software/Client/tests/poker_lobby_openmsx.py` | emulated MSXPi: lobby table, lobby chat with a scripted IRC host |
| `software/tools/make_poker_cards.py` | regenerates the card tiles from the vector deck |

## Running a table

On the host Pi, put these in `msxpi.ini`:

```text
var POKERNICK=ALICE      # your name at the table (1-12 characters, uppercased)
var POKERROOM=attic      # the room you join by default
var POKERSTACK=1500      # starting stack, in chips
var POKERLEVELSECS=300   # seconds per blind level
var POKERLATE=4          # late registration stays open for this many levels
var POKERACTIONSECS=45   # seconds to act before an automatic check/fold
var POKERDROP=20         # seconds of silence before a seat is auto-checked/folded
var POKERGRACE=600       # seconds a dropped seat is held for its player to return
var POKERHANDDELAY=6     # seconds between hands
var POKERLISTEN=0.0.0.0  # where the host's relay listens
var POKERPORT=5090
```

The host runs `PPOKER`, presses `H` and types a room; its Pi starts the relay.
Every other player sets only

```text
var POKERNICK=BOB
var POKERRELAY=http://HOST:5090
var POKERROOM=attic
```

and presses `J`. The room name is 1-16 letters or digits. `POKERRELAY` may also
be set in the environment as `POKER_RELAY_URL`, and `POKERNICK` as `POKER_NICK`.

Without any `POKERRELAY`, a single Pi can host and play; the first `join` creates
the tournament on that Pi. `poker new ROOM` restarts a room, `poker leave`
gives up a seat, `poker rooms` lists what the host knows.

A host that opens the table alone waits for the others: the status line says
`WAITING FOR PLAYERS` and late registration stays open, so the table is never
crowned with a single player. Once a hand has been dealt, being left alone does
end the tournament.

Joining a room also remembers it as `POKERROOM`. The `poll` and action commands
that follow carry no room name, and over a relay the server needs one; this way
they stay at the table that was joined instead of falling back to another room.

## Command set

The MSX sends one plain-text command per poll: `join ROOM`, `host ROOM`,
`new ROOM`, `poll`, `peek`, `fold`, `check`, `call`, `bet N`, `raise N`,
`allin`, `say TEXT`, `chat`, `leave`, `nick NAME`, `rooms`.

`poll` is the heartbeat: it refreshes the table, marks the player connected and
returns the 256-byte snapshot. A player who stops polling is auto-checked or
folded after `POKERDROP` seconds (their seat still shows, marked `-`), and after
`POKERGRACE` the seat is released. Polling again with the same nickname before
then restores the seat, its stack and its cards.

## The relay

`POST /poker` with `{"cmd": "join attic", "nick": "BOB", "room": "attic"}` and
the reply `{"packet": "<512 hex digits>"}`; `{"error": "..."}` on failure (the
client reports the text in its status line). `say` may pass its text as
`"text"` instead of in the command. The relay keeps one tournament per room for
a day, so a table survives a client that forgets its room. Any error inside the
handler is returned as an error packet rather than a broken connection, so an
MSX never hangs on a poll.

## IRC lobby (PKR1)

`poker lobby` is the server's own IRC connection to `#msxpi`; it is never
forwarded to a relay. The wire format is the X68000 client's, so a PC, an
X68000 and an MSXPi read the same channel:

```text
PKR1 SEEK
PKR1 TABLE <room> <routes> <free>/<seats> <stack> <bb>
```

`routes` is a comma list: `tcp=<ip>:<port>` for the X68000 game,
`ppoker=http://<ip>:<port>` for PPOKER and `irc` for private-message play.
PPOKER only lists the announcements; the table is still joined with
`poker join ROOM`, so the routes are not used. SEEK is a user action and is
allowed once a minute, like the X68000's key. A table is kept for 10 minutes
after its last announcement, because the host announces when it opens, when
the seat count changes and on a SEEK, never on a timer.

A channel line that starts `PKR1` is lobby traffic, never chat: the IRC reader
sends it to the lobby, the chat window filters it, and a chat line that would
start with `PKR1` goes out with a leading space.

The MSX commands are `poker lobby` (list and poll), `poker lobby seek`,
`poker lobby say TEXT`, `poker lobby chat` (up to five unread rows) and
`poker lobby close`. The reply is the usual 256-byte packet with byte 5 `L`:
up to four 42-character table rows at `8+i*44`, the status line at 208, the
row count at 240 and the unread chat count at 241. Four rows stop before 208;
a chat packet can carry five because it has no status line.

In PPOKER, `L` on the title opens the lobby. `S` sends a SEEK, `TAB` opens the
lobby chat (it needs no seat) and `ESC` closes the window. The lobby polls
once a second, so a new announcement or a chat line appears by itself.

## The packet: one fixed 256-byte reply

Every reply is 256 bytes, the size the MSXPi link already carries for PChess, so
the transport never has to frame anything. Integers are little-endian 16-bit
where marked `w`. Byte 255 is the low byte of the sum of bytes 0-254, and a bad
checksum drops the frame (the next poll brings a fresh one).

| Offset | Size | Meaning |
| --- | --- | --- |
| 0-3 | 4 | `POKR` magic |
| 4 | 1 | 1 for a table packet, 0 for chat and error packets |
| 5 | 1 | 1 for a table packet, `C` chat, `E` error |
| 6 | 1 | stage 0 wait, 1 preflop, 2 flop, 3 turn, 4 river, 5 showdown, 6 hand over, 7 tournament over |
| 7 | 1 | yours: 1 your turn, 2 in this hand, 4 folded, 8 all in, 16 no chips (out, or all in this hand), 32 button, 64 waiting, 128 disconnected |
| 8 | w | hand number |
| 10 | w | pot |
| 12 | 1 | your seat number, `0xFF` not seated |
| 13 | 1 | action sequence (bumped for every action, 0-249) |
| 14 | w | chips you must put in to call |
| 16 | w | smallest raise, as the total to raise to (current bet + minimum raise), or the minimum bet when there is none; never more than your stack + bet |
| 18 | w | your stack |
| 20 | w | your bet this street |
| 22 | 1 | seconds left on your action clock |
| 23 | 1 | players left in the tournament (a player all in this hand still counts) |
| 24 | 1 | blind level, 1-based |
| 25 | 1 | seats in use |
| 26 | w | small blind |
| 28 | w | big blind |
| 30 | 1 | flags2: 1 registration open, 2 hand over (stage 6), 4 showdown (stage 5) |
| 32-36 | 5 | board, card or `0xFF` |
| 37-38 | 2 | your hole cards |
| 39 | 1 | players left (same as 23, kept for the client's layout) |
| 41 | 1 | seconds until the next hand |
| 42 | 1 | drop grace, in seconds, capped at 255 |
| 44-53 | 10 | your hand in capitals (`FULL HOUSE`), empty before the flop |
| 64+16i | 16 | seat *i*, see below |
| 208-247 | 40 | status line, ASCII, up to 39 characters, zero padded (247 is always 0) |
| 248 | 1 | unread chat rows |
| 249 | 1 | 1 when the tournament is over |
| 250 | 1 | blind level, 1-based (same as 24) |
| 251 | 1 | seconds left in this blind level, capped at 255 |
| 252 | 1 | seats at a table (9) |
| 253 | 1 | packet layout version (1) |
| 255 | 1 | checksum |

Bytes not listed (31, 40, 43, 54-63, 254) are 0.

A card is one byte, `(rank-2)*4 + suit`, rank 0-12 for 2-A and suit 0-3 for
clubs, diamonds, hearts, spades; `0xFF` is no card. A card is only filled in
for your own seat and for players whose cards are face up at showdown; those
stay up through the hand-over screen until the next hand is dealt.

A seat record is 16 bytes: byte 0 flags (1 occupied, 2 in the hand, 4 folded,
8 all in, 16 no chips (out, or all in this hand), 32 button, 64 acting, 128 disconnected), byte 1 the
last action (0 none, 1 fold, 2 check, 3 call, 4 bet, 5 raise, 6 all in),
`+2` w stack, `+4` w bet, `+6` two cards, `+8` 6 bytes of nickname (the first six
letters, zero padded), `+14` w the amount of that action. An empty seat is all
zero except its cards, which are `0xFF`.

A chat packet (`4` = 0, `5` = `C`) carries up to five rows of 44 bytes from
offset 8: 42 characters of text and, at `+43`, 1 for a private message. Byte 240
is the row count and 241 the rows still queued; the client asks again while 241
is set. An error packet (`4` = 0, `5` = `E`) puts its text, up to 39 characters, at
offset 208 like a status line. The client reads a hand name from the packet rather than evaluating seven
cards on a Z80.

## Tournament rules

Blinds start at 10/20 with a 1500 stack and rise on the level clock; the button
moves each hand (heads-up posts the small blind on the button). A betting round
ends when everyone still in has matched the bet, the big blind gets their option
preflop, and a short all-in raise does not reopen the betting (the caller sees
`BET NOT REOPENED`). The part of a bet nobody matched is returned to its owner when
the round ends, and once nobody can bet any more (everyone else is all in) the
board runs out with no further action. All-ins build side pots, split pots divide odd chips to the
earliest seat left of the button, and a player with no chips after a hand is out.
Late registration and rejoining between hands are allowed for `POKERLATE`
levels; after that the table is closed to new seats. The last player standing
wins, and every client's status line says so.

## Tests

```text
cd software/Server/Python && python -m unittest tests.test_poker tests.test_poker_lobby
```

Covering the evaluator, blinds and the button, minimum raises and short
all-ins, side pots and split pots, the action clock and auto check/fold,
dropping and rejoining, late registration, a lone host waiting for players, the
packet fields and checksum, every command, and two players meeting over a real
relay on localhost.

The two-emulator scene runs on Windows (openMSX with the MSXPi extension):

```text
cd software/Client/tests && python poker_table_openmsx.py
```

It boots two MSX Pis, has the first host room T1, fills seats 2-8 from the relay,
joins the ninth seat from the second MSX mid-hand, and checks the drawn table
(nine named seats, my hole cards, the board and hand name) as well as the C key
on both clients. Frames are rendered to a folder of their own under
`work/ppoker-art/` (or `--art DIR`), printed at the end. `--ports A,B` and
`--relay-port N` (or `POKER_TEST_PORTS` / `POKER_TEST_RELAY_PORT`) move it off
the default ports 5071,5072 and 5090, so two runs can share one PC.

The lobby scene needs an openMSX MSXPi extension with the 1.6.1 BIOS
(`msxpibios.rom`, 32 KB): the older 1.2 ROM has no MSX-DOS and the boot falls
back to BASIC. `MSXPI_TEST_PORT` moves it off port 5046:

```text
cd software/Client/tests && MSXPI_TEST_PORT=5156 python poker_lobby_openmsx.py
```

It boots one MSXPi, opens the lobby with `L`, and checks the table a scripted
IRC host announces with `PKR1 TABLE`. It then opens the lobby chat with `TAB`,
types `hi host`, checks that the host reads `MSXONE: HI HOST` on `#msxpi`, and
that the answer `HOST: WELCOME MSX` appears on the MSX. No `PKR1` line may
reach a chat window.

```text
cd software/Client/tests && python poker_champion_openmsx.py
```

plays a heads-up tournament to the end on two emulated MSX Pis: the first hosts
room T2 with `POKERSTACK=60`, `POKERLEVELSECS=20` and `POKERHANDDELAY=1`, the
second joins, and both press `A` on every turn until one has every chip. It
checks the relay's champion (stage 7, one player left, byte 249), the loser's
zero stack, and that both MSXes draw the winner on the status line, `OVER` in
the panel and the loser's seat as `OUT`. Its default ports are 5075,5076 and
5092, so it can run next to `poker_table_openmsx.py`; it takes the same options.
