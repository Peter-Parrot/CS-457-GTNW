import socket
import select
import json
import struct
import time
import sys
import os
import threading
import argparse


class Palette:
    """ANSI color helper with clean --no-color fallback."""

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[90m"
    GREEN = "\033[32m"
    BRIGHT_GREEN = "\033[1;32m"
    CYAN = "\033[36m"
    BRIGHT_CYAN = "\033[1;36m"
    BLUE = "\033[1;34m"
    MAGENTA = "\033[1;35m"
    YELLOW = "\033[33m"
    BRIGHT_YELLOW = "\033[1;33m"
    RED = "\033[31m"
    BRIGHT_RED = "\033[1;91m"

    def __init__(self, enabled=True):
        self.enabled = enabled

    def wrap(self, text, code):
        if not self.enabled or not code:
            return text
        return f"{code}{text}{self.RESET}"


def send_message(sock, msg_dict):
    payload = json.dumps(msg_dict).encode("utf-8")
    header = struct.pack(">H", len(payload))
    sock.sendall(header + payload)


def wopr_print(text, delay=0.012):
    """Subtle WOPR teletype print effect for intro banners."""
    for ch in text:
        sys.stdout.write(ch)
        sys.stdout.flush()
        time.sleep(delay)
    print()


def coord_to_rc(coord):
    return ord(coord[0]) - ord("A"), int(coord[1:]) - 1


def compute_arc_coords(origin, target):
    """Compute intermediate grid coordinates along a curved polar ballistic arc."""
    rows = "ABCDEFGHIJKLMNOPQR"
    try:
        r0, c0 = coord_to_rc(origin)
        r1, c1 = coord_to_rc(target)
    except Exception:
        return set()

    steps = max(abs(r1 - r0), abs(c1 - c0))
    if steps <= 1:
        return set()

    # Curve slightly northward (toward row 0) proportional to distance, like a NORAD polar trajectory
    arc_height = min(3.5, max(1.0, steps * 0.18))
    arc_points = set()
    for i in range(1, steps):
        t = i / steps
        r = r0 + (r1 - r0) * t - arc_height * 4.0 * t * (1.0 - t)
        c = c0 + (c1 - c0) * t
        ri = max(0, min(17, int(round(r))))
        ci = max(0, min(31, int(round(c))))
        coord = f"{rows[ri]}{ci + 1}"
        if coord != origin and coord != target:
            arc_points.add(coord)
    return arc_points


class GameClient:
    def __init__(self, host="127.0.0.1", port=5000, session_id=None, use_color=True):
        self.host = host
        self.port = port
        self.session_id = session_id or f"terminal_{os.getpid()}"
        self.pal = Palette(enabled=use_color)
        self.sock = None
        self.running = True
        self.my_turn = False
        self.prompt_shown = False
        self.role = None
        self.faction = "UNASSIGNED"
        self.defcon = 5
        self.scores = {"Player 1": 0, "Player 2": 0}
        self.casualties = {"Player 1": 0.0, "Player 2": 0.0}
        self.arsenal = {"icbm": 4, "slbm": 0, "abm": 3, "spoof": 2, "subs_remaining": 2}
        self.turn_number = 1
        self.subs = set()
        self.sub_details = {}
        self.craters = set()
        self.secondary_targets = {}
        self.incoming = []
        self.trajectories = []
        self.public_events = ["WOPR SYSTEM INITIALIZED. AWAITING ORDERS..."]
        self.private_events = []
        self.ui_lock = threading.Lock()

    def _defcon_badge(self):
        label = f"DEFCON {self.defcon}"
        if self.defcon <= 1:
            return self.pal.wrap(label, Palette.BRIGHT_RED)
        if self.defcon <= 3:
            return self.pal.wrap(label, Palette.BRIGHT_YELLOW)
        return self.pal.wrap(label, Palette.BRIGHT_GREEN)

    def _safe_send(self, msg_dict):
        try:
            send_message(self.sock, msg_dict)
            return True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as e:
            print(f"\n[!] Failed to send message (connection lost): {e}")
            self.running = False
            return False

    def _read_command_nonblocking(self):
        """Read a line from stdin without blocking forever if game ends or pauses."""
        if os.name == "nt":
            return input().strip()

        while self.running and self.my_turn:
            ready, _, _ = select.select([sys.stdin], [], [], 0.2)
            if ready:
                line = sys.stdin.readline()
                if line == "":
                    raise EOFError
                return line.strip()
        return None

    def _print_status_dossier(self):
        with self.ui_lock:
            print("\n" + self.pal.wrap("================ WOPR STRATEGIC DOSSIER ================", Palette.BRIGHT_CYAN))
            print(f"FACTION: {self.faction} ({self.role}) | {self._defcon_badge()}")
            print(
                f"ARSENAL: ICBMs={self.arsenal.get('icbm', 0)} | SLBMs={self.arsenal.get('slbm', 0)} | "
                f"ABMs={self.arsenal.get('abm', 0)} | Spoofs={self.arsenal.get('spoof', 0)} | "
                f"Reserve Subs={self.arsenal.get('subs_remaining', 0)}"
            )
            print(
                f"ESTIMATED CASUALTIES: US={self.casualties.get('Player 1', 0.0):.1f}M | "
                f"USSR={self.casualties.get('Player 2', 0.0):.1f}M"
            )
            if self.sub_details:
                sub_str = ", ".join(
                    f"{c} ({info.get('slbms', 0)} SLBMs)" for c, info in sorted(self.sub_details.items())
                )
            else:
                sub_str = "None"
            print(f"ACTIVE SSBN SUBMARINES ({len(self.subs)}): {sub_str}")
            if self.secondary_targets:
                t_str = ", ".join(f"{c} ({n})" for c, n in sorted(self.secondary_targets.items()))
                print(f"INTACT SECONDARY TARGETS: {t_str}")
            else:
                print("INTACT SECONDARY TARGETS: None remaining")
            if self.incoming:
                inc_str = ", ".join(
                    f"{m['weapon']} {m.get('origin', '?')}->{m['target']} (ETA {m['turns_remaining']}t)"
                    for m in self.incoming
                )
                print(self.pal.wrap(f"*** INCOMING RADAR TRACKS: {inc_str} ***", Palette.BRIGHT_RED))
            else:
                print("INCOMING RADAR TRACKS: Clear")
            print(self.pal.wrap("========================================================", Palette.BRIGHT_CYAN))

    def _print_turn_menu(self):
        with self.ui_lock:
            a = self.arsenal
            print(f"\n--- {self.pal.wrap('YOUR TURN', Palette.BRIGHT_GREEN)} | {self.faction} | {self._defcon_badge()} ---")
            print(
                f"ARSENAL: ICBM[{a.get('icbm', 0)}]  SLBM[{a.get('slbm', 0)}]  "
                f"ABM[{a.get('abm', 0)}]  SPOOF[{a.get('spoof', 0)}]  SUBS[{a.get('subs_remaining', 0)} in port]"
            )
            print("Available WOPR Strategic Commands:")
            print("  1. scan <coord>              - Private satellite/sonar recon (reveals targets/heat)")
            print("  2. build abm <coord>         - Deploy ABM interceptor on LAND (private placement)")
            print("  3. deploy sub <coord>        - Deploy stealth SSBN sub in WATER (2 SLBMs aboard)")
            print("  4. move sub <from> <to>      - Reposition sub in WATER (<=5 sectors, clears sonar lock)")
            print("  5. launch <coord>            - Launch ICBM primary strike (2-turn flight time)")
            print("  6. launch slbm <coord>       - Launch SLBM fast strike (1-turn, exposes sub position)")
            print("  7. spoof <coord>             - Inject WOPR phantom radar track to bait opponent")
            print("  8. status                    - View strategic dossier (targets, subs, incoming tracks)")
            print("  9. standdown                 - Propose mutual de-escalation ('The Only Winning Move')")
            print(" 10. quit                      - Forfeit & disconnect (use Ctrl+C for abrupt drop test)")
            sys.stdout.write(self.pal.wrap("WOPR> ", Palette.BRIGHT_GREEN))
            sys.stdout.flush()

    def start(self):
        os.system("cls" if os.name == "nt" else "clear")
        wopr_print(self.pal.wrap("LOGON: JOSHUA", Palette.BRIGHT_GREEN), delay=0.01)
        wopr_print(self.pal.wrap("GREETINGS PROFESSOR FALKEN. SHALL WE PLAY A GAME?", Palette.GREEN), delay=0.008)
        wopr_print(self.pal.wrap(">> GLOBAL THERMONUCLEAR WAR <<\n", Palette.BRIGHT_CYAN), delay=0.008)

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.connect((self.host, self.port))
            print(f"[*] Connected to WOPR Server at {self.host}:{self.port}")
            print(f"[*] Session ID: {self.session_id} (reuse with '-s {self.session_id}' to reconnect)")
        except Exception as e:
            print(f"[!] Connection failed: {e}")
            return

        if not self._safe_send(
            {
                "type": "CONNECT",
                "timestamp": time.time(),
                "session_id": self.session_id,
            }
        ):
            return

        listener_thread = threading.Thread(target=self.listen_server, daemon=True)
        listener_thread.start()

        try:
            while self.running:
                if self.my_turn:
                    if not self.prompt_shown:
                        self._print_turn_menu()
                        self.prompt_shown = True

                    try:
                        cmd = self._read_command_nonblocking()
                    except EOFError:
                        print("\n[*] Terminal closed (abrupt disconnect). Game state preserved on server.")
                        self.running = False
                        break

                    if cmd is None:
                        self.prompt_shown = False
                        continue

                    if not cmd:
                        sys.stdout.write(self.pal.wrap("WOPR> ", Palette.BRIGHT_GREEN))
                        sys.stdout.flush()
                        continue

                    lower_cmd = cmd.lower()
                    if lower_cmd == "quit":
                        self._safe_send({"type": "DISCONNECT", "timestamp": time.time()})
                        self.running = False
                        break

                    if lower_cmd == "status":
                        self._print_status_dossier()
                        sys.stdout.write(self.pal.wrap("WOPR> ", Palette.BRIGHT_GREEN))
                        sys.stdout.flush()
                        continue

                    if lower_cmd == "standdown":
                        if self._safe_send(
                            {"type": "MOVE", "timestamp": time.time(), "action": "standdown", "coordinate": None}
                        ):
                            self.my_turn = False
                            self.prompt_shown = False
                        continue

                    parts = cmd.split(maxsplit=1)
                    action = parts[0].lower()

                    if action == "scan":
                        if len(parts) < 2 or not parts[1].strip():
                            print("[!] Invalid syntax. Use: scan <coordinate>")
                            self.prompt_shown = False
                            continue
                        if self._safe_send(
                            {
                                "type": "MOVE",
                                "timestamp": time.time(),
                                "action": "scan",
                                "coordinate": parts[1].strip(),
                            }
                        ):
                            self.my_turn = False
                            self.prompt_shown = False

                    elif action == "spoof":
                        if len(parts) < 2 or not parts[1].strip():
                            print("[!] Invalid syntax. Use: spoof <coordinate>")
                            self.prompt_shown = False
                            continue
                        if self._safe_send(
                            {
                                "type": "MOVE",
                                "timestamp": time.time(),
                                "action": "spoof",
                                "coordinate": parts[1].strip(),
                            }
                        ):
                            self.my_turn = False
                            self.prompt_shown = False

                    elif action == "build":
                        subparts = parts[1].split(maxsplit=1) if len(parts) > 1 else []
                        if len(subparts) == 2 and subparts[0].lower() == "abm":
                            if self._safe_send(
                                {
                                    "type": "MOVE",
                                    "timestamp": time.time(),
                                    "action": "build abm",
                                    "coordinate": subparts[1].strip(),
                                }
                            ):
                                self.my_turn = False
                                self.prompt_shown = False
                        else:
                            print("[!] Invalid syntax. Use: build abm <coordinate>")
                            self.prompt_shown = False

                    elif action == "deploy":
                        subparts = parts[1].split(maxsplit=1) if len(parts) > 1 else []
                        if len(subparts) == 2 and subparts[0].lower() == "sub":
                            if self._safe_send(
                                {
                                    "type": "MOVE",
                                    "timestamp": time.time(),
                                    "action": "deploy sub",
                                    "coordinate": subparts[1].strip(),
                                }
                            ):
                                self.my_turn = False
                                self.prompt_shown = False
                        else:
                            print("[!] Invalid syntax. Use: deploy sub <coordinate>")
                            self.prompt_shown = False

                    elif action == "move":
                        subparts = parts[1].split() if len(parts) > 1 else []
                        if len(subparts) == 3 and subparts[0].lower() == "sub":
                            if self._safe_send(
                                {
                                    "type": "MOVE",
                                    "timestamp": time.time(),
                                    "action": "move sub",
                                    "from_coordinate": subparts[1].strip(),
                                    "coordinate": subparts[2].strip(),
                                }
                            ):
                                self.my_turn = False
                                self.prompt_shown = False
                        else:
                            print("[!] Invalid syntax. Use: move sub <from_coord> <to_coord>")
                            self.prompt_shown = False

                    elif action == "launch":
                        if len(parts) < 2 or not parts[1].strip():
                            print("[!] Invalid syntax. Use: launch <coord> OR launch slbm <coord>")
                            self.prompt_shown = False
                            continue
                        subparts = parts[1].split(maxsplit=1)
                        if len(subparts) == 2 and subparts[0].lower() == "slbm":
                            move_action = "launch slbm"
                            coord = subparts[1].strip()
                        elif len(subparts) == 2 and subparts[0].lower() == "icbm":
                            move_action = "launch"
                            coord = subparts[1].strip()
                        else:
                            move_action = "launch"
                            coord = parts[1].strip()

                        if self._safe_send(
                            {
                                "type": "MOVE",
                                "timestamp": time.time(),
                                "action": move_action,
                                "coordinate": coord,
                            }
                        ):
                            self.my_turn = False
                            self.prompt_shown = False
                    else:
                        print("[!] Unknown command. Choose: scan, build abm, deploy sub, move sub, launch, launch slbm, spoof, status, standdown, quit")
                        self.prompt_shown = False
                else:
                    self.prompt_shown = False
                    time.sleep(0.1)
        except KeyboardInterrupt:
            print("\n[*] Abrupt disconnect (Ctrl+C). Closing socket without forfeiting...")
            self.running = False
        finally:
            try:
                self.sock.close()
            except Exception:
                pass

    def listen_server(self):
        buffer = b""
        try:
            while self.running:
                chunk = self.sock.recv(4096)
                if not chunk:
                    if self.running:
                        with self.ui_lock:
                            print("\n[!] Connection closed by server.")
                    self.running = False
                    break

                buffer += chunk
                while len(buffer) >= 2:
                    msg_len = struct.unpack(">H", buffer[:2])[0]
                    if len(buffer) < 2 + msg_len:
                        break

                    packet = buffer[2 : 2 + msg_len]
                    buffer = buffer[2 + msg_len :]

                    try:
                        msg = json.loads(packet.decode("utf-8"))
                        self.handle_server_message(msg)
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        with self.ui_lock:
                            print("[!] Error parsing incoming packet.")
        except Exception as e:
            if self.running:
                with self.ui_lock:
                    print(f"\n[!] Network error: {e}")
            self.running = False

    def render_grid(self, scanned_set, builds_set, capital_coord, status="", detections_set=None):
        os.system("cls" if os.name == "nt" else "clear")
        detections_set = detections_set or set()
        incoming_coords = {m["target"] for m in self.incoming}

        # Build missile trajectory arc overlays (incoming red arcs take precedence over outgoing yellow arcs)
        incoming_arcs = set()
        outgoing_arcs = set()
        for tr in self.trajectories:
            pts = compute_arc_coords(tr.get("origin", ""), tr.get("target", ""))
            if tr.get("is_own"):
                outgoing_arcs.update(pts)
            else:
                incoming_arcs.update(pts)

        border_line = self.pal.wrap("=" * 112, Palette.DIM)
        print(border_line)
        print(
            f"{self.pal.wrap('WOPR', Palette.BRIGHT_GREEN)} // {self.pal.wrap(self.faction, Palette.BRIGHT_CYAN)} "
            f"({self.role or 'Unknown'}) | {self._defcon_badge()} | "
            f"SCORES: US={self.scores.get('Player 1', 0)} USSR={self.scores.get('Player 2', 0)} | "
            f"CASUALTIES: US={self.casualties.get('Player 1', 0.0):.1f}M USSR={self.casualties.get('Player 2', 0.0):.1f}M"
        )
        a = self.arsenal
        print(
            f"SESSION: {self.session_id} | STATUS: {status} | "
            f"ICBM:{a.get('icbm', 0)} SLBM:{a.get('slbm', 0)} ABM:{a.get('abm', 0)} SPOOF:{a.get('spoof', 0)}"
        )

        print(self.pal.wrap("PUBLIC GLOBAL EVENTS (NORAD BROADCAST):", Palette.BRIGHT_CYAN))
        for m in self.public_events[-3:]:
            print(f"  {self.pal.wrap('[NORAD]', Palette.CYAN)} {m}")

        if self.private_events:
            print(self.pal.wrap("PRIVATE INTEL / CLASSIFIED LOG:", Palette.BRIGHT_YELLOW))
            for m in self.private_events[-3:]:
                print(f"  {self.pal.wrap('[CLASSIFIED]', Palette.YELLOW)} {m}")
        print(border_line + "\n")

        # 18x32 World Map (Rows A-R, Cols 1-32) true to continental silhouettes
        world_map = [
            "  ____   __  ___    _______     ",  # A: Arctic NA, Greenland, N. Russia
            " /    \_/  \/   \  /       \__  ",  # B: Alaska/Canada, Greenland, Scandinavia/Siberia
            "|           \___/ /           \ ",  # C: North America (P1 C6), Europe, Eurasia (P2 C26)
            " \          /    |             |",  # D: US/Canada, Europe, Russia/East Asia
            "  \   _____/     |\_       ___/ ",  # E: US/Mexico, Mediterranean, Middle East/China/Japan
            "   \_/\          |  \__/\_/     ",  # F: Central America, N. Africa, Arabia, India, SE Asia
            "       \_       /        | \_   ",  # G: Panama, W. Africa, Horn of Africa, India, SE Asia
            "        /\__   |         /   \  ",  # H: N. South America, W/E Africa, Indonesia
            "       |    \   \_      |       ",  # I: Brazil/Peru, Central Africa
            "       |     |    |     |  ___  ",  # J: South America, Southern Africa, N. Australia
            "        \    /    |    /  /   \ ",  # K: Andes/Brazil, Southern Africa, Australia
            "         |  /      \__/  |     |",  # L: Argentina/Chile, Cape of Good Hope, Australia
            "         | /              \___/ ",  # M: Patagonia, S. Australia
            "         \/                     ",  # N: Tierra del Fuego
            "                                ",  # O: Southern Ocean
            "                                ",  # P: Southern Ocean
            "   _____   _______   _______    ",  # Q: Antarctica
            "  /     \_/       \_/       \   ",  # R: Antarctica
        ]

        rows = "ABCDEFGHIJKLMNOPQR"
        continent_borders = {
            (rows[r_idx], c_idx + 1): ch
            for r_idx, line in enumerate(world_map)
            for c_idx, ch in enumerate(line)
            if ch != " "
        }

        cols = list(range(1, 33))
        print(self.pal.wrap("=== WOPR TACTICAL DISPLAY: GLOBAL THERMONUCLEAR WAR ===", Palette.BRIGHT_GREEN))
        print("     " + " ".join(f"{c:2}" for c in cols))
        print("   +" + "---" * 32 + "-")
        for r in rows:
            row_str = f"{r:2} |"
            for c in cols:
                coord = f"{r}{c}"
                if coord in incoming_coords:
                    cell = self.pal.wrap("!", Palette.BRIGHT_RED)
                elif coord in self.craters:
                    cell = self.pal.wrap("X", Palette.RED)
                elif coord == capital_coord:
                    cell = self.pal.wrap("C", Palette.BRIGHT_CYAN)
                elif coord in self.secondary_targets:
                    cell = self.pal.wrap("T", Palette.CYAN)
                elif coord in builds_set:
                    cell = self.pal.wrap("B", Palette.BLUE)
                elif coord in self.subs:
                    cell = self.pal.wrap("U", Palette.MAGENTA)
                elif coord in detections_set:
                    cell = self.pal.wrap("E", Palette.BRIGHT_YELLOW)
                elif coord in incoming_arcs:
                    cell = self.pal.wrap("*", Palette.BRIGHT_RED)
                elif coord in outgoing_arcs:
                    cell = self.pal.wrap("*", Palette.YELLOW)
                elif coord in scanned_set:
                    cell = self.pal.wrap("S", Palette.DIM)
                elif (r, c) in continent_borders:
                    cell = self.pal.wrap(continent_borders[(r, c)], Palette.GREEN)
                else:
                    cell = " "
                row_str += f" {cell} "
            print(row_str + "|")
        print("   +" + "---" * 32 + "-")
        legend = (
            f"Legend: {self.pal.wrap('[C]', Palette.BRIGHT_CYAN)} Capital  "
            f"{self.pal.wrap('[T]', Palette.CYAN)} Target  "
            f"{self.pal.wrap('[B]', Palette.BLUE)} ABM  "
            f"{self.pal.wrap('[U]', Palette.MAGENTA)} Sub  "
            f"{self.pal.wrap('[S]', Palette.DIM)} Clear  "
            f"{self.pal.wrap('[E]', Palette.BRIGHT_YELLOW)} Enemy/Heat  "
            f"{self.pal.wrap('[*]', Palette.YELLOW)} Arc  "
            f"{self.pal.wrap('[!]', Palette.BRIGHT_RED)} Incoming  "
            f"{self.pal.wrap('[X]', Palette.RED)} Crater"
        )
        print(legend + "\n")

    def handle_server_message(self, msg):
        m_type = msg.get("type")

        with self.ui_lock:
            if m_type == "LOBBY_WAIT":
                print(f"\n{self.pal.wrap('[WOPR LOBBY]', Palette.BRIGHT_CYAN)} {msg.get('message')}")
            elif m_type == "GAME_START":
                self.role = msg.get("role")
                self.faction = msg.get("faction", self.role)
                print(f"\n{self.pal.wrap('[GAME START]', Palette.BRIGHT_GREEN)} Assigned Side: {self.faction} ({self.role})")
            elif m_type == "YOUR_TURN":
                self.my_turn = True
                self.prompt_shown = False
            elif m_type == "WAIT":
                self.my_turn = False
                self.prompt_shown = False
                print(f"\n{self.pal.wrap('[WAIT]', Palette.DIM)} Opponent's turn. Monitoring NORAD radar...")
            elif m_type == "ILLEGAL_MOVE":
                msg_str = f"[ILLEGAL MOVE] {msg.get('reason')}"
                self.private_events.append(msg_str)
                print(f"\n{self.pal.wrap(msg_str, Palette.BRIGHT_RED)}")
                self.my_turn = True
                self.prompt_shown = False
            elif m_type == "ALERT":
                scope = msg.get("scope", "PUBLIC")
                msg_str = f"{msg.get('message')}"
                if scope == "PRIVATE":
                    self.private_events.append(msg_str)
                    print(f"\n{self.pal.wrap('*** CLASSIFIED INTEL ***', Palette.BRIGHT_YELLOW)} {msg_str}")
                else:
                    self.public_events.append(msg_str)
                    print(f"\n{self.pal.wrap('*** NORAD ALERT ***', Palette.BRIGHT_RED)} {msg_str}")
            elif m_type in ("STATE_UPDATE", "STATE_RESUME"):
                if msg.get("role"):
                    self.role = msg["role"]
                if msg.get("faction"):
                    self.faction = msg["faction"]
                if msg.get("defcon") is not None:
                    self.defcon = msg["defcon"]
                if isinstance(msg.get("scores"), dict):
                    self.scores = msg["scores"]
                if isinstance(msg.get("casualties_millions"), dict):
                    self.casualties = msg["casualties_millions"]
                if isinstance(msg.get("arsenal"), dict):
                    self.arsenal = msg["arsenal"]
                if msg.get("turn_number") is not None:
                    self.turn_number = msg["turn_number"]
                self.subs = set(msg.get("subs", []))
                self.sub_details = msg.get("sub_details", {})
                self.craters = set(msg.get("craters", []))
                self.secondary_targets = msg.get("secondary_targets", {})
                self.incoming = msg.get("incoming", [])
                self.trajectories = msg.get("trajectories", [])
                if isinstance(msg.get("public_log"), list) and msg["public_log"]:
                    self.public_events = list(msg["public_log"])
                if isinstance(msg.get("private_log"), list):
                    self.private_events = list(msg["private_log"])
                if m_type == "STATE_RESUME" and msg.get("message"):
                    self.private_events.append(f"[STATE_RESUME] {msg['message']}")
                scanned = set(msg.get("scanned", []))
                detections = set(msg.get("detections", []))
                builds = set(msg.get("builds", []))
                capital = msg.get("capital", "C6")
                status = msg.get("status", "")
                self.render_grid(scanned, builds, capital, status=status, detections_set=detections)
            elif m_type == "GAME_OVER":
                msg_str = f"GAME OVER [{msg.get('result')}]: {msg.get('message')}"
                self.public_events.append(msg_str)
                print(f"\n{self.pal.wrap('=== ' + msg_str + ' ===', Palette.BRIGHT_RED)}")
                self.my_turn = False
                self.running = False
            elif m_type == "ERROR":
                msg_str = f"[SERVER ERROR] {msg.get('error_message')}"
                self.private_events.append(msg_str)
                print(f"\n{self.pal.wrap(msg_str, Palette.BRIGHT_RED)}")
                if self.role is None:
                    self.running = False
            elif m_type == "DROPPED_PLAYER":
                msg_str = f"[WARNING] {msg.get('message')}"
                self.public_events.append(msg_str)
                print(f"\n{self.pal.wrap(msg_str, Palette.BRIGHT_YELLOW)}")
                self.my_turn = False
                self.prompt_shown = False
            elif m_type == "RECONNECT_WAIT":
                msg_str = f"[RECONNECT] {msg.get('message')}"
                self.private_events.append(msg_str)
                print(f"\n{self.pal.wrap(msg_str, Palette.BRIGHT_CYAN)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Global Thermonuclear War Game Client (WOPR)")
    parser.add_argument("-i", "--host", required=True, help="Server DNS hostname or IP")
    parser.add_argument("-p", "--port", type=int, required=True, help="Server port (1024-65535)")
    parser.add_argument(
        "-s",
        "--session",
        default=None,
        help="Unique session ID (required to reconnect to an interrupted game)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color codes for minimal terminals",
    )
    args = parser.parse_args()

    if not (1024 <= args.port <= 65535):
        print(f"[ERROR] Invalid port {args.port}. Port must be in the range 1024-65535.")
        sys.exit(1)

    try:
        server_ip = socket.gethostbyname(args.host)
    except socket.gaierror:
        print(f"[ERROR] Unable to resolve DNS hostname '{args.host}'.")
        print("Please check your Cisco router DNS configuration ('ip dns server' / 'ip host') or verify domain spelling.")
        sys.exit(1)

    use_color = (not args.no_color) and (os.environ.get("NO_COLOR") is None)
    client = GameClient(host=server_ip, port=args.port, session_id=args.session, use_color=use_color)
    client.start()
