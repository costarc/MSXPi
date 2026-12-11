"""PPOKER's IRC lobby on the MSXPi link, in openMSX.

One emulated MSX boots PPOKER, presses L and reads the lobby screen: it lists
the table a scripted host announces with `PKR1 TABLE`, the X68000 format.  TAB
then opens the lobby chat; the MSX says "hi host", the host reads the line on
#msxpi and answers, and the MSX chat window shows the answer.  A PKR1 line is
lobby traffic, never chat.

The MSXPi server runs against the pchess IRC fixture (loopback only), and the
lobby screen is read back from VRAM with PPOKER's own font.

    python poker_lobby_openmsx.py [path/to/ppoker.com]

Needs Python with python-chess, and openMSX with the MSXPi extension (set
OPENMSX if it is not on the default path).  The extension must carry the
1.6.1 BIOS (msxpibios.rom, 32 KB): the older 1.2 ROM has no MSX-DOS and the
boot falls back to BASIC.  MSXPI_TEST_PORT moves the server off port 5046.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOFTWARE = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SOFTWARE / 'Server/Python/src'))
sys.path.insert(0, str(SOFTWARE / 'Server/Python/tests'))
from pchess_irc_fixture import Server  # noqa: E402
from pchess_chat_openmsx import chat_lines  # noqa: E402
from msxpi_game_irc import IRC  # noqa: E402
from msxpi_poker_irc import PokerPeer  # noqa: E402
from poker_table_openmsx import OPENMSX, make_home, text_at  # noqa: E402

PROGRAM = Path(sys.argv[1] if len(sys.argv) > 1 else SOFTWARE / 'target/ppoker.com')
MSXPI_PORT = int(os.environ.get('MSXPI_TEST_PORT', '5046'))
TAB = '\\t'


def tcl_script(path, work, dumps):
    """Boot MSX-DOS into PPOKER, open the lobby, chat and quit."""
    path.write_text('''set save_settings_on_exit off
set msxpiserver_port %(port)d
set speed 100
set power on
set pause off
proc dump {name} {
    log "dump $name at [clock milliseconds]"
    set f [open "%(dumps)s/$name.vram" w]
    fconfigure $f -translation binary
    puts -nonewline $f [debug read_block VRAM 0 131072]
    close $f
}
proc log {msg} {
    set f [open "%(work)s/client.log" a]
    puts $f $msg
    close $f
}
proc white {addr} {
    set n 0
    for {set i 0} {$i < 40} {incr i} {
        set b [debug read VRAM [expr {$addr + $i}]]
        if {($b >> 4) == 15} {incr n}
        if {($b & 15) == 15} {incr n}
    }
    return $n
}
proc start {} { waitlobby }
proc waitlobby {} {
    # The two title lines at y=20 and y=32 are white; DOS never draws
    # PPOKER's font, so their pixels mean the lobby is on screen.
    if {[white 2560] > 20} {
        log "lobby drawn at [clock milliseconds], pressing L"
        type_via_keybuf "l"
        after time 6 dumplobby
    } else { after time 1 waitlobby }
}
proc dumplobby {} {
    dump lobby
    type_via_keybuf "%(tab)s"
    after time 4 typechat
}
proc typechat {} {
    log "typing the chat line at [clock milliseconds]"
    type_via_keybuf "hi host\\r"
    after time 4 {dump chatsent}
    after time 6 waitanswer
}
proc waitanswer {} { after time 4 {dump chatreceived}; after time 6 quitnow }
proc quitnow {} { log "done at [clock milliseconds]"; exit }
after time 24 {type_via_keybuf "PPOKER\\r"}
after time 30 start
after time 80 {if {![file exists "%(dumps)s/lobby.vram"]} {dump lobby}}
after time 170 {dump watchdog; exit}
''' % {'port': MSXPI_PORT, 'dumps': dumps.as_posix(), 'tab': TAB,
       'work': work.as_posix()})


class Host:
    """A scripted poker host on IRC: announces a table and answers the MSX."""

    def __init__(self, fixture):
        self.irc = IRC(None, None, PokerPeer)
        self.fixture = fixture
        self.error = None
        self.heard = []
        self.announced = self.said = False
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        try:
            while not self.irc.closed:
                self.irc.poll()
                # Announce when the MSX has joined, as a host does on opening.
                if (self.irc.ready and not self.announced
                        and 'MsxOne' in self.fixture.channels.get('#msxpi', ())):
                    self.irc.peer.announce('club1', 'ppoker=http://10.0.0.2:5090,irc',
                                           7, 9, 1500, 20)
                    self.announced = True
                if not self.said:
                    self.heard.extend(self.irc.peer.take_chat()[0])
                    if any(row.endswith('HI HOST') for _p, row in self.heard):
                        self.irc.peer.say('welcome msx')
                        self.said = True
                time.sleep(.1)
        except Exception as exc:
            self.error = exc


def main():
    if not PROGRAM.exists():
        print('FAIL: %s is missing (build it with software/make.sh ppoker)' % PROGRAM)
        return 1
    (SOFTWARE.parent / 'work').mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='poker-lobby-', dir=SOFTWARE.parent / 'work'))
    dumps = work / 'vram'
    dumps.mkdir()
    # A msxpi.ini names the drive the MSXPi extension serves, so the MSX
    # boots the same boot disk PPOKER.COM was put on.  The relay port is
    # only a setting here: `poker host` is what starts the relay.
    home = make_home(work, 'home', 5091)
    fixture = Server(('127.0.0.1', 0))
    threading.Thread(target=fixture.serve_forever, daemon=True).start()
    irc_port = fixture.server_address[1]
    os.environ.update(PCHESS_IRC_HOST='127.0.0.1', PCHESS_IRC_PORT=str(irc_port),
                      PCHESS_IRC_TLS='0', PCHESS_IRC_NICK='Host', PCHESS_IRC_TRACE='0')
    host = Host(fixture)
    host.thread.start()
    tcl_script(work / 'msx.tcl', work, dumps)
    env = dict(os.environ, MSXPI_HOME=str(home), MSXPI_PORT=str(MSXPI_PORT),
               PCHESS_IRC_HOST='127.0.0.1', PCHESS_IRC_PORT=str(irc_port),
               PCHESS_IRC_TLS='0', PCHESS_IRC_NICK='MsxOne', PCHESS_IRC_TRACE='0')
    log = (work / 'server.log').open('w')
    server = subprocess.Popen([sys.executable, '-u', 'msxpi-server.py'], env=env,
                              cwd=SOFTWARE / 'Server/Python/src',
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        time.sleep(3)
        with (work / 'openmsx.log').open('w') as out:
            # Canon V-25 has two slots: RAM and the MSXPi interface, whose
            # disk ROM also boots the world from the server's drive A.
            subprocess.run([OPENMSX, '-machine', 'Canon_V-25', '-ext', 'ram2mb',
                            '-ext', 'MSXPi', '-command', 'set renderer none',
                            '-script', str(work / 'msx.tcl')],
                           stdout=out, stderr=subprocess.STDOUT, timeout=220)
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()
        host.irc.close()
        fixture.shutdown()
        fixture.server_close()

    failures = []

    def check(name, ok, detail=''):
        print(('PASS ' if ok else 'FAIL ') + name + (' - ' + str(detail) if detail and not ok else ''))
        if not ok:
            failures.append(name)

    def screen(name):
        path = dumps / (name + '.vram')
        return path.read_bytes() if path.exists() else b'\0' * 32768

    lobby = screen('lobby')
    # The test font cannot tell zero from the letter O (same glyph), so the
    # row is compared with both read as zero.
    row = text_at(lobby, 2, 26, 42).replace('O', '0')
    check('lobby lists the announced table', row.startswith('TABLE CLUB1 7/9 1500 20'), row)
    check('lobby status names the table', 'TABLE CLUB1 ANNOUNCED' in text_at(lobby, 0, 205, 41),
          text_at(lobby, 0, 205, 41))
    sent = chat_lines(screen('chatsent'))
    check('MSX chat shows its own lobby line', ('YOU: HI HOST', 'public') in sent, sent)
    check('host read the MSX line on #msxpi', (0, 'MSXONE: HI HOST') in host.heard, host.heard)
    received = chat_lines(screen('chatreceived'))
    check('MSX chat shows the host line', ('HOST: WELCOME MSX', 'public') in received, received)
    check('no PKR1 line reached a chat window',
          all('PKR1' not in row for row, _kind in sent + received), sent + received)
    check('no host error', not host.error, host.error)
    log_text = (work / 'server.log').read_text(errors='replace')
    check('no server traceback', 'Traceback' not in log_text, log_text[-400:])
    if (work / 'client.log').exists():
        print('client log:', (work / 'client.log').read_text()[-600:], flush=True)
    print('artefacts in', work)
    if failures:
        print('FAILURES:', ', '.join(failures))
        print('FAIL poker_lobby_openmsx: %d checks failed' % len(failures))
        return 1
    print('PASS poker_lobby_openmsx: all checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
