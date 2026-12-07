import socket
import json
import struct
import time
import sys
import threading

def send_message(sock, msg_dict):
    payload = json.dumps(msg_dict).encode('utf-8')
    header = struct.pack('>H', len(payload))
    sock.sendall(header + payload)

class GameClient:
    def __init__(self, host='127.0.0.1', port=5000, session_id='terminal_01'):
        self.host = host
        self.port = port
        self.session_id = session_id
        self.sock = None
        self.running = True
        self.my_turn = False
        self.role = None
        self.game_active = True
        self.last_messages = ["Game initialized. Waiting for actions..."]

    def start(self):
        import os
        os.system('cls' if os.name == 'nt' else 'clear')

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.connect((self.host, self.port))
            print(f"[*] Connected to Game Server at {self.host}:{self.port}")
        except Exception as e:
            print(f"[!] Connection failed: {e}")
            return

        # Send CONNECT message
        timestamp = time.time()
        send_message(self.sock, {
            "type": "CONNECT",
            "timestamp": timestamp,
            "session_id": self.session_id
        })

        # Start background listener thread for receiving server messages
        listener_thread = threading.Thread(target=self.listen_server, daemon=True)
        listener_thread.start()

        # Main CLI user input loop
        try:
            while self.running:
                if self.my_turn:
                    print("\n--- YOUR TURN ---")
                    print("Available actions:")
                    print("  1. scan <coordinate>      (e.g., scan B4)")
                    print("  2. build abm <coordinate> (e.g., build abm C4)")
                    print("  3. launch <coordinate>    (e.g., launch A1 or J10)")
                    print("  4. quit                   (Disconnect)")
                    
                    try:
                        cmd = input("Command> ").strip()
                    except (KeyboardInterrupt, EOFError):
                        cmd = "quit"

                    if not cmd:
                        continue

                    if cmd.lower() == "quit":
                        send_message(self.sock, {"type": "DISCONNECT", "timestamp": time.time()})
                        self.running = False
                        break

                    parts = cmd.split(maxsplit=1)
                    action = parts[0].lower()
                    
                    if action == "scan":
                        coord = parts[1] if len(parts) > 1 else "A1"
                        send_message(self.sock, {
                            "type": "MOVE",
                            "timestamp": time.time(),
                            "action": "scan",
                            "coordinate": coord
                        })
                        self.my_turn = False # Wait for turn handover
                    elif action == "build":
                        # expecting 'abm <coord>'
                        subparts = parts[1].split(maxsplit=1) if len(parts) > 1 else []
                        if len(subparts) == 2 and subparts[0].lower() == "abm":
                            coord = subparts[1]
                            send_message(self.sock, {
                                "type": "MOVE",
                                "timestamp": time.time(),
                                "action": "build abm",
                                "coordinate": coord
                            })
                            self.my_turn = False
                        else:
                            print("[!] Invalid syntax. Use: build abm <coordinate>")
                    elif action == "launch":
                        coord = parts[1] if len(parts) > 1 else "J10"
                        send_message(self.sock, {
                            "type": "MOVE",
                            "timestamp": time.time(),
                            "action": "launch",
                            "coordinate": coord
                        })
                        self.my_turn = False
                    else:
                        print("[!] Unknown action. Choose: scan, build abm, launch, quit")
                else:
                    # In waiting or lobby state, sleep briefly
                    time.sleep(0.5)
                    if not self.running:
                        break
        except KeyboardInterrupt:
            print("\n[*] Exiting client...")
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
                    print("\n[!] Connection closed by server.")
                    self.running = False
                    break
                
                buffer += chunk
                while len(buffer) >= 2:
                    msg_len = struct.unpack('>H', buffer[:2])[0]
                    if len(buffer) < 2 + msg_len:
                        break
                    
                    packet = buffer[2:2 + msg_len]
                    buffer = buffer[2 + msg_len:]

                    try:
                        msg = json.loads(packet.decode('utf-8'))
                        self.handle_server_message(msg)
                    except json.JSONDecodeError:
                        print("[!] Error parsing incoming packet.")
        except Exception as e:
            if self.running:
                print(f"\n[!] Network error: {e}")
            self.running = False

    def render_grid(self, scanned_set, builds_set, capital_coord):
        import os
        os.system('cls' if os.name == 'nt' else 'clear')
        if self.last_messages:
            print("=" * 110)
            print("LAST 5 MOVES / EVENTS:")
            for m in self.last_messages[-5:]:
                print(f"  - {m}")
            print("=" * 110 + "\n")
        
        # 18x32 World Map (16:9 Aspect Ratio) using straight ASCII characters ('/', '\', '|', '-', '_')
        # Outlining North America, South America, Europe, Africa, Asia, Australia, and Antarctica true to Earth.
        continent_borders = {
            # North America (Rows A-E, Cols 2-12)
            ("A", 4): "/", ("A", 5): "_", ("A", 6): "_", ("A", 7): "_", ("A", 8): "\\",
            ("B", 3): "/", ("B", 9): "\\", ("B", 10): "_", ("B", 11): "\\",
            ("C", 2): "/", ("C", 11): "|", ("C", 12): "\\",
            ("D", 3): "\\", ("D", 4): "_", ("D", 5): "_", ("D", 9): "_", ("D", 10): "/",
            ("E", 6): "|", ("E", 8): "\\", ("E", 9): "/",

            # Central America & Caribbean (Row F, Cols 8-10)
            ("F", 8): "\\", ("F", 9): "_", ("F", 10): "/",

            # South America (Rows G-L, Cols 8-15)
            ("G", 9): "/", ("G", 12): "\\",
            ("H", 8): "/", ("H", 13): "\\",
            ("I", 8): "|", ("I", 13): "|",
            ("J", 9): "|", ("J", 12): "|",
            ("K", 10): "\\", ("K", 11): "/",
            ("L", 11): "\\",

            # Greenland (Rows A-B, Cols 14-16)
            ("A", 14): "/", ("A", 15): "_", ("A", 16): "\\",
            ("B", 14): "\\", ("B", 15): "_", ("B", 16): "/",

            # Europe (Rows B-E, Cols 15-21)
            ("B", 18): "/", ("B", 19): "_", ("B", 20): "\\",
            ("C", 16): "/", ("C", 17): "_", ("C", 21): "\\",
            ("D", 16): "\\", ("D", 18): "_", ("D", 20): "_", ("D", 21): "|",
            ("E", 17): "\\", ("E", 19): "/",

            # Africa (Rows E-L, Cols 17-23)
            ("E", 18): "/", ("E", 22): "\\",
            ("F", 17): "/", ("F", 23): "\\",
            ("G", 17): "|", ("G", 23): "|",
            ("H", 17): "|", ("H", 23): "|",
            ("I", 17): "|", ("I", 22): "|",
            ("J", 18): "\\", ("J", 21): "/",
            ("K", 19): "\\", ("K", 20): "/",
            ("L", 20): "\\",

            # Asia (Rows A-G, Cols 20-30)
            ("A", 21): "/", ("A", 22): "_", ("A", 23): "_", ("A", 24): "_", ("A", 25): "_", ("A", 26): "\\",
            ("B", 21): "|", ("B", 27): "\\", ("B", 28): "_", ("B", 29): "\\",
            ("C", 22): "/", ("C", 25): "_", ("C", 30): "|",
            ("D", 23): "\\", ("D", 25): "_", ("D", 29): "/",
            ("E", 24): "\\", ("E", 28): "/",
            ("F", 25): "\\", ("F", 27): "/",

            # Southeast Asia & Indonesia (Rows E-H, Cols 28-31)
            ("E", 30): "/", ("E", 31): "\\",
            ("F", 30): "\\", ("F", 31): "/",
            ("G", 29): "/", ("G", 30): "\\",

            # Australia (Rows I-L, Cols 27-31)
            ("I", 27): "/", ("I", 28): "_", ("I", 29): "_", ("I", 30): "\\",
            ("J", 26): "/", ("J", 31): "|",
            ("K", 26): "|", ("K", 31): "|",
            ("L", 27): "\\", ("L", 30): "/",

            # Antarctica (Rows Q-R, Cols 3-30)
            ("Q", 4): "_", ("Q", 8): "_", ("Q", 12): "_", ("Q", 16): "_", ("Q", 20): "_", ("Q", 24): "_", ("Q", 28): "_",
            ("R", 3): "/", ("R", 4): "_", ("R", 9): "_", ("R", 14): "_", ("R", 19): "_", ("R", 24): "_", ("R", 29): "_", ("R", 30): "\\"
        }

        rows = "ABCDEFGHIJKLMNOPQR"
        cols = list(range(1, 33))
        print("=== GLOBAL THERMONUCLEAR WAR: WORLD CONTINENTAL MAP (16:9 ASPECT RATIO) ===")
        print("     " + " ".join(f"{c:2}" for c in cols))
        print("   +" + "---" * 32 + "-")
        for r in rows:
            row_str = f"{r:2} |"
            for c in cols:
                coord = f"{r}{c}"
                if coord == capital_coord:
                    symbol = "C"
                elif coord in builds_set:
                    symbol = "B"
                elif coord in scanned_set:
                    symbol = "S"
                elif (r, c) in continent_borders:
                    symbol = continent_borders[(r, c)]
                else:
                    symbol = " "
                row_str += f" {symbol} "
            print(row_str + "|")
        print("   +" + "---" * 32 + "-")
        print("Legend: [/, \\, |, -, _] World Continental Borders  [C] Capital  [B] ABM Defense  [S] Scanned Target\n")

    def handle_server_message(self, msg):
        m_type = msg.get("type")
        
        if m_type == "LOBBY_WAIT":
            print(f"\n[LOBBY] {msg.get('message')}")
        elif m_type == "GAME_START":
            self.role = msg.get("role")
            print(f"\n[GAME START] Assigned Role: {self.role}")
        elif m_type == "YOUR_TURN":
            self.my_turn = True
        elif m_type == "WAIT":
            self.my_turn = False
            print("\n[WAIT] Opponent's turn. Please stand by...")
        elif m_type == "ILLEGAL_MOVE":
            msg_str = f"[ILLEGAL MOVE] {msg.get('reason')}"
            self.last_messages.append(msg_str)
            print(f"\n{msg_str}")
            self.my_turn = True # Re-enable turn for retry
        elif m_type == "ALERT":
            msg_str = f"{msg.get('message')}"
            self.last_messages.append(msg_str)
            print(f"\n*** ALERT *** {msg_str}")
        elif m_type == "STATE_UPDATE":
            print(f"\n[STATE UPDATE] Status: {msg.get('status')}")
            scanned = set(msg.get('scanned', []))
            builds = set(msg.get('builds', []))
            capital = msg.get('capital', 'A1')
            self.render_grid(scanned, builds, capital)
        elif m_type == "GAME_OVER":
            msg_str = f"GAME OVER [{msg.get('result')}]: {msg.get('message')}"
            self.last_messages.append(msg_str)
            print(f"\n=== {msg_str} ===")
            self.running = False
        elif m_type == "ERROR":
            msg_str = f"[SERVER ERROR] {msg.get('error_message')}"
            self.last_messages.append(msg_str)
            print(f"\n{msg_str}")
        elif m_type == "DROPPED_PLAYER":
            msg_str = f"[WARNING] {msg.get('message')}"
            self.last_messages.append(msg_str)
            print(f"\n{msg_str}")
        elif m_type == "RECONNECT_WAIT":
            msg_str = f"[RECONNECT] {msg.get('message')}"
            self.last_messages.append(msg_str)
            print(f"\n{msg_str}")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Global Thermonuclear War Game Client")
    parser.add_argument("-i", "--host", required=True, help="Server DNS hostname or IP")
    parser.add_argument("-p", "--port", type=int, required=True, help="Server port (1024-65535)")
    parser.add_argument("-s", "--session", default="terminal_01", help="Session ID")
    args = parser.parse_args()

    if not (1024 <= args.port <= 65535):
        print(f"[ERROR] Invalid port {args.port}. Port must be in the range 1024-65535.")
        sys.exit(1)

    try:
        server_ip = socket.gethostbyname(args.host)
    except socket.gaierror as e:
        print(f"[ERROR] Unable to resolve DNS hostname '{args.host}'.")
        print("Please check your Cisco router DNS configuration ('ip dns server' / 'ip host') or verify domain spelling.")
        sys.exit(1)

    client = GameClient(host=server_ip, port=args.port, session_id=args.session)
    client.start()
