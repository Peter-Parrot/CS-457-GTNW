# Sprint 3: Socket Coding & Application Implementation

**Sprint Duration:** October 19 – November 01
**Deliverable Type:** Working Source Code (`client.py` & `server.py`) & Intermediate Demo (100 Points)
**Submission Deadline:** Sunday, November 01 at 11:59 PM  

---

## 1. Overview & Objectives

In Sprint 3, you translate your prior sprint design specifications (Sprint 1 protocol/FSM, Sprint 2 concurrency/behavior) into working application code (Python 3.x is recommended; other languages permitted). Initial development and software testing can take place on localhost / local developer machines while preparing for network infrastructure deployment in Sprint 4.

**Grading Weight:** This Sprint 3 deliverable is worth **100 Points** of your total 1000-Point Final Project grade.

**Planning & AI Guidance:** Students must lean on their prior programming experience to execute code implementation efficiently. While AI coding tools (Copilot, ChatGPT, Claude) may be used for code generation, **disciplined project planning and testing must be exercised** to ensure your codebase is completed on schedule without last-minute panic.

---

## 2. Technical Implementation Requirements

### 2.1 CLI Argument Parsing (30 Points)

Implement CLI argument parsing in both client and server applications:

#### Client Command (`client` binary / `client.py`)

```bash
python3 client.py -h
python3 client.py -i server.smith.edu -p 8080
```

* `-h`: Displays help instructions.
* `-i`: Server DNS hostname (required; resolved via `socket.gethostbyname()` or language equivalent).
* `-p`: Server port (required).

#### Server Command (`server` binary / `server.py`)

```bash
python3 server.py -h
python3 server.py -p 8080
```

* `-h`: Displays help instructions.
* `-p`: Listening port (required; binds to `0.0.0.0`).

---

### 2.2 Graceful DNS Resolution Exception Handling (Mandatory Requirement)

**Core Requirement:** The client application **MUST fail gracefully** if DNS resolution fails or if the DNS server is unreachable.

```python
import socket
import sys

try:
    server_ip = socket.gethostbyname(args.hostname)
except socket.gaierror as e:
    print(f"[ERROR] Unable to resolve DNS hostname '{args.hostname}'.")
    print("Please check your Cisco router DNS configuration ('ip dns server' / 'ip host') or verify domain spelling.")
    sys.exit(1)
```

* **Rule**: Catch DNS resolution errors explicitly (e.g. `socket.gaierror` in Python or `getaddrinfo`/`gai_strerror` errors in C/C++/Rust).
* **Forbidden**: Allowing the client application to crash with an unhandled exception or raw traceback printed to the console when DNS fails.
* **Output**: Output a clear, user-friendly error message advising the user to check their router DNS configuration and exit cleanly with non-zero status code `1`.

---

### 2.3 Network Transport & Protocol Implementation (70 Points)

* Create TCP sockets using `socket.socket(socket.AF_INET, socket.SOCK_STREAM)`.
* Implement serialization and framing mechanisms matching your Sprint 1 protocol blueprint.
* Integrate FSM state transition engine into `server.py` and concurrency architecture from Sprint 2.

---

### 2.4 CLI User Interface

* Render clean, human-readable CLI game boards or question prompts.
* Display clear turn status ("Your Turn", "Waiting for Player 2...") and score summaries.

---

## 3. Required Deliverables to Submit

1. **Source Code**: Fully functional `client.py` and `server.py` source files pushed to your Public Git repository.
2. **Intermediate Gameplay Execution Log**: Screenshot or console log capture demonstrating two client sessions connected to the server and completing at least 3 turns of gameplay.

---

## 4. Acceptance & Evaluation Criteria

* [ ] Client parses `-h`, `-i`, `-p` arguments; Server parses `-h`, `-p` arguments and binds to `0.0.0.0` (3 pts).
* [ ] Client resolves `server.[yourlastname].edu` via DNS hostname without hardcoded IPs.
* [ ] Client catches `socket.gaierror` and fails gracefully with a user-friendly error message if DNS is broken or unreachable.
* [ ] Server accepts 2 simultaneous client connections and executes FSM state transitions cleanly (7 pts).
* [ ] Code is formatted cleanly (PEP 8), modular, and contains explanatory comments.