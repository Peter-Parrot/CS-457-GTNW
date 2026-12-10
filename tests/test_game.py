import os
import sys
import socket
import json
import struct
import time
import threading

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "code")))
from server import GameServer


def send_msg(sock, msg):
    payload = json.dumps(msg).encode("utf-8")
    header = struct.pack(">H", len(payload))
    sock.sendall(header + payload)


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def recv_msg(sock, timeout=2.0):
    sock.settimeout(timeout)
    header = recv_exact(sock, 2)
    if not header:
        return None
    msg_len = struct.unpack(">H", header)[0]
    payload = recv_exact(sock, msg_len)
    if not payload:
        return None
    return json.loads(payload.decode("utf-8"))


def recv_until_type(sock, target_type, timeout=2.0):
    """Consume framed messages until target_type is seen or timeout expires."""
    msgs = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        remaining = max(0.1, deadline - time.time())
        try:
            m = recv_msg(sock, timeout=remaining)
        except socket.timeout:
            break
        if m is None:
            break
        msgs.append(m)
        if m.get("type") == target_type:
            break
    return msgs


def test_full_game_flow():
    # Pick an available ephemeral port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tmp:
        tmp.bind(("127.0.0.1", 0))
        port = tmp.getsockname()[1]

    test_server = GameServer("127.0.0.1", port, grace_period=5.0, replay_log="")
    t = threading.Thread(target=test_server.start, daemon=True)
    t.start()
    time.sleep(0.3)

    c1 = None
    c1_new = None
    c2 = None

    try:
        # 1. Client 1 connects
        c1 = socket.create_connection(("127.0.0.1", port))
        send_msg(c1, {"type": "CONNECT", "timestamp": time.time(), "session_id": "terminal_01"})
        msg1 = recv_msg(c1)
        assert msg1["type"] == "LOBBY_WAIT", f"Expected LOBBY_WAIT, got {msg1}"

        # 2. Client 2 connects -> game starts
        c2 = socket.create_connection(("127.0.0.1", port))
        send_msg(c2, {"type": "CONNECT", "timestamp": time.time(), "session_id": "terminal_02"})

        c1_start = recv_until_type(c1, "YOUR_TURN")
        c2_start = recv_until_type(c2, "WAIT")
        assert [m["type"] for m in c1_start] == ["GAME_START", "ALERT", "STATE_UPDATE", "YOUR_TURN"], c1_start
        assert [m["type"] for m in c2_start] == ["GAME_START", "ALERT", "STATE_UPDATE", "WAIT"], c2_start
        print("[PASS] Lobby join and GAME_START handshake verified.")

        # 3. Turn 1: Player 1 launches at C26 (Player 2's capital, 2-turn countdown)
        send_msg(c1, {
            "type": "MOVE",
            "timestamp": time.time(),
            "action": "launch",
            "coordinate": "C26",
        })
        _ = recv_until_type(c1, "WAIT")
        _ = recv_until_type(c2, "YOUR_TURN")

        # 4. Abrupt disconnect of Player 1 (no DISCONNECT packet)
        c1.close()
        c1 = None
        dp = recv_msg(c2)
        assert dp["type"] == "DROPPED_PLAYER", f"Expected DROPPED_PLAYER, got {dp}"
        assert test_server.state == "PAUSED"
        assert test_server.player_status["Player 1"] == "TEMPORARILY_DISCONNECTED"
        print("[PASS] Abrupt disconnect paused match and preserved state.")

        # 5. Player 1 reconnects with same session_id -> receives STATE_RESUME
        c1_new = socket.create_connection(("127.0.0.1", port))
        send_msg(c1_new, {"type": "CONNECT", "timestamp": time.time(), "session_id": "terminal_01"})

        reconnect_msgs = recv_until_type(c1_new, "WAIT")
        assert reconnect_msgs[0]["type"] == "STATE_RESUME", f"Expected STATE_RESUME, got {reconnect_msgs}"
        assert reconnect_msgs[0]["role"] == "Player 1"
        _ = recv_until_type(c2, "YOUR_TURN")
        print("[PASS] Stateful reconnection (STATE_RESUME) passed successfully!")

        # 6. Turn 2: Player 2 makes a move (missile turns_remaining: 2 -> 1)
        send_msg(c2, {
            "type": "MOVE",
            "timestamp": time.time(),
            "action": "scan",
            "coordinate": "A2",
        })
        _ = recv_until_type(c2, "WAIT")
        _ = recv_until_type(c1_new, "YOUR_TURN")

        # 7. Turn 3: Player 1 makes a move (missile turns_remaining: 1 -> 0 -> IMPACT on C26 -> GAME_OVER)
        send_msg(c1_new, {
            "type": "MOVE",
            "timestamp": time.time(),
            "action": "scan",
            "coordinate": "B4",
        })
        p1_end = recv_until_type(c1_new, "GAME_OVER")
        p2_end = recv_until_type(c2, "GAME_OVER")

        p1_go = [m for m in p1_end if m.get("type") == "GAME_OVER"]
        p2_go = [m for m in p2_end if m.get("type") == "GAME_OVER"]
        assert len(p1_go) == 1 and p1_go[0]["result"] == "Win", f"Expected P1 Win, got {p1_end}"
        assert len(p2_go) == 1 and p2_go[0]["result"] == "Loss", f"Expected P2 Loss, got {p2_end}"
        print("[PASS] 2-turn missile delay and win condition test passed successfully!")
        print("Full game flow test steps executed successfully!")
    finally:
        test_server._running = False
        for s in (c1, c1_new, c2):
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
        t.join(timeout=2.0)


if __name__ == "__main__":
    test_full_game_flow()
