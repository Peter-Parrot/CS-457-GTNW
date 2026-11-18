# Global Thermo-Nuclear War (GTNW) - CS 457

## Overview
Global Thermo-Nuclear War is a multi-player networked strategy game implemented in Python 3 following the specifications of Sprint 1 (Protocol & FSM), Sprint 2 (Concurrency & Architecture), and Sprint 3 (Socket Coding & Application Implementation).

---

## Technical Implementation & Features
- **CLI Argument Parsing**: Fully compliant with command-line specifications using Python's `argparse`.
- **DNS Resolution & Exception Handling**: Client resolves DNS hostnames via `socket.gethostbyname()` and catches `socket.gaierror` gracefully with user-friendly warnings and non-zero exit status (`1`).
- **Concurrent Game Server**: Uses `selectors` multiplexing to handle multiple concurrent client connections, lobby management, game states, and player reconnects.
- **Framed Protocol**: Custom 2-byte big-endian length-prefixed JSON serialization framing over TCP sockets (`socket.AF_INET`, `socket.SOCK_STREAM`).

---

## CLI Usage Instructions

### 1. Server Application ([`server.py`](server.py))
To start the game server listening on a specified port (binding to `0.0.0.0`):
```bash
python3 server.py -p 8080
```
To view help instructions:
```bash
python3 server.py -h
```

### 2. Client Application ([`client.py`](client.py))
To connect to the game server using a DNS hostname and port:
```bash
python3 client.py -i server.smith.edu -p 8080
```
With an optional session ID for reconnection support:
```bash
python3 client.py -i 127.0.0.1 -p 8080 -s terminal_01
```
To view help instructions:
```bash
python3 client.py -h
```

---

## Gameplay Instructions
When two clients connect to the [`server.py`](server.py) server, the game starts automatically. On your turn, choose from the available actions:
1. `scan <coordinate>` (e.g., `scan B4`) - Scan a sector for enemy activity or radiation anomalies.
2. `build abm <coordinate>` (e.g., `build abm C4`) - Construct an Anti-Ballistic Missile defense at a coordinate.
3. `launch <coordinate>` (e.g., `launch A1` or `launch J10`) - Launch a nuclear strike against the opponent's capital or territory.
4. `quit` - Forfeit the match and disconnect.

---

## Running Tests
To run the full integration game flow tests ([`test_game.py`](test_game.py)):
```bash
python3 test_game.py
```

To run the CLI argument parsing and DNS error handling test suite ([`test_cli.py`](test_cli.py)):
```bash
python3 test_cli.py
```
