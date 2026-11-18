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
        self.last_message = "Game initialized. Waiting for actions..."

    def start(self):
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
        if self.last_message:
            print("=" * 60)
            print(f"LAST MOVE / EVENT: {self.last_message}")
            print("=" * 60 + "\n")
        rows = "ABCDEFGHIJ"
        cols = list(range(1, 11))
        print("    " + " ".join(f"{c:2}" for c in cols))
        print("  +" + "---" * 10 + "-")
        for r in rows:
            row_str = f"{r} |"
            for c in cols:
                coord = f"{r}{c}"
                if coord == capital_coord:
                    symbol = "C"
                elif coord in builds_set:
                    symbol = "B"
                elif coord in scanned_set:
                    symbol = "S"
                else:
                    symbol = "."
                row_str += f" {symbol} "
            print(row_str + "|")
        print("  +" + "---" * 10 + "-")
        print("Legend: [.] Unexplored  [S] Scanned  [B] ABM Defense  [C] Capital\n")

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
            self.last_message = f"[ILLEGAL MOVE] {msg.get('reason')}"
            print(f"\n{self.last_message}")
            self.my_turn = True # Re-enable turn for retry
        elif m_type == "ALERT":
            self.last_message = f"{msg.get('message')}"
            print(f"\n*** ALERT *** {self.last_message}")
        elif m_type == "STATE_UPDATE":
            print(f"\n[STATE UPDATE] Status: {msg.get('status')}")
            scanned = set(msg.get('scanned', []))
            builds = set(msg.get('builds', []))
            capital = msg.get('capital', 'A1')
            self.render_grid(scanned, builds, capital)
        elif m_type == "GAME_OVER":
            self.last_message = f"GAME OVER [{msg.get('result')}]: {msg.get('message')}"
            print(f"\n=== {self.last_message} ===")
            self.running = False
        elif m_type == "ERROR":
            self.last_message = f"[SERVER ERROR] {msg.get('error_message')}"
            print(f"\n{self.last_message}")
        elif m_type == "DROPPED_PLAYER":
            self.last_message = f"[WARNING] {msg.get('message')}"
            print(f"\n{self.last_message}")
        elif m_type == "RECONNECT_WAIT":
            self.last_message = f"[RECONNECT] {msg.get('message')}"
            print(f"\n{self.last_message}")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Global Thermonuclear War Game Client")
    parser.add_argument("-i", "--host", required=True, help="Server DNS hostname")
    parser.add_argument("-p", "--port", type=int, required=True, help="Server port")
    parser.add_argument("-s", "--session", default="terminal_01", help="Session ID")
    args = parser.parse_args()

    try:
        server_ip = socket.gethostbyname(args.host)
    except socket.gaierror as e:
        print(f"[ERROR] Unable to resolve DNS hostname '{args.host}'.")
        print("Please check your Cisco router DNS configuration ('ip dns server' / 'ip host') or verify domain spelling.")
        sys.exit(1)

    client = GameClient(host=server_ip, port=args.port, session_id=args.session)
    client.start()
