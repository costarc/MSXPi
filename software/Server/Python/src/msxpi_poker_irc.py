"""PKR1 IRC lobby for PPOKER: table announcements and chat in #msxpi.

The wire format is the X68000 poker client's, so a PC, an X68000 and an MSXPi
read the same channel:

  PKR1 SEEK                                        who hosts?  (once a minute)
  PKR1 TABLE <room> <routes> <free>/<seats> <stack> <bb>

`routes` is a comma list: `tcp=<ip>:<port>` for the X68000 game,
`ppoker=http://<ip>:<port>` for MSXPi's PPOKER and `irc` for private-message
play.  A channel line that begins `PKR1` is a lobby message, never chat; a
chat line that would begin with it goes out with a leading space.

PPOKER only lists the announcements: the game itself is still the relay
(`poker join ROOM`), so the routes are not used here.  The peer runs on
msxpi_game_irc.IRC (connection, redial, SASL) like PChess and PCheckers do,
and IRC.read_loop sends `PKR1` lines to messages, so neither game can draw
one as chat.
"""
import collections
import re
import time

from msxpi_game_irc import CHAT_QUEUE, CHAT_ROW, chat_rows, chat_text, fold

# A table that has not announced itself for ten minutes is gone: the X68000
# announces when it opens, when the seat count changes and on a SEEK, never
# on a timer, so a dead host must simply age out.
TABLE_TTL = 600

# The X68000 allows one SEEK a minute, by a key press.
SEEK_INTERVAL = 60

TABLE = re.compile(r'[A-Za-z0-9]{1,16}')
SEATS = re.compile(r'\d{1,2}/\d{1,2}')
NUMBER = re.compile(r'\d{1,6}')


class PokerPeer:
    """The poker side of the IRC lobby: tables above, chat below."""

    PREFIX = 'PKR1 '
    LOBBY = '#msxpi'

    def __init__(self, nick, send, room=None):
        self.nick = nick
        self.send = send
        self.room = None            # only the lobby channel; a table is a relay
        self.phase = 'lobby'        # what IRC.read_loop checks for its status
        self.status = 'LOBBY'
        self.offline = False        # our IRC link is down and being re-established
        self.last_seek = -SEEK_INTERVAL
        self.tables = {}            # room.lower() -> (when, one 42-character row)
        self.chat = collections.deque(maxlen=CHAT_QUEUE)

    # -- for the IRC class ------------------------------------------------
    def channel(self):
        return self.LOBBY

    def free(self):
        return True

    def announce_room(self):
        pass                        # a table is joined with `poker join`, not IRC

    def no_such_nick(self, nick):
        self.status = (nick + ': No such nick')[:47]

    def link_restored(self):
        self.status = ('LOBBY ' + self.nick)[:47]

    # -- commands from the MSX -------------------------------------------
    def seek(self):
        if time.monotonic() - self.last_seek < SEEK_INTERVAL:
            raise ValueError('Wait before announcing again')
        self.send(self.LOBBY, 'PKR1 SEEK')
        self.last_seek = time.monotonic()
        self.status = 'SEEK SENT'

    def announce(self, room, routes, free, seats, stack, bb):
        """Say our own table the way an X68000 host does (used by the tests)."""
        if not TABLE.fullmatch(room or ''):
            raise ValueError('Room: 1-16 letters or digits')
        self.send(self.LOBBY, 'PKR1 TABLE %s %s %d/%d %d %d'
                  % (room.upper(), routes, free, seats, stack, bb))

    def say(self, text):
        text = chat_text(text)
        if not text:
            raise ValueError('Nothing to say')
        # A chat line must never be mistaken for a lobby announcement.
        if text.startswith('PKR1'):
            text = ' ' + text
        self.send(self.LOBBY, text)

    def take_chat(self, count=5):
        rows = [self.chat.popleft() for _ in range(min(count, len(self.chat)))]
        return rows, len(self.chat)

    def rows(self):
        """One row per table that announced itself lately, ordered by room."""
        self.tick()
        return [row for _room, (_when, row) in sorted(self.tables.items())]

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        for room in list(self.tables):
            if now - self.tables[room][0] > TABLE_TTL:
                del self.tables[room]

    # -- lines from IRC ---------------------------------------------------
    def chat_in(self, sender, target, text):
        if fold(sender) == fold(self.nick) or fold(target) != fold(self.LOBBY):
            return
        text = chat_text(text)
        if text:
            self.chat.extend((0, row) for row in chat_rows(sender, text))

    def receive(self, sender, target, text):
        fields = text.split()
        if len(fields) < 2 or fields[0] != 'PKR1' or fold(sender) == fold(self.nick):
            return
        if fold(target) != fold(self.LOBBY):
            return
        if fields[1] == 'SEEK' and len(fields) == 2:
            self.status = (sender.upper() + ' SEEKS A TABLE')[:47]
        elif fields[1] == 'TABLE' and len(fields) >= 7:
            room, seats, stack, bb = fields[2], fields[4], fields[5], fields[6]
            if not (TABLE.fullmatch(room) and SEATS.fullmatch(seats)
                    and NUMBER.fullmatch(stack) and NUMBER.fullmatch(bb)):
                return
            row = ('TABLE %s %s %s %s' % (room.upper(), seats, stack, bb))[:CHAT_ROW]
            self.tables[room.lower()] = (time.monotonic(), row)
            self.status = ('TABLE %s ANNOUNCED' % room.upper())[:47]

    def snapshot(self):
        status = 'IRC LINK LOST - RECONNECTING' if self.offline else self.status
        return dict(status=status[:47], tables=self.rows(), chat_unread=len(self.chat))
