import socket
import selectors
import json
import struct
import time
import sys
import re
import argparse
from collections import deque


COORD_PATTERN = re.compile(r"^[A-R]([1-9]|[12][0-9]|3[0-2])$")

WORLD_MAP = [
    "  ____   __  ___    _______     ",  # A: Arctic NA, Greenland, N. Russia
    " /    \\_/  \\/   \\  /       \\__  ",  # B: Alaska/Canada, Greenland, Scandinavia/Siberia
    "|           \\___/ /           \\ ",  # C: North America (P1 C6), Europe, Eurasia (P2 C26)
    " \\          /    |             |",  # D: US/Canada, Europe, Russia/East Asia
    "  \\   _____/     |\\_       ___/ ",  # E: US/Mexico, Mediterranean, Middle East/China/Japan
    "   \\_/\\          |  \\__/\\_/     ",  # F: Central America, N. Africa, Arabia, India, SE Asia
    "       \\_       /        | \\_   ",  # G: Panama, W. Africa, Horn of Africa, India, SE Asia
    "        /\\__   |         /   \\  ",  # H: N. South America, W/E Africa, Indonesia
    "       |    \\   \\_      |       ",  # I: Brazil/Peru, Central Africa
    "       |     |    |     |  ___  ",  # J: South America, Southern Africa, N. Australia
    "        \\    /    |    /  /   \\ ",  # K: Andes/Brazil, Southern Africa, Australia
    "         |  /      \\__/  |     |",  # L: Argentina/Chile, Cape of Good Hope, Australia
    "         | /              \\___/ ",  # M: Patagonia, S. Australia
    "         \\/                     ",  # N: Tierra del Fuego
    "                                ",  # O: Southern Ocean
    "                                ",  # P: Southern Ocean
    "   _____   _______   _______    ",  # Q: Antarctica
    "  /     \\_/       \\_/       \\   ",  # R: Antarctica
]


def _compute_land_coords():
    """Flood-fill open ocean from map boundaries; remaining cells are land."""
    rows = "ABCDEFGHIJKLMNOPQR"
    num_rows, num_cols = len(WORLD_MAP), len(WORLD_MAP[0])
    water = [[False] * num_cols for _ in range(num_rows)]
    q = deque()

    for r in range(num_rows):
        for c in range(num_cols):
            if r == 0 or c == 0 or c == num_cols - 1 or r in (14, 15):
                if WORLD_MAP[r][c] == " " and not water[r][c]:
                    water[r][c] = True
                    q.append((r, c))

    while q:
        r, c = q.popleft()
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < num_rows and 0 <= nc < num_cols and not water[nr][nc] and WORLD_MAP[nr][nc] == " ":
                water[nr][nc] = True
                q.append((nr, nc))

    return {
        f"{rows[r]}{c + 1}"
        for r in range(num_rows)
        for c in range(num_cols)
        if not water[r][c]
    }


LAND_COORDS = _compute_land_coords()

DEFAULT_ARSENAL = {
    "icbm": 4,
    "abm": 3,
    "spoof": 2,
    "subs_remaining": 2,
}
SUB_STARTING_SLBMS = 2
SUB_MAX_MOVE_RANGE = 5


def encode_message(msg_dict):
    payload = json.dumps(msg_dict).encode("utf-8")
    header = struct.pack(">H", len(payload))
    return header + payload


def coord_to_rc(coord):
    row = ord(coord[0]) - ord("A")
    col = int(coord[1:])
    return row, col


def chebyshev_dist(c1, c2):
    r1, col1 = coord_to_rc(c1)
    r2, col2 = coord_to_rc(c2)
    return max(abs(r1 - r2), abs(col1 - col2))


class GameServer:
    def __init__(self, host="0.0.0.0", port=5000, grace_period=60.0, replay_log="match_replay.jsonl"):
        self.host = host
        self.port = port
        self.grace_period = grace_period
        self.replay_log = replay_log
        self.sel = selectors.DefaultSelector()

        # Player connections and session tracking
        self.player1_sock = None
        self.player2_sock = None
        self.player1_session = None
        self.player2_session = None
        self.player_status = {"Player 1": "DISCONNECTED", "Player 2": "DISCONNECTED"}
        self.disconnect_times = {"Player 1": None, "Player 2": None}

        # Faction metadata (WarGames style)
        self.factions = {
            "Player 1": "UNITED STATES (NORAD)",
            "Player 2": "SOVIET UNION (STRATEGIC ROCKET FORCES)",
        }

        # Match state
        self.state = "LOBBY"  # LOBBY, IN_GAME, PAUSED
        self.active_player = 1  # 1 or 2
        self.turn_number = 1
        self.defcon = 5  # Escalates from 5 (Peace) down to 1 (Nuclear War)
        self.standdown_votes = set()

        # Strategic targets: 1 Command Capital + 2 Primary Targets per side
        self.capital_coordinates = {"Player 1": "C6", "Player 2": "C26"}
        self.primary_targets = {
            "Player 1": {
                "C6": {"name": "WASHINGTON D.C. (NORAD HQ)", "type": "capital", "destroyed": False},
                "D4": {"name": "CHEYENNE MOUNTAIN", "type": "base", "destroyed": False},
                "D3": {"name": "SEATTLE", "type": "city", "destroyed": False},
            },
            "Player 2": {
                "C26": {"name": "MOSCOW (COMMAND HQ)", "type": "capital", "destroyed": False},
                "B24": {"name": "LENINGRAD", "type": "city", "destroyed": False},
                "C29": {"name": "VLADIVOSTOK", "type": "base", "destroyed": False},
            },
        }
        self.destroyed_capitals = {"Player 1": False, "Player 2": False}
        self.player_scans = {"Player 1": set(), "Player 2": set()}
        self.player_detections = {"Player 1": set(), "Player 2": set()}
        self.player_builds = {"Player 1": set(), "Player 2": set()}
        # Active SSBN submarines: {coord: {"slbms": int}}
        self.player_subs = {"Player 1": {}, "Player 2": {}}
        self.player_arsenal = {
            "Player 1": dict(DEFAULT_ARSENAL),
            "Player 2": dict(DEFAULT_ARSENAL),
        }
        self.craters = set()
        self.scores = {"Player 1": 0, "Player 2": 0}
        self.casualties_millions = {"Player 1": 0.0, "Player 2": 0.0}
        self.pending_missiles = []  # [{"attacker", "origin", "target", "turns_remaining", "weapon", "spoof"}]
        self.public_log = []
        self.private_logs = {"Player 1": [], "Player 2": []}
        self._running = False

    def start(self):
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind((self.host, self.port))
        server_sock.listen()
        server_sock.setblocking(False)

        self.sel.register(server_sock, selectors.EVENT_READ, data=None)
        self._running = True
        print(f"[*] WOPR Game Server started on {self.host}:{self.port} (grace period: {int(self.grace_period)}s)")

        try:
            while self._running:
                events = self.sel.select(timeout=1.0)
                for key, mask in events:
                    if key.data is None:
                        try:
                            conn, addr = key.fileobj.accept()
                            conn.setblocking(False)
                            self.handle_accept(conn, addr)
                        except BlockingIOError:
                            continue
                    else:
                        sock = key.fileobj
                        if mask & selectors.EVENT_READ:
                            try:
                                self.handle_client_data(sock)
                            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, OSError):
                                self.handle_disconnect(sock)
                                continue
                        if mask & selectors.EVENT_WRITE:
                            try:
                                self.flush_outbox(sock)
                            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, OSError):
                                self.handle_disconnect(sock)
                                continue

                self.check_grace_periods()
        except KeyboardInterrupt:
            print("\n[*] WOPR Server shutting down...")
        finally:
            self._close_all_sockets()
            self.sel.close()

    def _close_all_sockets(self):
        for key in list(self.sel.get_map().values()):
            try:
                self.sel.unregister(key.fileobj)
            except Exception:
                pass
            try:
                key.fileobj.close()
            except Exception:
                pass

    def _safe_close_socket(self, sock):
        if sock is None:
            return
        try:
            self.sel.unregister(sock)
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass

    def queue_message(self, sock, msg_dict, close_after_flush=False):
        if sock is None:
            return
        try:
            key = self.sel.get_key(sock)
        except KeyError:
            return
        data_obj = key.data
        if data_obj is None:
            return
        data_obj["outbox"] += encode_message(msg_dict)
        if close_after_flush:
            data_obj["close_after_flush"] = True
        try:
            self.sel.modify(sock, selectors.EVENT_READ | selectors.EVENT_WRITE, data=data_obj)
        except Exception:
            self.handle_disconnect(sock)

    def flush_outbox(self, sock):
        try:
            key = self.sel.get_key(sock)
        except KeyError:
            return
        data_obj = key.data
        if not data_obj:
            return

        outbox = data_obj["outbox"]
        if outbox:
            try:
                sent = sock.send(outbox)
            except BlockingIOError:
                return
            if sent == 0:
                raise ConnectionResetError("Socket closed during send")
            data_obj["outbox"] = outbox[sent:]

        if not data_obj["outbox"]:
            if data_obj.get("close_after_flush"):
                self._safe_close_socket(sock)
            else:
                try:
                    self.sel.modify(sock, selectors.EVENT_READ, data=data_obj)
                except Exception:
                    self.handle_disconnect(sock)

    def broadcast_msg(self, msg_dict, close_after_flush=False):
        for s in (self.player1_sock, self.player2_sock):
            if s is not None:
                self.queue_message(s, msg_dict, close_after_flush=close_after_flush)

    def _role_sock(self, role):
        return self.player1_sock if role == "Player 1" else self.player2_sock

    def record_replay(self, event_type, **fields):
        """Append a timestamped event record to the persistent JSONL match replay log."""
        if not self.replay_log:
            return
        entry = {
            "timestamp": time.time(),
            "turn": self.turn_number,
            "defcon": self.defcon,
            "event": event_type,
        }
        entry.update(fields)
        try:
            with open(self.replay_log, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            print(f"[!] Failed to write replay log: {e}")

    def log_public(self, message):
        self.public_log.append(message)
        if len(self.public_log) > 20:
            self.public_log = self.public_log[-20:]
        self.record_replay("ALERT", scope="PUBLIC", message=message)
        self.broadcast_msg(
            {
                "type": "ALERT",
                "scope": "PUBLIC",
                "timestamp": time.time(),
                "message": message,
            }
        )

    def log_private(self, role, message):
        self.private_logs[role].append(message)
        if len(self.private_logs[role]) > 20:
            self.private_logs[role] = self.private_logs[role][-20:]
        self.record_replay("ALERT", scope="PRIVATE", role=role, message=message)
        self.queue_message(
            self._role_sock(role),
            {
                "type": "ALERT",
                "scope": "PRIVATE",
                "timestamp": time.time(),
                "message": message,
            },
        )

    def _escalate_defcon(self, target_level):
        if target_level < self.defcon:
            self.defcon = max(1, target_level)
            self.log_public(f"WOPR ESCALATION: GLOBAL READINESS ELEVATED TO DEFCON {self.defcon}!")

    def handle_accept(self, conn, addr):
        print(f"[*] Accepted connection from {addr}")
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 5)
        if hasattr(socket, "TCP_KEEPINTVL"):
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 2)
        if hasattr(socket, "TCP_KEEPCNT"):
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)

        self.sel.register(
            conn,
            selectors.EVENT_READ,
            data={
                "type": "unauthenticated",
                "role": None,
                "buffer": b"",
                "outbox": b"",
                "close_after_flush": False,
            },
        )

    def handle_client_data(self, sock):
        try:
            data_obj = self.sel.get_key(sock).data
        except KeyError:
            return
        if not data_obj:
            return

        try:
            chunk = sock.recv(4096)
        except BlockingIOError:
            return
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, OSError):
            raise ConnectionResetError("Client disconnected")

        if not chunk:
            raise ConnectionResetError("Client closed connection (EOF)")

        data_obj["buffer"] += chunk

        while len(data_obj["buffer"]) >= 2:
            msg_len = struct.unpack(">H", data_obj["buffer"][:2])[0]
            if len(data_obj["buffer"]) < 2 + msg_len:
                break

            packet = data_obj["buffer"][2 : 2 + msg_len]
            data_obj["buffer"] = data_obj["buffer"][2 + msg_len :]

            try:
                msg = json.loads(packet.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": time.time(),
                        "error_message": "Malformed JSON payload received.",
                    },
                )
                continue

            if not isinstance(msg, dict):
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": time.time(),
                        "error_message": "Invalid message format (expected JSON object).",
                    },
                )
                continue

            self.process_message(sock, msg)
            try:
                key = self.sel.get_key(sock)
                if key.data.get("close_after_flush"):
                    break
            except KeyError:
                break

    def process_message(self, sock, msg):
        m_type = msg.get("type")
        timestamp = time.time()

        try:
            data_obj = self.sel.get_key(sock).data
        except KeyError:
            return

        if m_type == "CONNECT":
            session_id = msg.get("session_id")
            if not isinstance(session_id, str) or not session_id.strip():
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": timestamp,
                        "error_message": "Invalid session_id.",
                    },
                    close_after_flush=True,
                )
                return

            print(f"[*] Received CONNECT from session: {session_id}")

            p1_reconnect = session_id == self.player1_session and self.player1_sock is None
            p2_reconnect = session_id == self.player2_session and self.player2_sock is None

            if p1_reconnect or p2_reconnect:
                role = "Player 1" if p1_reconnect else "Player 2"
                if p1_reconnect:
                    self.player1_sock = sock
                else:
                    self.player2_sock = sock

                data_obj["type"] = "player"
                data_obj["role"] = role
                self.player_status[role] = "CONNECTED"
                self.disconnect_times[role] = None

                if self.state == "LOBBY":
                    print(f"[*] {role} reconnected while waiting in LOBBY.")
                    self.queue_message(
                        sock,
                        {
                            "type": "LOBBY_WAIT",
                            "timestamp": timestamp,
                            "message": "Reconnected to WOPR lobby. Waiting for opponent...",
                        },
                    )
                    return

                print(f"[*] {role} reconnected! Restoring preserved game state.")
                self.record_replay("RECONNECT", role=role, session_id=session_id)
                both_connected = self.player1_sock is not None and self.player2_sock is not None

                if both_connected and self.state == "PAUSED":
                    self.state = "IN_GAME"
                    self.send_state_resume(sock, role)
                    other_sock = self.player2_sock if role == "Player 1" else self.player1_sock
                    other_role = "Player 2" if role == "Player 1" else "Player 1"
                    self.queue_message(
                        other_sock,
                        {
                            "type": "ALERT",
                            "timestamp": timestamp,
                            "message": f"{role} ({self.factions[role]}) reconnected! Resuming simulation.",
                        },
                    )
                    self.send_state_to_player(other_sock, other_role, f"DEFCON {self.defcon} | Turn {self.turn_number} - Player {self.active_player} Turn")
                    self.resume_turn()
                else:
                    self.send_state_resume(sock, role)
                    self.queue_message(
                        sock,
                        {
                            "type": "RECONNECT_WAIT",
                            "timestamp": timestamp,
                            "message": "Reconnected! Waiting for opponent to reconnect...",
                        },
                    )
                return

            if session_id in (self.player1_session, self.player2_session):
                print(f"[!] Rejected duplicate session_id '{session_id}' (already connected).")
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": timestamp,
                        "error_message": f"Session ID '{session_id}' is already in use. Use a unique -s session ID.",
                    },
                    close_after_flush=True,
                )
                return

            if self.state != "LOBBY":
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": timestamp,
                        "error_message": "Simulation is currently in progress. Cannot join as a new player.",
                    },
                    close_after_flush=True,
                )
                return

            if self.player1_sock is None:
                self.player1_sock = sock
                self.player1_session = session_id
                self.player_status["Player 1"] = "CONNECTED"
                data_obj["type"] = "player"
                data_obj["role"] = "Player 1"
                self.queue_message(
                    sock,
                    {
                        "type": "LOBBY_WAIT",
                        "timestamp": timestamp,
                        "message": "GREETINGS PROFESSOR FALKEN. Assigned UNITED STATES. Waiting for SOVIET UNION...",
                    },
                )
                print(f"[*] Player 1 joined lobby (session: {session_id}).")
            elif self.player2_sock is None and sock != self.player1_sock:
                self.player2_sock = sock
                self.player2_session = session_id
                self.player_status["Player 2"] = "CONNECTED"
                data_obj["type"] = "player"
                data_obj["role"] = "Player 2"
                print(f"[*] Player 2 joined lobby (session: {session_id}). Starting Global Thermonuclear War!")
                self.start_game()
            else:
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": timestamp,
                        "error_message": "Lobby full.",
                    },
                    close_after_flush=True,
                )

        elif m_type == "DISCONNECT":
            print("[*] Player requested intentional disconnect (forfeit).")
            self.handle_intentional_disconnect(sock)

        elif m_type == "MOVE":
            if data_obj.get("type") != "player" or data_obj.get("role") not in ("Player 1", "Player 2"):
                self.queue_message(
                    sock,
                    {
                        "type": "ERROR",
                        "timestamp": timestamp,
                        "error_message": "Unauthenticated client cannot submit moves.",
                    },
                    close_after_flush=True,
                )
                return

            role = data_obj["role"]
            player_num = 1 if role == "Player 1" else 2

            if self.state != "IN_GAME":
                self.queue_message(
                    sock,
                    {
                        "type": "ILLEGAL_MOVE",
                        "timestamp": timestamp,
                        "reason": "Game is not active (paused or in lobby).",
                    },
                )
                return

            if player_num != self.active_player:
                self.queue_message(
                    sock,
                    {
                        "type": "ILLEGAL_MOVE",
                        "timestamp": timestamp,
                        "reason": "Not your turn.",
                    },
                )
                return

            action = msg.get("action")
            coordinate = msg.get("coordinate")
            from_coordinate = msg.get("from_coordinate")

            valid_actions = (
                "scan",
                "build abm",
                "deploy sub",
                "move sub",
                "launch",
                "launch slbm",
                "spoof",
                "standdown",
            )
            if action not in valid_actions:
                self.queue_message(
                    sock,
                    {
                        "type": "ILLEGAL_MOVE",
                        "timestamp": timestamp,
                        "reason": f"Invalid action '{action}'. Choose: {', '.join(valid_actions)}.",
                    },
                )
                return

            if action == "standdown":
                print(f"[*] Received MOVE from {role}: action=standdown")
                self.execute_move(role, action, None)
                return

            if not isinstance(coordinate, str) or not COORD_PATTERN.match(coordinate.strip().upper()):
                self.queue_message(
                    sock,
                    {
                        "type": "ILLEGAL_MOVE",
                        "timestamp": timestamp,
                        "reason": f"Invalid coordinate '{coordinate}'. Use A1 through R32.",
                    },
                )
                return

            coord_clean = coordinate.strip().upper()
            arsenal = self.player_arsenal[role]

            if action == "launch" and arsenal["icbm"] <= 0:
                self.queue_message(
                    sock,
                    {
                        "type": "ILLEGAL_MOVE",
                        "timestamp": timestamp,
                        "reason": "ICBM stockpile exhausted (0 remaining).",
                    },
                )
                return

            if action == "spoof" and arsenal["spoof"] <= 0:
                self.queue_message(
                    sock,
                    {
                        "type": "ILLEGAL_MOVE",
                        "timestamp": timestamp,
                        "reason": "WOPR spoof charges exhausted (0 remaining).",
                    },
                )
                return

            if action == "build abm":
                if arsenal["abm"] <= 0:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": "ABM interceptor stockpile exhausted (0 remaining).",
                        },
                    )
                    return
                if coord_clean not in LAND_COORDS:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"Cannot deploy ABM at {coord_clean}: ABM batteries must be built on land.",
                        },
                    )
                    return

            if action == "deploy sub":
                if arsenal["subs_remaining"] <= 0:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": "No reserve SSBN submarines remaining (0 left in port).",
                        },
                    )
                    return
                if coord_clean in LAND_COORDS:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"Cannot deploy submarine at {coord_clean}: SSBN submarines must be deployed in water.",
                        },
                    )
                    return
                if coord_clean in self.player_subs[role]:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"You already have an SSBN submarine at {coord_clean}.",
                        },
                    )
                    return

            if action == "move sub":
                if not isinstance(from_coordinate, str) or not COORD_PATTERN.match(from_coordinate.strip().upper()):
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"Invalid source coordinate '{from_coordinate}'. Use: move sub <from> <to>.",
                        },
                    )
                    return
                from_clean = from_coordinate.strip().upper()
                if from_clean not in self.player_subs[role]:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"No friendly SSBN submarine found at {from_clean}.",
                        },
                    )
                    return
                if coord_clean in LAND_COORDS:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"Cannot move submarine to {coord_clean}: destination must be water.",
                        },
                    )
                    return
                if coord_clean == from_clean or coord_clean in self.player_subs[role]:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"Destination {coord_clean} is already occupied by a friendly submarine.",
                        },
                    )
                    return
                dist = chebyshev_dist(from_clean, coord_clean)
                if dist > SUB_MAX_MOVE_RANGE:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": f"Destination {coord_clean} is {dist} sectors away (max sub range: {SUB_MAX_MOVE_RANGE}).",
                        },
                    )
                    return
                print(f"[*] Received MOVE from {role}: action=move sub, from={from_clean}, to={coord_clean}")
                self.execute_move(role, action, coord_clean, from_coord=from_clean)
                return

            if action == "launch slbm":
                armed_sub = next(
                    (c for c, info in self.player_subs[role].items() if info["slbms"] > 0),
                    None,
                )
                if armed_sub is None:
                    self.queue_message(
                        sock,
                        {
                            "type": "ILLEGAL_MOVE",
                            "timestamp": timestamp,
                            "reason": "No active SSBN submarine with remaining SLBMs. Deploy a sub with 'deploy sub <water_coord>'.",
                        },
                    )
                    return

            print(f"[*] Received MOVE from {role}: action={action}, coordinate={coord_clean}")
            self.execute_move(role, action, coord_clean)

    def start_game(self):
        self.state = "IN_GAME"
        self.turn_number = 1
        self.defcon = 5
        timestamp = time.time()
        self.queue_message(
            self.player1_sock,
            {
                "type": "GAME_START",
                "timestamp": timestamp,
                "role": "Player 1",
                "faction": self.factions["Player 1"],
            },
        )
        self.queue_message(
            self.player2_sock,
            {
                "type": "GAME_START",
                "timestamp": timestamp,
                "role": "Player 2",
                "faction": self.factions["Player 2"],
            },
        )
        self.record_replay(
            "GAME_START",
            player1_session=self.player1_session,
            player2_session=self.player2_session,
            factions=dict(self.factions),
        )
        self.log_public("WOPR ONLINE: GLOBAL THERMONUCLEAR WAR INITIATED. DEFCON 5.")
        self.broadcast_state()
        self.start_turn()

    def start_turn(self):
        timestamp = time.time()
        if self.active_player == 1:
            self.queue_message(self.player1_sock, {"type": "YOUR_TURN", "timestamp": timestamp})
            self.queue_message(self.player2_sock, {"type": "WAIT", "timestamp": timestamp})
        else:
            self.queue_message(self.player2_sock, {"type": "YOUR_TURN", "timestamp": timestamp})
            self.queue_message(self.player1_sock, {"type": "WAIT", "timestamp": timestamp})

    def resume_turn(self):
        self.start_turn()

    def execute_move(self, role, action, coordinate_upper, from_coord=None):
        timestamp = time.time()
        opponent = "Player 2" if role == "Player 1" else "Player 1"
        arsenal = self.player_arsenal[role]
        self.record_replay(
            "MOVE",
            role=role,
            action=action,
            coordinate=coordinate_upper,
            from_coordinate=from_coord,
        )

        # Resolve previously launched missiles first so 2-turn ICBMs and 1-turn SLBMs count down accurately
        self.process_pending_missiles()

        if action != "standdown":
            self.standdown_votes.discard(role)

        if action == "standdown":
            self.standdown_votes.add(role)
            if len(self.standdown_votes) == 2:
                self.record_replay(
                    "GAME_OVER",
                    result="Draw",
                    reason="Mutual Standdown",
                    scores=dict(self.scores),
                    casualties_millions=dict(self.casualties_millions),
                )
                self.broadcast_state(status="Simulation Terminated - Mutual Standdown")
                self.broadcast_msg(
                    {
                        "type": "GAME_OVER",
                        "timestamp": timestamp,
                        "result": "Draw",
                        "message": "A STRANGE GAME. THE ONLY WINNING MOVE IS NOT TO PLAY. Both superpowers stood down.",
                    },
                    close_after_flush=True,
                )
                self.reset_game(close_sockets=False)
                return
            else:
                self.broadcast_msg(
                    {
                        "type": "ALERT",
                        "timestamp": timestamp,
                        "message": f"{role} ({self.factions[role]}) proposed MUTUAL STANDDOWN. If opponent also chooses 'standdown', war is averted.",
                    }
                )

        elif action == "launch":
            arsenal["icbm"] -= 1
            self._escalate_defcon(1)
            self.pending_missiles.append(
                {
                    "attacker": role,
                    "origin": self.capital_coordinates[role],
                    "target": coordinate_upper,
                    "turns_remaining": 2,
                    "weapon": "ICBM",
                    "spoof": False,
                }
            )
            self.log_public(f"NORAD ALERT: ICBM LAUNCH DETECTED TOWARD {coordinate_upper}! IMPACT IN 2 TURNS.")

        elif action == "launch slbm":
            armed_sub = next(
                (c for c, info in self.player_subs[role].items() if info["slbms"] > 0),
                None,
            )
            self.player_subs[role][armed_sub]["slbms"] -= 1
            rem_slbms = self.player_subs[role][armed_sub]["slbms"]
            self._escalate_defcon(1)
            self.pending_missiles.append(
                {
                    "attacker": role,
                    "origin": armed_sub,
                    "target": coordinate_upper,
                    "turns_remaining": 1,
                    "weapon": "SLBM",
                    "spoof": False,
                }
            )
            # Vulnerability: firing an SLBM reveals the firing submarine's sector to enemy SOSUS!
            self.player_detections[opponent].add(armed_sub)
            self.log_private(
                role,
                f"SLBM LAUNCHED from sub at {armed_sub} toward {coordinate_upper} ({rem_slbms} SLBMs left). WARNING: Launch plume exposed sub position!",
            )
            self.log_private(
                opponent,
                f"FLASH OVERRIDE: SLBM toward {coordinate_upper} (IMPACT IN 1 TURN)! SOSUS triangulated enemy sub at {armed_sub}!",
            )

        elif action == "spoof":
            arsenal["spoof"] -= 1
            self._escalate_defcon(2)
            self.pending_missiles.append(
                {
                    "attacker": role,
                    "origin": self.capital_coordinates[role],
                    "target": coordinate_upper,
                    "turns_remaining": 1,
                    "weapon": "ICBM",
                    "spoof": True,
                }
            )
            self.log_private(
                opponent,
                f"NORAD ALERT: ICBM LAUNCH DETECTED TOWARD {coordinate_upper}! IMPACT IN 2 TURNS.",
            )
            self.log_private(
                role,
                f"WOPR SPOOF ACTIVE: Phantom radar signature injected at {coordinate_upper} ({arsenal['spoof']} spoofs left).",
            )

        elif action == "scan":
            self._escalate_defcon(4)
            self.player_scans[role].add(coordinate_upper)
            self.scores[role] += 10
            opp_targets = self.primary_targets[opponent]
            if coordinate_upper in opp_targets and not opp_targets[coordinate_upper]["destroyed"]:
                t_info = opp_targets[coordinate_upper]
                self.player_detections[role].add(coordinate_upper)
                self.log_private(role, f"RECON HIT at {coordinate_upper} — IDENTIFIED {t_info['name']}!")
            else:
                near = any(
                    chebyshev_dist(coordinate_upper, tc) <= 2 and not td["destroyed"]
                    for tc, td in opp_targets.items()
                )
                sub_hit = coordinate_upper in self.player_subs[opponent]
                if sub_hit:
                    self.player_detections[role].add(coordinate_upper)
                    self.log_private(role, f"SONAR CONTACT at {coordinate_upper} — Enemy SSBN submarine detected!")
                elif near:
                    self.player_detections[role].add(coordinate_upper)
                    self.log_private(role, f"RECON at {coordinate_upper} — High heat/radar signature detected NEARBY (within 2 sectors).")
                else:
                    self.player_detections[role].discard(coordinate_upper)
                    self.log_private(role, f"RECON at {coordinate_upper} — Sector clear.")
            self.log_private(opponent, "NORAD INTEL: Foreign reconnaissance satellite passed over theater.")

        elif action == "build abm":
            arsenal["abm"] -= 1
            self._escalate_defcon(3)
            self.player_builds[role].add(coordinate_upper)
            self.scores[role] += 15
            self.log_private(role, f"ABM battery constructed at {coordinate_upper} ({arsenal['abm']} remaining).")
            self.log_private(opponent, "INTEL: Enemy air-defense radar emissions detected on land.")

        elif action == "deploy sub":
            arsenal["subs_remaining"] -= 1
            self._escalate_defcon(2)
            self.player_subs[role][coordinate_upper] = {"slbms": SUB_STARTING_SLBMS}
            self.scores[role] += 15
            self.log_private(role, f"SSBN SUBMARINE DEPLOYED silently at {coordinate_upper} ({SUB_STARTING_SLBMS} SLBMs aboard).")
            self.log_private(opponent, "SOSUS WARNING: Unidentified ballistic missile submarine departed port.")

        elif action == "move sub":
            sub_data = self.player_subs[role].pop(from_coord)
            self.player_subs[role][coordinate_upper] = sub_data
            # Evading clears opponent's old sonar lock at the previous coordinate
            self.player_detections[opponent].discard(from_coord)
            self.log_private(role, f"SSBN REPOSITIONED silently from {from_coord} to {coordinate_upper} ({sub_data['slbms']} SLBMs aboard).")
            self.log_private(opponent, "SOSUS UPDATE: Faint underwater acoustic transient detected. Contact lost.")

        # True Mutually Assured Destruction (Dead Hand / Second Strike):
        # If either capital was destroyed, resolve all remaining real in-flight missiles
        # before declaring the final outcome.
        p1_dead = self.destroyed_capitals["Player 1"]
        p2_dead = self.destroyed_capitals["Player 2"]
        if (p1_dead or p2_dead) and any(not m.get("spoof") for m in self.pending_missiles):
            self.log_public("DEAD HAND / SECOND STRIKE PROTOCOL: Resolving all in-flight warheads!")
            for m in self.pending_missiles:
                m["turns_remaining"] = 1
            self.process_pending_missiles()
            p1_dead = self.destroyed_capitals["Player 1"]
            p2_dead = self.destroyed_capitals["Player 2"]

        if p1_dead and p2_dead:
            self.record_replay(
                "GAME_OVER",
                result="Draw",
                reason="Mutually Assured Destruction",
                scores=dict(self.scores),
                casualties_millions=dict(self.casualties_millions),
            )
            self.broadcast_state(status="Game Over - Mutually Assured Destruction")
            self.broadcast_msg(
                {
                    "type": "GAME_OVER",
                    "timestamp": timestamp,
                    "result": "Draw",
                    "message": "A STRANGE GAME. THE ONLY WINNING MOVE IS NOT TO PLAY. Mutually Assured Destruction.",
                },
                close_after_flush=True,
            )
            self.reset_game(close_sockets=False)
            return
        elif p1_dead or p2_dead:
            winner = "Player 2" if p1_dead else "Player 1"
            self.scores[winner] += 100
            self.record_replay(
                "GAME_OVER",
                result=f"{winner} Wins",
                reason="Decapitation Strike",
                scores=dict(self.scores),
                casualties_millions=dict(self.casualties_millions),
            )
            self.broadcast_state(status=f"Game Over - {winner} Wins")
            self.queue_message(
                self.player1_sock,
                {
                    "type": "GAME_OVER",
                    "timestamp": timestamp,
                    "result": "Win" if winner == "Player 1" else "Loss",
                    "message": f"Decapitation strike successful! {winner} ({self.factions[winner]}) wins.",
                },
                close_after_flush=True,
            )
            self.queue_message(
                self.player2_sock,
                {
                    "type": "GAME_OVER",
                    "timestamp": timestamp,
                    "result": "Win" if winner == "Player 2" else "Loss",
                    "message": f"Decapitation strike successful! {winner} ({self.factions[winner]}) wins.",
                },
                close_after_flush=True,
            )
            self.reset_game(close_sockets=False)
            return

        # Advance turn and broadcast updated state
        self.turn_number += 1
        self.active_player = 2 if self.active_player == 1 else 1
        status_str = f"DEFCON {self.defcon} | Turn {self.turn_number} - Player {self.active_player} Turn"
        self.broadcast_state(status=status_str)
        self.start_turn()

    def process_pending_missiles(self):
        timestamp = time.time()
        remaining_missiles = []

        for m in self.pending_missiles:
            m["turns_remaining"] -= 1
            if m["turns_remaining"] <= 0:
                attacker = m["attacker"]
                target = m["target"]
                weapon = m.get("weapon", "ICBM")
                defender = "Player 2" if attacker == "Player 1" else "Player 1"

                if m.get("spoof"):
                    alert_msg = f"FALSE ALARM: Radar track toward {target} vanished — confirmed WOPR spoofing glitch!"
                    self.log_public(alert_msg)
                    print(f"[*] Spoofed track at {target} resolved as false alarm.")
                    continue

                if target in self.player_builds[defender]:
                    self.player_builds[defender].remove(target)
                    self.scores[defender] += 25
                    alert_msg = f"INTERCEPTED! ABM battery at {target} destroyed incoming {weapon} from {attacker} (ABM expended)."
                    self.log_public(alert_msg)
                    print(f"[*] {weapon} targeted at {target} intercepted by ABM defense!")
                else:
                    self.craters.add(target)
                    if target in self.player_subs[defender]:
                        del self.player_subs[defender][target]
                        self.player_detections[attacker].discard(target)
                        self.scores[attacker] += 40
                        alert_msg = f"DIRECT HIT! {attacker}'s {weapon} sunk {defender}'s SSBN submarine at {target}!"
                        self.log_public(alert_msg)
                    elif target in self.primary_targets[defender] and not self.primary_targets[defender][target]["destroyed"]:
                        t_info = self.primary_targets[defender][target]
                        t_info["destroyed"] = True
                        if t_info["type"] == "capital":
                            self.destroyed_capitals[defender] = True
                            self.casualties_millions[defender] += 12.5
                            alert_msg = f"IMPACT! DIRECT HIT ON {t_info['name']} AT {target}! {defender} COMMAND DESTROYED!"
                            print(f"[*] CAPITAL DESTROYED for {defender} at {target}!")
                        else:
                            self.scores[attacker] += 50
                            self.casualties_millions[defender] += 4.2
                            alert_msg = f"IMPACT! {weapon} obliterated {t_info['name']} at {target}! (+4.2M casualties)"
                        self.log_public(alert_msg)
                    else:
                        self.scores[attacker] += 10
                        self.casualties_millions[defender] += 0.5
                        alert_msg = f"IMPACT! {weapon} from {attacker} detonated at {target}. Sector irradiated."
                        self.log_public(alert_msg)
                        print(f"[*] {weapon} impact at {target}.")
            else:
                remaining_missiles.append(m)

        self.pending_missiles = remaining_missiles

    def _build_state_payload(self, msg_type, role, status):
        own_targets = {
            coord: info["name"]
            for coord, info in self.primary_targets[role].items()
            if not info["destroyed"] and info["type"] != "capital"
        }
        incoming = [
            {
                "origin": m.get("origin", self.capital_coordinates[m["attacker"]]),
                "target": m["target"],
                "turns_remaining": m["turns_remaining"],
                "weapon": m["weapon"],
            }
            for m in self.pending_missiles
            if m["attacker"] != role
        ]
        trajectories = [
            {
                "origin": m.get("origin", self.capital_coordinates[m["attacker"]]),
                "target": m["target"],
                "weapon": m["weapon"],
                "turns_remaining": m["turns_remaining"],
                "is_own": (m["attacker"] == role),
            }
            for m in self.pending_missiles
        ]
        total_slbms = sum(info["slbms"] for info in self.player_subs[role].values())
        arsenal_view = dict(self.player_arsenal[role])
        arsenal_view["slbm"] = total_slbms
        return {
            "type": msg_type,
            "timestamp": time.time(),
            "role": role,
            "faction": self.factions[role],
            "defcon": self.defcon,
            "status": status,
            "turn_number": self.turn_number,
            "active_player": f"Player {self.active_player}",
            "scores": dict(self.scores),
            "casualties_millions": dict(self.casualties_millions),
            "arsenal": arsenal_view,
            "scanned": sorted(self.player_scans[role]),
            "detections": sorted(self.player_detections[role]),
            "builds": sorted(self.player_builds[role]),
            "subs": sorted(self.player_subs[role].keys()),
            "sub_details": {c: dict(info) for c, info in self.player_subs[role].items()},
            "craters": sorted(self.craters),
            "secondary_targets": own_targets,
            "incoming": incoming,
            "trajectories": trajectories,
            "public_log": self.public_log[-5:],
            "private_log": self.private_logs[role][-5:],
            "capital": self.capital_coordinates[role],
        }

    def send_state_resume(self, sock, role):
        status = f"DEFCON {self.defcon} | Turn {self.turn_number} - Player {self.active_player} Turn"
        payload = self._build_state_payload("STATE_RESUME", role, status)
        payload["message"] = f"Session restored as {role} ({self.factions[role]}). Board, DEFCON, arsenal, subs, and scores recovered."
        self.queue_message(sock, payload)

    def send_state_to_player(self, sock, role, status):
        if sock is None:
            return
        payload = self._build_state_payload("STATE_UPDATE", role, status)
        self.queue_message(sock, payload)

    def broadcast_state(self, status=None):
        if status is None:
            status = f"DEFCON {self.defcon} | Turn {self.turn_number} - Player {self.active_player} Turn"
        self.send_state_to_player(self.player1_sock, "Player 1", status)
        self.send_state_to_player(self.player2_sock, "Player 2", status)

    def handle_disconnect(self, sock):
        print(f"[*] Socket disconnected abruptly: {sock}")
        self._safe_close_socket(sock)

        timestamp = time.time()
        if sock == self.player1_sock:
            self.player1_sock = None
            if self.state in ("IN_GAME", "PAUSED"):
                self.player_status["Player 1"] = "TEMPORARILY_DISCONNECTED"
                self.disconnect_times["Player 1"] = timestamp
                self.state = "PAUSED"
                print(
                    f"[*] Player 1 marked TEMPORARILY_DISCONNECTED. Preserving state for {int(self.grace_period)}s."
                )
                self.record_replay("DISCONNECT", role="Player 1", status="TEMPORARILY_DISCONNECTED")
                if self.player2_sock is not None:
                    self.queue_message(
                        self.player2_sock,
                        {
                            "type": "DROPPED_PLAYER",
                            "timestamp": timestamp,
                            "message": f"Player 1 disconnected. Holding game state for {int(self.grace_period)}s...",
                        },
                    )
            elif self.state == "LOBBY":
                self.player_status["Player 1"] = "DISCONNECTED"
                self.player1_session = None
                print("[*] Player 1 left LOBBY.")

        elif sock == self.player2_sock:
            self.player2_sock = None
            if self.state in ("IN_GAME", "PAUSED"):
                self.player_status["Player 2"] = "TEMPORARILY_DISCONNECTED"
                self.disconnect_times["Player 2"] = timestamp
                self.state = "PAUSED"
                print(
                    f"[*] Player 2 marked TEMPORARILY_DISCONNECTED. Preserving state for {int(self.grace_period)}s."
                )
                self.record_replay("DISCONNECT", role="Player 2", status="TEMPORARILY_DISCONNECTED")
                if self.player1_sock is not None:
                    self.queue_message(
                        self.player1_sock,
                        {
                            "type": "DROPPED_PLAYER",
                            "timestamp": timestamp,
                            "message": f"Player 2 disconnected. Holding game state for {int(self.grace_period)}s...",
                        },
                    )
            elif self.state == "LOBBY":
                self.player_status["Player 2"] = "DISCONNECTED"
                self.player2_session = None
                print("[*] Player 2 left LOBBY.")

    def check_grace_periods(self):
        if self.state != "PAUSED":
            return

        now = time.time()
        p1_expired = (
            self.player_status["Player 1"] == "TEMPORARILY_DISCONNECTED"
            and self.disconnect_times["Player 1"] is not None
            and (now - self.disconnect_times["Player 1"]) >= self.grace_period
        )
        p2_expired = (
            self.player_status["Player 2"] == "TEMPORARILY_DISCONNECTED"
            and self.disconnect_times["Player 2"] is not None
            and (now - self.disconnect_times["Player 2"]) >= self.grace_period
        )

        if not (p1_expired or p2_expired):
            return

        if p1_expired and p2_expired:
            print("[*] Both players exceeded reconnection grace period. Resetting match.")
            self.reset_game(close_sockets=True)
        elif p1_expired:
            print("[*] Player 1 grace period expired. Awarding win to Player 2.")
            if self.player2_sock is not None:
                self.queue_message(
                    self.player2_sock,
                    {
                        "type": "GAME_OVER",
                        "timestamp": now,
                        "result": "Win",
                        "message": "Opponent failed to reconnect within grace period. You win.",
                    },
                    close_after_flush=True,
                )
            self.reset_game(close_sockets=False)
        elif p2_expired:
            print("[*] Player 2 grace period expired. Awarding win to Player 1.")
            if self.player1_sock is not None:
                self.queue_message(
                    self.player1_sock,
                    {
                        "type": "GAME_OVER",
                        "timestamp": now,
                        "result": "Win",
                        "message": "Opponent failed to reconnect within grace period. You win.",
                    },
                    close_after_flush=True,
                )
            self.reset_game(close_sockets=False)

    def handle_intentional_disconnect(self, sock):
        timestamp = time.time()
        self._safe_close_socket(sock)

        if sock == self.player1_sock:
            self.player1_sock = None
            if self.player2_sock is not None:
                self.queue_message(
                    self.player2_sock,
                    {
                        "type": "GAME_OVER",
                        "timestamp": timestamp,
                        "result": "Win",
                        "message": "Opponent forfeited. You win.",
                    },
                    close_after_flush=True,
                )
            self.reset_game(close_sockets=False)
        elif sock == self.player2_sock:
            self.player2_sock = None
            if self.player1_sock is not None:
                self.queue_message(
                    self.player1_sock,
                    {
                        "type": "GAME_OVER",
                        "timestamp": timestamp,
                        "result": "Win",
                        "message": "Opponent forfeited. You win.",
                    },
                    close_after_flush=True,
                )
            self.reset_game(close_sockets=False)

    def reset_game(self, close_sockets=True):
        if close_sockets:
            self._safe_close_socket(self.player1_sock)
            self._safe_close_socket(self.player2_sock)

        self.state = "LOBBY"
        self.active_player = 1
        self.turn_number = 1
        self.defcon = 5
        self.standdown_votes = set()
        self.player1_sock = None
        self.player2_sock = None
        self.player1_session = None
        self.player2_session = None
        self.player_status = {"Player 1": "DISCONNECTED", "Player 2": "DISCONNECTED"}
        self.disconnect_times = {"Player 1": None, "Player 2": None}
        self.destroyed_capitals = {"Player 1": False, "Player 2": False}
        for side in self.primary_targets.values():
            for info in side.values():
                info["destroyed"] = False
        self.player_scans = {"Player 1": set(), "Player 2": set()}
        self.player_detections = {"Player 1": set(), "Player 2": set()}
        self.player_builds = {"Player 1": set(), "Player 2": set()}
        self.player_subs = {"Player 1": {}, "Player 2": {}}
        self.player_arsenal = {
            "Player 1": dict(DEFAULT_ARSENAL),
            "Player 2": dict(DEFAULT_ARSENAL),
        }
        self.craters = set()
        self.scores = {"Player 1": 0, "Player 2": 0}
        self.casualties_millions = {"Player 1": 0.0, "Player 2": 0.0}
        self.pending_missiles = []
        self.public_log = []
        self.private_logs = {"Player 1": [], "Player 2": []}
        print("[*] Game reset to LOBBY state.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Global Thermonuclear War Game Server (WOPR)")
    parser.add_argument("-p", "--port", type=int, required=True, help="Listening port (1024-65535)")
    parser.add_argument(
        "-g",
        "--grace",
        type=float,
        default=60.0,
        help="Reconnection grace period in seconds (default: 60)",
    )
    parser.add_argument(
        "-l",
        "--log",
        default="match_replay.jsonl",
        help="Path to persistent JSONL match replay log (default: match_replay.jsonl, empty to disable)",
    )
    args = parser.parse_args()

    if not (1024 <= args.port <= 65535):
        print(f"[ERROR] Invalid port {args.port}. Port must be in the range 1024-65535.")
        sys.exit(1)

    server = GameServer(host="0.0.0.0", port=args.port, grace_period=args.grace, replay_log=args.log)
    server.start()
