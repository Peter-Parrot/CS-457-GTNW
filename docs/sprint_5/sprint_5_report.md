# Sprint 5: Link Degradation Testing, Stateful Reconnection & Final Architectural Report

**Course:** CS-457 / CS-557: Networking and Games (Global ThermoNuclear War)  
**Deliverable:** Combined Impairment, Reconnection & Architectural Report (`sprint_5_report.md`)  
**Submission Date:** December 06, 2026  

---

## Part A: Impairment & Stateful Reconnection Testing

### 1. CML Link Condition Parameters & Setup
In Cisco Modeling Labs (CML), link impairments were applied to the interface connecting **Router R1 to the Game Server Node (`Gi0/3 <--> eth0` on Subnet C)**. This subjects all client-server game traffic flowing through Router R1 to artificial network degradation.

- **Latency (RTT):** 150ms (within required 100ms – 250ms range)
- **Jitter:** 20ms
- **Packet Loss Rate:** 5% (within required 5% – 10% range)

*Topology Summary:*
- **Router R1:** Acts as the default gateway for all three subnets (Subnet A: `192.168.10.0/24`, Subnet B: `192.168.20.0/24`, Subnet C: `192.168.30.0/24`), dynamic DHCP server, and authoritative DNS server resolving `server.gtnw.edu` to `192.168.30.100`.
- **Client Nodes (`Client 1` & `Client 2`):** Execute player sessions communicating across R1 to the Game Server.

---

### 2. Wireshark Link Degradation Analysis (`sprint_5_degraded_network.pcap`)
Capturing traffic on `Gi0/3` under active 150ms latency and 5% packet loss revealed classic transport-layer recovery mechanisms:
1. **TCP Retransmissions (`tcp.analysis.retransmission`):** When game state update payloads or movement commands were dropped due to the 5% loss rate, TCP’s reliable retransmission timer expired, triggering re-sending of unacknowledged TCP segments.
2. **TCP Duplicate ACKs (`tcp.analysis.duplicate_ack`):** Upon receiving out-of-order segments caused by jitter and variable delay, the receiving TCP stack emitted duplicate ACKs to signal the expected sequence number gap.
3. **Round-Trip Time (RTT) Delays:** Packet delta-time timestamps showed increased RTTs averaging 150ms–300ms during active gameplay interactions.

---

### 3. Stateful Disconnect & Reconnect Recovery
The server implements robust state preservation and reconnection handling:
- **Detection:** When a client socket drops unexpectedly (`ConnectionResetError` or `BrokenPipeError`), the server catches the exception, unregisters the socket, marks the game state as `PAUSED`, and notifies the remaining client via a `DROPPED_PLAYER` notification message.
- **State Preservation:** The active game board, player scores, sector scans, ABM constructions, and active turn are preserved in server memory.
- **Reconnection Handshake:** When the player re-runs [`client.py`](client.py:1) with their original session identifier (e.g., `-s terminal_01`), the server recognizes the `CONNECT` message session ID, re-binds the new socket, sends a `STATE_RESUME` payload, broadcasts the current board state, and resumes the turn order seamlessly without data loss.

---

## Part B: Architectural Choices & Project Retrospective

### 1. Architectural Model Selection: Threads vs. Selectors
- **Server Architecture (`selectors`):** The game server [`server.py`](server.py:1) utilizes Python's event-driven `selectors` module (`selectors.DefaultSelector`) combined with non-blocking sockets (`setblocking(False)`). This allows a single-threaded server to efficiently manage multiple concurrent client connections, parse framed message buffers, and handle state transitions without the synchronization overhead, deadlock risks, or context-switching penalties associated with multi-threaded server designs.
- **Client Architecture (`threading`):** The game client [`client.py`](client.py:1) employs a dual-threaded model: the main thread manages user input and renders the ASCII world map grid, while a dedicated background listener thread (`listen_server`) handles asynchronous incoming server messages (`STATE_UPDATE`, `ALERT`, `GAME_OVER`). This ensures the user interface remains responsive even when network latency or packet loss delays server responses.

---

### 2. Library Choices & Rationale
| Library | Purpose | Rationale |
| :--- | :--- | :--- |
| `socket` | TCP Networking | Establishes reliable, connection-oriented stream sockets for game traffic across CML routers. |
| `selectors` | I/O Multiplexing | Enables non-blocking, asynchronous handling of multiple client connections on the game server. |
| `threading` | Background Listening | Allows clients to simultaneously receive server alerts/state updates while waiting for user CLI input. |
| `json` & `struct` | Protocol Framing | Implements explicit 2-byte big-endian length-prefixed framing (`struct.pack('>H', len(payload))`) combined with JSON serialization for unambiguous packet parsing. |
| `argparse` | CLI Configuration | Provides robust command-line argument parsing for hostnames, ports, and session identifiers. |

---

### 3. Project Retrospective
- **What Went Right:**
  - The custom length-prefixed protocol blueprint (`sprint_1_protocol.md`) eliminated TCP stream fragmentation issues completely.
  - The integration of CML routing, DNS resolution, and DHCP provided a realistic enterprise networking environment.
  - The stateful reconnection logic successfully bridges temporary network drops and CML impairments without forfeiting active matches.
- **What Could Be Improved:**
  - Adding cryptographic TLS encryption to TCP sockets for enhanced security against man-in-the-middle packet sniffing.
  - Implementing persistent server-side database storage (e.g., SQLite) for long-term player statistics and match history across server restarts.
  - Enhancing the ASCII graphical map renderer with curses/UI color formatting for improved player immersion.

---
*End of Sprint 5 Report*
