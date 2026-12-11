import sys
from pathlib import Path
import unittest
import queue
import time
import threading
from unittest.mock import patch
from pchess_irc_fixture import Server
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import msxpi_game_irc as irc
from msxpi_game_irc import Peer, IRC, PLAYER_TTL, chat_text, chat_rows

class Transport(unittest.TestCase):
    def setUp(self):
        # A scripted socket that runs dry is a dead link; do not redial it.
        old=irc.RECONNECT_WINDOW; irc.RECONNECT_WINDOW=0
        self.addCleanup(setattr,irc,'RECONNECT_WINDOW',old)
    def test_intentional_disconnect_is_not_network_failure(self):
        client=self.client([])
        client.closed=True
        client.reader()
        self.assertIsNone(client.error)

    def test_sasl_success_before_join(self):
        client=self.client([b':s CAP * ACK :sasl\r\nAUTHENTICATE :+\r\n:s 903 requested :OK\r\n:s 001 requested :Welcome\r\n'])
        client.account='testaccount'
        client.password='testpass#='
        client.auth_phase='cap'
        client.reader()
        self.assertTrue(client.authenticated)
        self.assertEqual(client.sent[0],'AUTHENTICATE PLAIN')
        self.assertEqual(client.sent[-2:],['CAP END','JOIN #msxpi'])
        self.assertEqual(client.password,'')

    def test_sasl_failure_does_not_join(self):
        client=self.client([b':s 904 requested :bad password\r\n'])
        client.account='testaccount'
        client.password='secret'
        client.auth_phase='result'
        client.reader()
        self.assertEqual(client.error,'Lobby login failed 904')
        self.assertEqual(client.sent,[])
        self.assertEqual(client.password,'')

    def test_credentials_require_tls(self):
        with patch.dict('os.environ',PCHESS_IRC_TLS='0'):
            with self.assertRaisesRegex(ValueError,'requires TLS'):
                IRC({'IRCACCOUNT':'test','IRCPASSWORD':'secret'})

    def test_two_socket_clients_private_game(self):
        server=Server(('127.0.0.1',0))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        clients=[]
        def wait_for(predicate):
            deadline=time.monotonic()+3
            while not predicate():
                for client in clients: client.poll()
                if time.monotonic()>deadline: self.fail('IRC fixture timed out')
                time.sleep(.01)
        try:
            for nick in ('Alice','Bob'):
                with patch.dict('os.environ',PCHESS_IRC_HOST='127.0.0.1',
                    PCHESS_IRC_PORT=str(server.server_address[1]),PCHESS_IRC_TLS='0',
                    PCHESS_IRC_NICK=nick,PCHESS_IRC_TRACE='0'):
                    clients.append(IRC())
            a,b=clients
            wait_for(lambda: a.ready and b.ready)
            a.peer.seek()
            wait_for(lambda: 'Alice' in b.peer.players)
            a.peer.offer('Bob')
            wait_for(lambda: b.peer.invite is not None)
            b.peer.accept()
            wait_for(lambda: a.peer.phase==b.peer.phase=='playing')
            a.peer.move('e4')
            wait_for(lambda: len(b.peer.history)==1 and not a.peer.pending)
            b.peer.move('e5')
            wait_for(lambda: len(a.peer.history)==2 and not b.peer.pending)
            self.assertEqual(a.peer.board.fen(),b.peer.board.fen())
            self.assertTrue(all(text=='PCH1 SEEK' for _,target,text in server.transcript if target=='#msxpi'))
        finally:
            for client in clients: client.close()
            server.shutdown()
            server.server_close()

    def client(self, chunks):
        class Socket:
            def recv(self, size): return chunks.pop(0) if chunks else b''
            def close(self): pass
        client=IRC.__new__(IRC)
        client.sock=Socket()
        client.nick='requested'
        client.account=''
        client.password=''
        client.authenticated=False
        client.auth_phase='none'
        client.peer=Peer(client.nick,client.message)
        client.ready=False
        client.error=None
        client.messages=queue.Queue(256)
        client.chat=queue.Queue(64)
        client.started=time.monotonic()
        client.sent=[]
        client.line=client.sent.append
        return client

    def test_chat_is_queued_apart_from_game_messages(self):
        client=self.client([b':server 001 actual :Welcome\r\n:actual!u@h JOIN :#msxpi\r\n'
            b':bob!u@h PRIVMSG #msxpi :hello all\r\n'
            b':bob!u@h PRIVMSG actual :\x01ACTION waves\x01\r\n'
            b':bob!u@h PRIVMSG actual :PCH1 SEEK\r\n'])
        client.reader()
        self.assertEqual(client.chat.get_nowait(),('bob','#msxpi','hello all'))
        self.assertTrue(client.chat.empty())
        self.assertEqual(client.messages.get_nowait(),('bob','actual','PCH1 SEEK'))

    def test_poker_lobby_lines_are_not_chat(self):
        client=self.client([b':server 001 actual :Welcome\r\n:actual!u@h JOIN :#msxpi\r\n'
            b':host!u@h PRIVMSG #msxpi :PKR1 TABLE club1 irc 7/9 1500 20\r\n'
            b':host!u@h PRIVMSG #msxpi :hello all\r\n'])
        client.reader()
        # The announcement is lobby traffic (messages), not a chat row; the
        # PChess peer ignores it and the next line is normal chat.
        self.assertEqual(client.chat.get_nowait(),('host','#msxpi','hello all'))
        self.assertTrue(client.chat.empty())
        client.peer.receive(*client.messages.get_nowait())
        self.assertEqual(client.peer.take_chat(),([],0))

    def test_chat_flood_is_bounded_and_does_not_touch_the_move_queue(self):
        lines=b''.join(b':bob!u@h PRIVMSG #msxpi :spam %d\r\n' % n for n in range(300))
        client=self.client([b':server 001 actual :Welcome\r\n:actual!u@h JOIN :#msxpi\r\n'+lines+
                            b':bob!u@h PRIVMSG actual :PCH1 SEEK\r\n'])
        client.reader()
        self.assertEqual(client.chat.qsize(),64)
        self.assertEqual(client.messages.get_nowait(),('bob','actual','PCH1 SEEK'))

    def test_fragmented_registration_ping_and_private_message(self):
        client=self.client([b':server 001 actual :Welcome\r\nPI',
            b'NG :token\r\n:actual!u@h JOIN :#msxpi\r\n'
            b'@time=x :other!u@h PRIVMSG actual :PCH1 SEEK\r\n'])
        client.reader()
        self.assertEqual(client.nick,'actual')
        self.assertEqual(client.peer.nick,'actual')
        self.assertTrue(client.ready)
        self.assertEqual(client.sent,['JOIN #msxpi','PONG :token'])
        self.assertEqual(client.messages.get_nowait(),('other','actual','PCH1 SEEK'))
        self.assertEqual(client.error,'Lobby disconnected')

    def test_send_before_join_is_rejected(self):
        client=self.client([])
        with self.assertRaisesRegex(ValueError,'not ready'):
            client.message('#msxpi','PCH1 SEEK')
        self.assertEqual(client.sent,[])

    def test_join_rejection_is_reported(self):
        client=self.client([b':server 474 nick #msxpi :Banned\r\n'])
        client.reader()
        self.assertEqual(client.error,'#msxpi: Banned')
        self.assertFalse(client.ready)

    def test_no_such_nick_stays_in_lobby(self):
        client=self.client([b':server 401 nick bob :No such nick/channel\r\n'])
        client.peer.peer='bob'; client.peer.match='0'*16; client.peer.phase='offered'
        client.reader()
        self.assertEqual(client.error,'Lobby disconnected')
        self.assertEqual(client.peer.status,'bob: No such nick')
        self.assertEqual(client.peer.phase,'lobby')
        self.assertIsNone(client.peer.peer)

    def test_account_requirement_fits_msx_status(self):
        client=self.client([b':server 477 nick peer :You need to be identified to a registered account to message this user\r\n'])
        client.reader()
        self.assertEqual(client.error,'Lobby account login required (477)')
        self.assertLessEqual(len(client.error),47)

class Protocol(unittest.TestCase):
    def setUp(self):
        self.messages=[]
        self.a=Peer('Alice',lambda target,text:self.messages.append(('Alice',target,text)))
        self.b=Peer('Bob',lambda target,text:self.messages.append(('Bob',target,text)))
    def deliver(self):
        while self.messages:
            sender,target,text=self.messages.pop(0)
            (self.a if target=='Alice' else self.b).receive(sender,target,text)
    def start(self):
        self.a.offer('Bob'); self.deliver(); self.b.accept(); self.deliver()
    def test_chat_text_uses_only_font_characters(self):
        self.assertEqual(chat_text("  hello,   World! caf\u00e9 <b> "),"HELLO, WORLD! CAF? ?B?")
        self.assertEqual(len(chat_text('x'*500)),100)
        self.assertEqual(chat_text('\x00\r\n'),'')

    def test_chat_rows_wrap_to_the_row_width(self):
        rows=chat_rows('Alice','WORD '*30)
        self.assertTrue(rows[0].startswith('ALICE: WORD'))
        self.assertTrue(all(len(r)<=42 for r in rows))
        self.assertTrue(all(r.startswith('  ') for r in rows[1:]))
        self.assertEqual(chat_rows('A'*16,'X')[0],'AAAAAAAAAAAA: X')

    def test_chat_goes_to_the_channel_until_matched_then_private(self):
        self.a.say('anyone for chess?')
        self.assertEqual(self.messages[-1],('Alice','#msxpi','ANYONE FOR CHESS?'))
        self.start()
        self.a.say('good luck')
        self.assertEqual(self.messages[-1],('Alice','Bob','GOOD LUCK'))
        with self.assertRaises(ValueError): self.a.say('   ')

    def test_chat_cannot_forge_a_game_message(self):
        self.start()
        self.a.say('PCH1 RESIGN '+self.a.match)
        self.assertTrue(self.messages[-1][2].startswith(' PCH1'))
        self.deliver()
        self.assertIsNone(self.b.result)

    def test_private_chat_from_the_opponent_is_queued_and_read(self):
        self.start()
        self.b.chat_in('Alice','Bob','hi there')
        self.assertEqual(self.b.snapshot()['chat_unread'],1)
        rows,left=self.b.take_chat()
        self.assertEqual((rows,left),([(1,'ALICE: HI THERE')],0))
        self.assertEqual(self.b.snapshot()['chat_unread'],0)

    def test_chat_from_strangers_and_self_is_ignored(self):
        self.start()
        self.b.chat_in('Mallory','Bob','psst')              # private, not the opponent
        self.b.chat_in('Mallory','#elsewhere','psst')       # some other channel
        self.b.chat_in('Bob','#msxpi','echo')               # own message
        self.assertEqual(self.b.take_chat(),([],0))
        self.b.chat_in('Mallory','#msxpi','lobby talk')     # the lobby channel is open
        self.assertEqual(self.b.take_chat()[0],[(0,'MALLORY: LOBBY TALK')])

    def test_chat_rows_are_taken_five_at_a_time_and_oldest_dropped(self):
        for n in range(8): self.b.chat_in('Alice','#msxpi','LINE %d'%n)
        rows,left=self.b.take_chat(5)
        self.assertEqual((len(rows),left),(5,3))
        for n in range(200): self.b.chat_in('Alice','#msxpi','X')
        self.assertEqual(len(self.b.chat),64)

    def test_channel_is_only_discovery(self):
        self.a.seek()
        self.assertEqual(self.messages,[('Alice','#msxpi','PCH1 SEEK')])
        self.deliver()
        self.assertIn('Alice',self.b.players)
        with self.assertRaises(ValueError): self.a.seek()
        self.start()
        self.a.move('e4')
        self.assertTrue(all(target!='#msxpi' for _,target,_ in self.messages))
    def test_draw_offer_accept_and_decline(self):
        self.start()
        with self.assertRaises(ValueError): self.b.draw()   # not Bob's move
        self.a.draw(); self.deliver()
        self.assertEqual(self.b.snapshot()['status'],'OPPONENT OFFERS DRAW - ESC MENU')
        self.a.move('e4'); self.deliver()                   # own move keeps it
        self.b.move('e5'); self.deliver()                   # Bob moves: declined
        self.assertIsNone(self.a.draw_offer); self.assertIsNone(self.b.draw_offer)
        self.a.draw(); self.deliver(); self.b.draw(); self.deliver()
        for peer in (self.a,self.b):
            state=peer.snapshot()
            self.assertEqual((state['status'],state['over']),('DRAW AGREED',True))
        with self.assertRaises(ValueError): self.a.move('d4')
    def test_resign(self):
        self.start(); self.a.move('e4'); self.deliver()
        self.b.resign(); self.deliver()
        for peer in (self.a,self.b):
            self.assertEqual(peer.snapshot()['status'],'BLACK RESIGNED - WHITE WINS')
            self.assertTrue(peer.snapshot()['over'])
        with self.assertRaises(ValueError): self.a.resign()
    def test_rematch_without_returning_to_lobby(self):
        self.start(); self.a.move('e4'); self.deliver()
        self.b.resign(); self.deliver()
        self.b.offer('Alice'); self.deliver()               # loser invites back
        self.assertEqual(self.a.snapshot()['status'],'INVITE Bob PRESS 8')
        self.a.accept(); self.deliver()
        for peer in (self.a,self.b):
            state=peer.snapshot()
            self.assertFalse(state['over']); self.assertEqual(state['ply'],0)
            self.assertEqual(state['history'],[])
        self.assertTrue(self.b.side); self.assertFalse(self.a.side)
        self.b.move('d4'); self.deliver()
        self.assertEqual(self.a.board.fen(),self.b.board.fen())
    def test_moves_ack_duplicate(self):
        self.start(); self.a.move('e4')
        frame=self.messages[0]
        self.deliver()
        self.assertIsNone(self.a.pending)
        self.b.receive(*frame); self.deliver()
        self.assertEqual(len(self.b.board.move_stack),1)
        self.b.move('e5'); self.deliver()
        self.assertEqual(self.a.board.fen(),self.b.board.fen())
    def test_forged_and_public_moves_ignored(self):
        self.start(); self.a.move('e4')
        sender,target,text=self.messages[0]
        self.b.receive('Mallory',target,text)
        self.b.receive(sender,'#msxpi',text)
        self.assertEqual(len(self.b.board.move_stack),0)
        self.deliver()
    def test_no_play_before_accept(self):
        self.a.offer('Bob'); self.deliver()
        with self.assertRaises(ValueError): self.a.move('e4')
        self.assertEqual(self.b.phase,'lobby')
    def test_bad_hash_does_not_apply(self):
        self.start(); self.a.move('e4')
        sender,target,text=self.messages.pop()
        bad=text.rsplit(' ',1)[0]+' 0000000000000000'
        self.b.receive(sender,target,bad)
        self.assertEqual(len(self.b.board.move_stack),0)
        self.assertEqual(self.b.phase,'error')
    def test_players_lists_recent_seekers_and_offers(self):
        self.a.seek(); self.deliver()
        self.b.receive('Carol','#msxpi','PCH1 SEEK')
        self.assertEqual(self.b.recent_players(),['Carol','Alice'])
        self.b.players['Alice']-=PLAYER_TTL
        self.assertEqual(self.b.recent_players(),['Carol'])
        self.b.no_such_nick('carol')
        self.assertEqual(self.b.recent_players(),[])
        self.a.offer('Bob'); self.deliver()
        self.assertEqual(self.b.recent_players(),['Alice'])
    def test_status_names_colours(self):
        self.start()
        self.assertEqual(self.a.status,'YOU ARE WHITE - YOUR MOVE')
        self.assertEqual(self.b.status,'YOU ARE BLACK - Alice MOVES')
        self.assertTrue(self.a.snapshot()['matched'])
        self.assertEqual(self.b.snapshot()['opponent'],'Alice')
        self.assertEqual(self.b.snapshot()['side'],1)
        self.a.move('e4'); self.deliver()
        self.assertEqual(self.a.status,'YOU ARE WHITE - Bob MOVES')
        self.assertEqual(self.b.status,'YOU ARE BLACK - YOUR MOVE')
    def test_missing_ack_retries_then_stops(self):
        self.start(); self.a.move('e4')
        for i in range(4):
            message,_,retries=self.a.pending
            self.a.pending=(message,0,retries)
            self.a.tick()
        self.assertEqual(self.a.phase,'error')
        self.assertEqual(len(self.a.board.move_stack),1)

class Rooms(unittest.TestCase):
    ROOM='#pchess-club7'
    def setUp(self):
        self.messages=[]
        self.peers={}
        for nick in ('Alice','Bob','Carol'):
            self.peers[nick]=Peer(nick,lambda target,text,nick=nick:self.messages.append((nick,target,text)),self.ROOM)
        self.members=[]
    def join(self,nick):
        self.members.append(nick)
        self.peers[nick].announce_room()
    def deliver(self):
        while self.messages:
            sender,target,text=self.messages.pop(0)
            names=self.members if target==self.ROOM else [target]
            for name in names:
                if name!=sender: self.peers[name].receive(sender,target,text)
    def test_lower_nick_offers_and_plays_white(self):
        self.join('Bob'); self.deliver()
        self.assertEqual(self.peers['Bob'].status,'ROOM CLUB7 - WAITING')
        self.join('Alice'); self.deliver()
        a,b=self.peers['Alice'],self.peers['Bob']
        self.assertEqual((a.phase,b.phase),('playing','playing'))
        self.assertTrue(a.side); self.assertFalse(b.side)
        self.assertEqual(a.peer,'Bob')
        a.move('e4'); self.deliver()
        self.assertEqual(b.history,['e4'])
    def test_join_order_does_not_change_colours(self):
        self.join('Alice'); self.deliver(); self.join('Bob'); self.deliver()
        self.assertTrue(self.peers['Alice'].side)
        self.assertEqual(self.peers['Bob'].phase,'playing')
    def test_third_player_is_told_busy(self):
        self.join('Alice'); self.join('Bob'); self.deliver()
        self.join('Carol'); self.deliver()
        self.assertEqual(self.peers['Carol'].status,'ROOM BUSY - GAME IN PROGRESS')
        self.assertEqual(self.peers['Alice'].peer,'Bob')
    def test_rematch_after_game_over(self):
        self.join('Alice'); self.join('Bob'); self.deliver()
        a,b=self.peers['Alice'],self.peers['Bob']
        a.resign(); self.deliver()
        self.assertTrue(a.free() and b.free())
        b.announce_room(); self.deliver()
        self.assertEqual((a.phase,b.phase),('playing','playing'))
        self.assertEqual(len(a.board.move_stack),0)
    def test_lobby_commands_refused_in_room(self):
        with self.assertRaisesRegex(ValueError,'room'):
            self.peers['Alice'].seek()
    def test_lobby_seek_ignored_in_room(self):
        self.peers['Alice'].receive('Bob','#msxpi','PCH1 SEEK')
        self.assertEqual(self.peers['Alice'].players,{})

    def test_two_socket_clients_room_game(self):
        server=Server(('127.0.0.1',0))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        clients=[]
        def wait_for(predicate):
            deadline=time.monotonic()+3
            while not predicate():
                for client in clients: client.poll()
                if time.monotonic()>deadline: self.fail('IRC fixture timed out')
                time.sleep(.01)
        try:
            for nick in ('Zed','Amy'):
                with patch.dict('os.environ',PCHESS_IRC_HOST='127.0.0.1',
                    PCHESS_IRC_PORT=str(server.server_address[1]),PCHESS_IRC_TLS='0',
                    PCHESS_IRC_NICK=nick,PCHESS_IRC_TRACE='0'):
                    clients.append(IRC(None,self.ROOM))
                wait_for(lambda: all(c.ready for c in clients))
            z,a=clients
            wait_for(lambda: a.peer.phase==z.peer.phase=='playing')
            self.assertTrue(a.peer.side)
            a.peer.move('d4')
            wait_for(lambda: len(z.peer.history)==1 and not a.peer.pending)
            self.assertFalse(any(t=='#msxpi' for _,t,_ in server.transcript))
        finally:
            for client in clients: client.close()
            server.shutdown()
            server.server_close()

    def test_room_chat_between_two_socket_clients(self):
        server=Server(('127.0.0.1',0))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        clients=[]
        def wait_for(predicate):
            deadline=time.monotonic()+3
            while not predicate():
                for client in clients: client.poll()
                if time.monotonic()>deadline: self.fail('IRC fixture timed out')
                time.sleep(.01)
        try:
            for nick in ('Zed','Amy'):
                with patch.dict('os.environ',PCHESS_IRC_HOST='127.0.0.1',
                    PCHESS_IRC_PORT=str(server.server_address[1]),PCHESS_IRC_TLS='0',
                    PCHESS_IRC_NICK=nick,PCHESS_IRC_TRACE='0'):
                    clients.append(IRC(None,self.ROOM))
                wait_for(lambda: all(c.ready for c in clients))
            z,a=clients
            wait_for(lambda: a.peer.phase==z.peer.phase=='playing')
            a.peer.say('gl hf')
            wait_for(lambda: z.peer.chat)
            self.assertEqual(z.peer.take_chat(),([(1,'AMY: GL HF')],0))
            z.peer.say('thanks')
            wait_for(lambda: a.peer.chat)
            self.assertEqual(a.peer.take_chat(),([(1,'ZED: THANKS')],0))
            a.peer.move('d4')
            wait_for(lambda: len(z.peer.history)==1 and not a.peer.pending)
        finally:
            for client in clients: client.close()
            server.shutdown()
            server.server_close()

class Reconnect(unittest.TestCase):
    """A dropped IRC link is redialled with the same nick and the game goes on."""
    ROOM='#pchess-club7'
    def setUp(self):
        self.server=Server(('127.0.0.1',0))
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.clients=[]
        self.addCleanup(self.stop)
    def stop(self):
        for client in self.clients: client.close()
        self.server.shutdown(); self.server.server_close()
    def wait_for(self,predicate,seconds=3):
        deadline=time.monotonic()+seconds
        while not predicate():
            for client in self.clients:
                try: client.poll()
                except ValueError: pass
            if time.monotonic()>deadline: self.fail('IRC fixture timed out')
            time.sleep(.01)
    def start(self):
        for nick in ('Zed','Amy'):
            with patch.dict('os.environ',PCHESS_IRC_HOST='127.0.0.1',
                PCHESS_IRC_PORT=str(self.server.server_address[1]),PCHESS_IRC_TLS='0',
                PCHESS_IRC_NICK=nick,PCHESS_IRC_TRACE='0'):
                self.clients.append(IRC(None,self.ROOM))
            self.wait_for(lambda: all(c.ready for c in self.clients))
        z,a=self.clients
        self.wait_for(lambda: a.peer.phase==z.peer.phase=='playing')
        a.peer.move('d4')
        self.wait_for(lambda: len(z.peer.history)==1 and not a.peer.pending)
        return z,a
    def drop(self,nick):
        link=self.server.clients[nick]
        link.connection.shutdown(2)

    def test_game_continues_after_the_link_drops(self):
        z,a=self.start()
        self.drop('Amy')
        self.wait_for(lambda: a.reconnecting)
        self.assertTrue(a.peer.offline)
        self.assertEqual(a.peer.snapshot()['status'],'IRC LINK LOST - RECONNECTING')
        with self.assertRaisesRegex(ValueError,'RECONNECTING'): a.peer.resign()
        self.wait_for(lambda: a.ready and not a.reconnecting,seconds=8)
        self.assertFalse(a.peer.offline)
        self.assertEqual(a.peer.phase,'playing')
        self.assertEqual(a.peer.snapshot()['status'],a.peer.turn_status())
        z.peer.move('d5')
        self.wait_for(lambda: len(a.peer.history)==2 and not z.peer.pending)
        a.peer.move('c4')
        self.wait_for(lambda: len(z.peer.history)==3 and not a.peer.pending)
        self.assertEqual(a.peer.board.fen(),z.peer.board.fen())

    def test_waits_while_the_old_connection_holds_the_nick(self):
        self.server.ghost_delay=3
        z,a=self.start()
        self.drop('Amy')
        self.wait_for(lambda: a.reconnecting)
        self.wait_for(lambda: a.ready and not a.reconnecting,seconds=15)
        self.assertEqual(a.nick,'Amy')
        self.assertEqual(a.peer.phase,'playing')

    def test_opponent_keeps_resending_while_we_are_away(self):
        self.server.ghost_delay=3
        z,a=self.start()
        self.drop('Amy')
        self.wait_for(lambda: a.reconnecting)
        z.peer.move('d5')                       # Amy is offline: the server answers 401
        self.wait_for(lambda: z.peer.peer_gone is not None,seconds=8)
        self.wait_for(lambda: len(a.peer.history)==2 and not z.peer.pending,seconds=25)
        self.assertEqual(z.peer.phase,'playing')   # no PEER TIMEOUT
        self.assertEqual(a.peer.board.fen(),z.peer.board.fen())

    def test_gives_up_after_the_window(self):
        z,a=self.start()
        self.server.ghost_delay=60
        old=irc.RECONNECT_WINDOW; irc.RECONNECT_WINDOW=3
        self.addCleanup(setattr,irc,'RECONNECT_WINDOW',old)
        self.drop('Amy')
        self.wait_for(lambda: a.error is not None,seconds=10)
        with self.assertRaisesRegex(ValueError,'LOBBY DISCONNECTED - PRESS 5'): a.poll()


class CrossedInvites:
    """Both players invite each other, or an invite is never answered."""
    PEER = None

    def wire(self, *names):
        self.inbox = []
        self.peers = {n: self.PEER(n, lambda target, text, n=n: self.inbox.append((n, target, text)))
                      for n in names}
        return [self.peers[n] for n in names]

    def pump(self):
        while self.inbox:
            sender, target, text = self.inbox.pop(0)
            for nick, peer in self.peers.items():
                if nick.lower() == target.lower():
                    peer.receive(sender, target, text)

    def test_both_invite_each_other_and_a_game_starts(self):
        a, b = self.wire('alice', 'bob')
        a.offer('bob'); b.offer('alice'); self.pump()
        self.assertEqual((a.phase, b.phase), ('playing', 'playing'))
        self.assertEqual((a.peer, b.peer), ('bob', 'alice'))
        self.assertNotEqual(a.side, b.side)

    def test_inviting_someone_who_invited_you_accepts_instead(self):
        a, b = self.wire('alice', 'bob')
        a.offer('bob'); self.pump()
        b.offer('alice'); self.pump()
        self.assertEqual((a.phase, b.phase), ('playing', 'playing'))

    def test_seek_and_accept_work_while_an_invite_is_pending(self):
        a, b = self.wire('alice', 'bob')
        a.offer('bob')                      # never delivered
        a.seek()                            # was "Already in a match"
        self.assertEqual(a.status, 'SEEK SENT')

    def test_an_unanswered_invite_times_out(self):
        a, b = self.wire('alice', 'bob')
        a.offer('bob')
        a.offered_at -= 61
        a.tick()
        self.assertEqual(a.phase, 'lobby')
        self.assertEqual(a.status, 'INVITE TIMED OUT')
        self.assertTrue(a.free())


class ChessCrossedInvites(CrossedInvites, unittest.TestCase):
    PEER = Peer


if __name__=='__main__': unittest.main()
