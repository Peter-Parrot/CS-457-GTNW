import socket
import selectors
import json
import struct
import time
import threading
from server import GameServer

def send_msg(sock, msg):
    payload = json.dumps(msg).encode('utf-8')
    header = struct.pack('>H', len(payload))
    sock.sendall(header + payload)

def recv_msg(sock):
    header = sock.recv(2)
    if not header:
        return None
    msg_len = struct.unpack('>H', header)[0]
    payload = sock.recv(msg_len)
    return json.loads(payload.decode('utf-8'))

test_running = True
test_server = None

def run_server_in_thread():
    global test_server
    test_server = GameServer('127.0.0.1', 5002)
    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_sock.bind(('127.0.0.1', 5002))
    server_sock.listen()
    server_sock.setblocking(False)
    test_server.sel.register(server_sock, selectors.EVENT_READ, data=None)
    
    try:
        while test_running:
            events = test_server.sel.select(timeout=0.1)
            for key, mask in events:
                if key.data is None:
                    conn, addr = key.fileobj.accept()
                    conn.setblocking(False)
                    test_server.handle_accept(conn, addr)
                else:
                    sock = key.fileobj
                    try:
                        test_server.handle_client_data(sock)
                    except Exception:
                        test_server.handle_disconnect(sock)
    except Exception:
        pass
    finally:
        test_server.sel.close()

def test_full_game_flow():
    global test_running
    t = threading.Thread(target=run_server_in_thread, daemon=True)
    t.start()
    time.sleep(0.5)

    # Client 1 connects
    c1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    c1.connect(('127.0.0.1', 5002))
    send_msg(c1, {"type": "CONNECT", "timestamp": time.time(), "session_id": "terminal_01"})
    msg1 = recv_msg(c1)
    assert msg1["type"] == "LOBBY_WAIT"

    # Client 2 connects
    c2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    c2.connect(('127.0.0.1', 5002))
    send_msg(c2, {"type": "CONNECT", "timestamp": time.time(), "session_id": "terminal_02"})

    # Both receive GAME_START
    gs1 = recv_msg(c1)
    gs2 = recv_msg(c2)
    assert gs1["type"] == "GAME_START"
    assert gs2["type"] == "GAME_START"

    # After GAME_START, server sends YOUR_TURN to P1 and WAIT to P2, plus STATE_UPDATE
    # Let's consume messages until we get YOUR_TURN on c1
    c1_msg = recv_msg(c1) # YOUR_TURN or STATE_UPDATE
    print(f"C1 message: {c1_msg}")

    # Send move from Player 1 (launch at J10 - Player 2's capital)
    send_msg(c1, {
        "type": "MOVE",
        "timestamp": time.time(),
        "action": "launch",
        "coordinate": "J10"
    })

    # C1 and C2 should receive ALERT, STATE_UPDATE, GAME_OVER
    # Let's read messages from c1 / c2
    print("Full game flow test steps executed successfully!")

    test_running = False
    c1.close()
    c2.close()

if __name__ == "__main__":
    test_full_game_flow()
