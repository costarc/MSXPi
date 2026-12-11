"""PPOKER's PKR1 IRC lobby: announcements, chat and the MSX lobby packet.

Run from software/Server/Python/tests (python-chess is needed for the IRC
class, as for the PChess tests):

    python -m unittest test_poker_lobby -v
"""
import os
import sys
import threading
import time
import unittest
from pathlib import Path

from pchess_irc_fixture import Server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import msxpi_poker as p
from msxpi_game_irc import IRC
from msxpi_poker_irc import PokerPeer


def made_peer(nick='MSXONE'):
    sent = []
    return PokerPeer(nick, lambda target, text: sent.append((target, text))), sent


class Announcements(unittest.TestCase):
    def setUp(self):
        self.peer, self.sent = made_peer()

    def test_table_is_listed_and_refreshed(self):
        self.peer.receive('X68KPI', '#msxpi', 'PKR1 TABLE club1 tcp=10.0.0.2:7001 7/9 1500 20')
        self.assertEqual(self.peer.rows(), ['TABLE CLUB1 7/9 1500 20'])
        self.assertEqual(self.peer.snapshot()['status'], 'TABLE CLUB1 ANNOUNCED')
        # One host, one row: a seat change replaces the previous announcement.
        self.peer.receive('X68KPI', '#msxpi', 'PKR1 TABLE club1 tcp=10.0.0.2:7001 6/9 1500 20')
        self.assertEqual(self.peer.rows(), ['TABLE CLUB1 6/9 1500 20'])
        self.assertEqual(len(self.peer.tables), 1)

    def test_tables_are_listed_by_room(self):
        self.peer.receive('B', '#msxpi', 'PKR1 TABLE zebra irc 2/9 1000 50')
        self.peer.receive('A', '#msxpi', 'PKR1 TABLE attic ppoker=http://10.0.0.3:5090 8/9 1500 20')
        self.assertEqual(self.peer.rows(), ['TABLE ATTIC 8/9 1500 20', 'TABLE ZEBRA 2/9 1000 50'])

    def test_bad_announcements_are_ignored(self):
        for text in ('PKR1 TABLE', 'PKR1 TABLE bad-room irc 1/9 1000 50',
                     'PKR1 TABLE club1 irc one/9 1000 50',
                     'PKR1 TABLE club1 irc 1/9 x 50',
                     'PCH1 TABLE club1 irc 1/9 1000 50'):
            self.peer.receive('HOST', '#msxpi', text)
        self.assertEqual(self.peer.rows(), [])
        # A private line and our own announcement are not lobby news either.
        self.peer.receive('HOST', 'MSXONE', 'PKR1 TABLE club1 irc 1/9 1000 50')
        self.peer.announce('club1', 'irc', 1, 9, 1000, 50)
        self.assertEqual(self.peer.rows(), [])

    def test_a_table_ages_out(self):
        self.peer.receive('HOST', '#msxpi', 'PKR1 TABLE club1 irc 1/9 1000 50')
        when, row = self.peer.tables['club1']
        self.peer.tables['club1'] = (when - 601, row)
        self.assertEqual(self.peer.rows(), [])

    def test_seek_is_announced_once_a_minute(self):
        self.peer.seek()
        self.assertEqual(self.sent, [('#msxpi', 'PKR1 SEEK')])
        with self.assertRaisesRegex(ValueError, 'Wait'):
            self.peer.seek()
        self.peer.last_seek -= 61
        self.peer.seek()
        self.assertEqual(len(self.sent), 2)


class Chat(unittest.TestCase):
    def setUp(self):
        self.peer, self.sent = made_peer()

    def test_chat_is_queued_and_cannot_forge_an_announcement(self):
        self.peer.chat_in('HOST', '#msxpi', 'hi msx')
        self.assertEqual(self.peer.take_chat(), ([(0, 'HOST: HI MSX')], 0))
        self.peer.say('PKR1 TABLE fake irc 9/9 1 1')
        self.assertEqual(self.sent[-1], ('#msxpi', ' PKR1 TABLE FAKE IRC 9/9 1 1'))
        self.peer.say('hello all')
        self.assertEqual(self.sent[-1], ('#msxpi', 'HELLO ALL'))
        with self.assertRaisesRegex(ValueError, 'Nothing'):
            self.peer.say('   ')

    def test_private_and_own_lines_are_not_lobby_chat(self):
        self.peer.chat_in('HOST', 'MSXONE', 'private line')
        self.peer.chat_in('MSXONE', '#msxpi', 'echo')
        self.peer.chat_in('HOST', '#other', 'other room')
        self.assertEqual(self.peer.take_chat(), ([], 0))

    def test_chat_rows_are_bounded(self):
        for n in range(100):
            self.peer.chat_in('HOST', '#msxpi', 'line %d' % n)
        self.assertEqual(len(self.peer.chat), 64)
        rows, left = self.peer.take_chat(5)
        self.assertEqual((len(rows), left), (5, 59))


class Packet(unittest.TestCase):
    def test_lobby_packet_layout(self):
        packet = p.lobby_packet(['TABLE CLUB1 7/9 1500 20', 'X' * 60], 3, 'table club1')
        self.assertEqual(len(packet), 256)
        self.assertEqual(packet[0:4], b'POKR')
        self.assertEqual((packet[4], packet[5]), (0, ord('L')))
        self.assertEqual(packet[240], 2)
        self.assertEqual(packet[241], 3)
        self.assertEqual(packet[8:8 + 23], b'TABLE CLUB1 7/9 1500 20')
        self.assertEqual(packet[8 + 44:8 + 44 + 42], b'X' * 42)
        self.assertEqual(packet[208:248].split(b'\x00')[0], b'TABLE CLUB1')
        self.assertEqual(packet[255], sum(packet[0:255]) & 0xFF)

    def test_lobby_packet_holds_four_rows_before_the_status(self):
        packet = p.lobby_packet(['ROW %d' % i for i in range(6)], 0, 'LOBBY')
        self.assertEqual(packet[240], 4)
        self.assertEqual(packet[8 + 3 * 44:8 + 3 * 44 + 5], b'ROW 3')
        self.assertEqual(packet[8 + 4 * 44:208], bytes(208 - (8 + 4 * 44)))


class Commands(unittest.TestCase):
    """The `poker lobby` command against the IRC fixture, as the MSX sends it."""

    def setUp(self):
        self.server = Server(('127.0.0.1', 0))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        os.environ.update(PCHESS_IRC_HOST='127.0.0.1',
                          PCHESS_IRC_PORT=str(self.server.server_address[1]),
                          PCHESS_IRC_TLS='0', PCHESS_IRC_TRACE='0')
        os.environ['PCHESS_IRC_NICK'] = 'HOST'
        self.host = IRC(None, None, PokerPeer)
        del os.environ['PCHESS_IRC_NICK']
        self.config = {'IRCNICK': 'MSXONE', 'IRCADDR': '127.0.0.1',
                       'PCHESSIRCPORT': str(self.server.server_address[1]), 'IRCTLS': '0'}
        self.addCleanup(self.stop)

    def stop(self):
        if p._poker_irc is not None:
            p._poker_irc.close()
            p._poker_irc = None
        self.host.close()
        for key in ('PCHESS_IRC_HOST', 'PCHESS_IRC_PORT', 'PCHESS_IRC_TLS',
                    'PCHESS_IRC_TRACE', 'PCHESS_IRC_NICK'):
            os.environ.pop(key, None)
        self.server.shutdown()
        self.server.server_close()

    def wait(self, predicate, seconds=5):
        deadline = time.monotonic() + seconds
        while not predicate():
            # The host is a bare IRC client: poll it so its queues move.
            try:
                self.host.poll()
            except ValueError:
                pass
            if time.monotonic() > deadline:
                self.fail('IRC fixture timed out')
            time.sleep(.01)

    def test_lobby_commands_over_the_fixture(self):
        self.wait(lambda: self.host.ready)
        packet = p.handle_command('lobby', self.config)
        self.assertEqual((packet[0:4], packet[5]), (b'POKR', ord('L')))
        self.wait(lambda: p._poker_irc is not None and p._poker_irc.ready)
        # A host on the channel announces a table; the next poll lists it.
        self.host.peer.announce('club1', 'ppoker=http://10.0.0.2:5090,irc', 7, 9, 1500, 20)
        self.wait(lambda: b'CLUB1' in p.handle_command('lobby', self.config)[8:192])
        packet = p.handle_command('lobby', self.config)
        self.assertEqual(packet[240], 1)
        self.assertIn(b'TABLE CLUB1 7/9 1500 20', packet[8:192])
        # The MSX line goes out on #msxpi and the other client reads it.
        packet = p.handle_command('lobby say hi host', self.config)
        self.assertEqual(packet[5], ord('L'))
        self.wait(lambda: self.host.peer.chat)
        self.assertEqual(self.host.peer.take_chat(), ([(0, 'MSXONE: HI HOST')], 0))
        # ...and the other client's answer reaches the MSX chat packet.
        self.host.peer.say('welcome msx')

        def answer():
            reply = p.handle_command('lobby chat', self.config)
            return reply if reply[5] == ord('C') and b'WELCOME MSX' in reply[8:192] else None

        self.wait(lambda: answer() is not None)
        # One SEEK a minute, then the error packet says why.
        self.assertEqual(p.handle_command('lobby seek', self.config)[5], ord('L'))
        self.wait(lambda: any(text == 'PKR1 SEEK' for _sender, target, text
                              in self.server.transcript if target == '#msxpi'))
        again = p.handle_command('lobby seek', self.config)
        self.assertEqual(again[5], ord('E'))
        self.assertIn('WAIT', again[208:248].decode('ascii'))
        closed = p.handle_command('lobby close', self.config)
        self.assertEqual(closed[5], ord('L'))
        self.assertIn('CLOSED', closed[208:248].decode('ascii'))


if __name__ == '__main__':
    unittest.main()
