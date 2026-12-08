import socket
import selectors
import json
import struct
import time
import sys

# Protocol framing helper functions
def send_message(sock, msg_dict):
    payload = json.dumps(msg_dict).encode('utf-8')
    header = struct.pack('>H', len(payload))
    sock.sendall(header + payload)

class GameServer:
    def __init__(self, host='0.0.0.0', port=5000):
        self.host = host
        self.port = port
        self.sel = selectors.DefaultSelector()
        
        # Game state
        self.player1_sock = None
        self.player2_sock = None
        self.player1_session = None
        self.player2_session = None
        
        self.state = "LOBBY" # LOBBY, IN_GAME, PAUSED
        self.active_player = 1 # 1 or 2
        
        # Board and player state
        self.board = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        self.capital_coordinates = {"Player 1": "C6", "Player 2": "C26"}
        self.destroyed_capitals = {"Player 1": False, "Player 2": False}
        self.player_scans = {"Player 1": set(), "Player 2": set()}
        self.player_builds = {"Player 1": set(), "Player 2": set()}
        self.pending_missiles = [] # List of dicts: {"attacker": role, "target": coord, "turns_remaining": int}

    def start(self):
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind((self.host, self.port))
        server_sock.listen()
        server_sock.setblocking(False)
        
        self.sel.register(server_sock, selectors.EVENT_READ, data=None)
        print(f"[*] Game Server started on {self.host}:{self.port}")

        try:
            while True:
                events = self.sel.select(timeout=1.0)
                for key, mask in events:
                    if key.data is None:
                        # Accept new connection
                        conn, addr = key.fileobj.accept()
                        conn.setblocking(False)
                        self.handle_accept(conn, addr)
                    else:
                        # Handle client data
                        sock = key.fileobj
                        try:
                            self.handle_client_data(sock)
                        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                            self.handle_disconnect(sock)
        except KeyboardInterrupt:
            print("\n[*] Server shutting down...")
        finally:
            self.sel.close()

    def handle_accept(self, conn, addr):
        print(f"[*] Accepted connection from {addr}")
        # Enable TCP keepalive to detect abrupt dead peers
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, 'TCP_KEEPIDLE'):
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 5)
        if hasattr(socket, 'TCP_KEEPINTVL'):
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 2)
        if hasattr(socket, 'TCP_KEEPCNT'):
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
        # Wait for CONNECT message to register player session
        self.sel.register(conn, selectors.EVENT_READ, data={"type": "unauthenticated", "buffer": b""})

    def handle_client_data(self, sock):
        data_obj = self.sel.get_key(sock).data
        if not data_obj:
            return
        
        # Read available data
        try:
            chunk = sock.recv(4096)
        except Exception:
            chunk = b""

        if not chunk:
            raise ConnectionResetError("Client disconnected")

        data_obj["buffer"] += chunk
        buffer = data_obj["buffer"]

        # Parse framed messages (2-byte big-endian length prefix)
        while len(buffer) >= 2:
            msg_len = struct.unpack('>H', buffer[:2])[0]
            if len(buffer) < 2 + msg_len:
                # Incomplete message, wait for more data
                break
            
            packet = buffer[2:2 + msg_len]
            buffer = buffer[2 + msg_len:]
            data_obj["buffer"] = buffer

            try:
                msg = json.loads(packet.decode('utf-8'))
                self.process_message(sock, msg)
            except json.JSONDecodeError:
                send_message(sock, {
                    "type": "ERROR",
                    "timestamp": time.time(),
                    "error_message": "Malformed JSON payload received."
                })

    def process_message(self, sock, msg):
        m_type = msg.get("type")
        timestamp = time.time()

        if m_type == "CONNECT":
            session_id = msg.get("session_id")
            print(f"[*] Received CONNECT from session: {session_id}")
            
            # Check if reconnecting dropped player
            if session_id == self.player1_session:
                if self.player1_sock and self.player1_sock != sock:
                    try:
                        self.sel.unregister(self.player1_sock)
                        self.player1_sock.close()
                    except Exception:
                        pass
                self.player1_sock = sock
                self.sel.modify(sock, selectors.EVENT_READ, data={"type": "player", "role": "Player 1", "buffer": b""})
                if self.state == "PAUSED":
                    self.state = "IN_GAME"
                    print("[*] Player 1 reconnected!")
                    send_message(sock, {"type": "RECONNECT_WAIT", "timestamp": timestamp, "message": "Reconnected! Restoring game state..."})
                    self.broadcast_state()
                    self.resume_turn()
                else:
                    print("[*] Player 1 re-attached to active session.")
                    send_message(sock, {"type": "RECONNECT_WAIT", "timestamp": timestamp, "message": "Reconnected! Restoring game state..."})
                    self.broadcast_state()
                return
            elif session_id == self.player2_session:
                if self.player2_sock and self.player2_sock != sock:
                    try:
                        self.sel.unregister(self.player2_sock)
                        self.player2_sock.close()
                    except Exception:
                        pass
                self.player2_sock = sock
                self.sel.modify(sock, selectors.EVENT_READ, data={"type": "player", "role": "Player 2", "buffer": b""})
                if self.state == "PAUSED":
                    self.state = "IN_GAME"
                    print("[*] Player 2 reconnected!")
                    send_message(sock, {"type": "RECONNECT_WAIT", "timestamp": timestamp, "message": "Reconnected! Restoring game state..."})
                    self.broadcast_state()
                    self.resume_turn()
                else:
                    print("[*] Player 2 re-attached to active session.")
                    send_message(sock, {"type": "RECONNECT_WAIT", "timestamp": timestamp, "message": "Reconnected! Restoring game state..."})
                    self.broadcast_state()
                return

            # Normal lobby connection
            if self.player1_sock is None:
                self.player1_sock = sock
                self.player1_session = session_id
                self.sel.modify(sock, selectors.EVENT_READ, data={"type": "player", "role": "Player 1", "buffer": b""})
                send_message(sock, {"type": "LOBBY_WAIT", "timestamp": timestamp, "message": "Waiting for opponent..."})
                print("[*] Player 1 joined lobby.")
            elif self.player2_sock is None and sock != self.player1_sock:
                self.player2_sock = sock
                self.player2_session = session_id
                self.sel.modify(sock, selectors.EVENT_READ, data={"type": "player", "role": "Player 2", "buffer": b""})
                print("[*] Player 2 joined lobby. Starting game!")
                self.start_game()
            else:
                send_message(sock, {"type": "ERROR", "timestamp": timestamp, "error_message": "Lobby full."})

        elif m_type == "DISCONNECT":
            print(f"[*] Player requested disconnect.")
            self.handle_intentional_disconnect(sock)

        elif m_type == "MOVE":
            # Validate turn and process move
            key_info = self.sel.get_key(sock).data
            role = key_info.get("role")
            player_num = 1 if role == "Player 1" else 2

            if self.state != "IN_GAME":
                send_message(sock, {"type": "ILLEGAL_MOVE", "timestamp": timestamp, "reason": "Game is not active."})
                return

            if player_num != self.active_player:
                send_message(sock, {"type": "ILLEGAL_MOVE", "timestamp": timestamp, "reason": "Not your turn."})
                return

            action = msg.get("action")
            coordinate = msg.get("coordinate")
            print(f"[*] Received MOVE from {role}: action={action}, coordinate={coordinate}")

            # Validate action
            if action not in ["scan", "build abm", "launch"]:
                send_message(sock, {"type": "ILLEGAL_MOVE", "timestamp": timestamp, "reason": "Invalid action."})
                return

            # Execute move logic
            self.execute_move(role, action, coordinate)

    def start_game(self):
        self.state = "IN_GAME"
        timestamp = time.time()
        send_message(self.player1_sock, {"type": "GAME_START", "timestamp": timestamp, "role": "Player 1"})
        send_message(self.player2_sock, {"type": "GAME_START", "timestamp": timestamp, "role": "Player 2"})
        
        # Initialize board state and start turn 1
        self.broadcast_state()
        self.start_turn()

    def start_turn(self):
        timestamp = time.time()
        if self.active_player == 1:
            send_message(self.player1_sock, {"type": "YOUR_TURN", "timestamp": timestamp})
            send_message(self.player2_sock, {"type": "WAIT", "timestamp": timestamp})
        else:
            send_message(self.player2_sock, {"type": "YOUR_TURN", "timestamp": timestamp})
            send_message(self.player1_sock, {"type": "WAIT", "timestamp": timestamp})

    def resume_turn(self):
        self.start_turn()

    def execute_move(self, role, action, coordinate):
        timestamp = time.time()
        coordinate_upper = coordinate.upper()
        
        if action == "launch":
            # Add to pending missiles queue with 2 turns countdown
            self.pending_missiles.append({
                "attacker": role,
                "target": coordinate_upper,
                "turns_remaining": 2
            })
            alert_msg = f"WARNING: LAUNCH DETECTED AT {coordinate_upper}. IMPACT IN 2 TURNS."
            broadcast_msg(self.player1_sock, self.player2_sock, {"type": "ALERT", "timestamp": timestamp, "message": alert_msg})

        elif action == "scan":
            self.player_scans[role].add(coordinate_upper)
            alert_msg = f"{role} scanned sector {coordinate_upper}. High radiation anomaly detected."
            broadcast_msg(self.player1_sock, self.player2_sock, {"type": "ALERT", "timestamp": timestamp, "message": alert_msg})

        elif action == "build abm":
            self.player_builds[role].add(coordinate_upper)
            alert_msg = f"{role} constructed Anti-Ballistic Missile defense at {coordinate_upper}."
            broadcast_msg(self.player1_sock, self.player2_sock, {"type": "ALERT", "timestamp": timestamp, "message": alert_msg})

        # Update board representation
        self.board[0] = 1 if self.active_player == 1 else 2

        # Process pending missiles (decrement countdowns and resolve impacts)
        self.process_pending_missiles()

        # Check win/draw conditions
        p1_dead = self.destroyed_capitals["Player 1"]
        p2_dead = self.destroyed_capitals["Player 2"]

        if p1_dead and p2_dead:
            # Draw - Mutually Assured Destruction
            self.broadcast_state()
            game_over_msg = {
                "type": "GAME_OVER",
                "timestamp": timestamp,
                "result": "Draw",
                "message": "A strange game. The only winning move is not to play. Mutually Assured Destruction."
            }
            broadcast_msg(self.player1_sock, self.player2_sock, game_over_msg)
            self.reset_game()
            return
        elif p1_dead or p2_dead:
            winner = "Player 2" if p1_dead else "Player 1"
            
            self.broadcast_state()
            
            # Send GAME_OVER to both with appropriate result
            send_message(self.player1_sock, {
                "type": "GAME_OVER",
                "timestamp": timestamp,
                "result": "Win" if winner == "Player 1" else "Loss",
                "message": f"Decapitation strike successful! {winner} wins."
            })
            send_message(self.player2_sock, {
                "type": "GAME_OVER",
                "timestamp": timestamp,
                "result": "Win" if winner == "Player 2" else "Loss",
                "message": f"Decapitation strike successful! {winner} wins."
            })
            self.reset_game()
            return

        # Broadcast state update and switch turn
        status_str = f"Player {3 - self.active_player} Turn"
        self.broadcast_state(status=status_str)
        
        # Switch turn
        self.active_player = 2 if self.active_player == 1 else 1
        self.start_turn()

    def process_pending_missiles(self):
        timestamp = time.time()
        remaining_missiles = []

        for m in self.pending_missiles:
            m["turns_remaining"] -= 1
            if m["turns_remaining"] <= 0:
                # Missile impacts!
                attacker = m["attacker"]
                target = m["target"]
                defender = "Player 2" if attacker == "Player 1" else "Player 1"
                defender_capital = self.capital_coordinates[defender]

                # Check if defender built ABM defense at target cell
                if target in self.player_builds[defender]:
                    alert_msg = f"INTERCEPTED! ABM defense at {target} intercepted incoming missile from {attacker}!"
                    broadcast_msg(self.player1_sock, self.player2_sock, {"type": "ALERT", "timestamp": timestamp, "message": alert_msg})
                    print(f"[*] Missile targeted at {target} intercepted by ABM defense!")
                else:
                    # Missile hits target!
                    if target == defender_capital:
                        self.destroyed_capitals[defender] = True
                        alert_msg = f"IMPACT! DIRECT HIT ON CAPITAL CITY AT {target}! {defender} CAPITAL DESTROYED!"
                        broadcast_msg(self.player1_sock, self.player2_sock, {"type": "ALERT", "timestamp": timestamp, "message": alert_msg})
                        print(f"[*] CAPITAL DESTROYED for {defender} at {target}!")
                    else:
                        alert_msg = f"IMPACT! Missile from {attacker} detonated at {target}. Sector neutralized."
                        broadcast_msg(self.player1_sock, self.player2_sock, {"type": "ALERT", "timestamp": timestamp, "message": alert_msg})
                        print(f"[*] Missile impact at {target}.")
            else:
                remaining_missiles.append(m)

        self.pending_missiles = remaining_missiles

    def send_state_to_player(self, sock, role, status):
        if not sock:
            return
        timestamp = time.time()
        state_msg = {
            "type": "STATE_UPDATE",
            "timestamp": timestamp,
            "status": status,
            "scanned": list(self.player_scans[role]),
            "builds": list(self.player_builds[role]),
            "capital": self.capital_coordinates[role],
            "board": self.board
        }
        try:
            send_message(sock, state_msg)
        except Exception:
            pass

    def broadcast_state(self, status=None):
        if status is None:
            status = f"Player {self.active_player} Turn"
        self.send_state_to_player(self.player1_sock, "Player 1", status)
        self.send_state_to_player(self.player2_sock, "Player 2", status)

    def handle_disconnect(self, sock):
        print(f"[*] Socket disconnected abruptly: {sock}")
        try:
            self.sel.unregister(sock)
            sock.close()
        except Exception:
            pass

        timestamp = time.time()
        if sock == self.player1_sock:
            self.player1_sock = None
            if self.state == "IN_GAME":
                self.state = "PAUSED"
                if self.player2_sock:
                    send_message(self.player2_sock, {
                        "type": "DROPPED_PLAYER",
                        "timestamp": timestamp,
                        "message": "Opponent disconnected. Waiting for them to return..."
                    })
        elif sock == self.player2_sock:
            self.player2_sock = None
            if self.state == "IN_GAME":
                self.state = "PAUSED"
                if self.player1_sock:
                    send_message(self.player1_sock, {
                        "type": "DROPPED_PLAYER",
                        "timestamp": timestamp,
                        "message": "Opponent disconnected. Waiting for them to return..."
                    })

    def handle_intentional_disconnect(self, sock):
        timestamp = time.time()
        try:
            self.sel.unregister(sock)
            sock.close()
        except Exception:
            pass

        if sock == self.player1_sock:
            self.player1_sock = None
            if self.player2_sock:
                send_message(self.player2_sock, {
                    "type": "GAME_OVER",
                    "timestamp": timestamp,
                    "result": "Win",
                    "message": "Opponent forfeited. You win."
                })
        elif sock == self.player2_sock:
            self.player2_sock = None
            if self.player1_sock:
                send_message(self.player1_sock, {
                    "type": "GAME_OVER",
                    "timestamp": timestamp,
                    "result": "Win",
                    "message": "Opponent forfeited. You win."
                })
        self.reset_game()

    def reset_game(self):
        self.state = "LOBBY"
        self.active_player = 1
        self.player1_sock = None
        self.player2_sock = None
        self.player1_session = None
        self.player2_session = None
        self.board = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        self.destroyed_capitals = {"Player 1": False, "Player 2": False}
        self.player_scans = {"Player 1": set(), "Player 2": set()}
        self.player_builds = {"Player 1": set(), "Player 2": set()}
        self.pending_missiles = []
        print("[*] Game reset to LOBBY state.")

def broadcast_msg(sock1, sock2, msg):
    for s in [sock1, sock2]:
        if s:
            try:
                send_message(s, msg)
            except Exception:
                pass

if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Global Thermonuclear War Game Server")
    parser.add_argument("-p", "--port", type=int, required=True, help="Listening port (1024-65535)")
    args = parser.parse_args()

    if not (1024 <= args.port <= 65535):
        print(f"[ERROR] Invalid port {args.port}. Port must be in the range 1024-65535.")
        sys.exit(1)
    
    server = GameServer(host='0.0.0.0', port=args.port)
    server.start()
