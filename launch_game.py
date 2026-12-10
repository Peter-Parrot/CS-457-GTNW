#!/usr/bin/env python3
import argparse
import os
import shlex
import shutil
import socket
import subprocess
import sys
import time


def check_diagnostics(port=5000):
    print("[DIAGNOSTIC] === Environment & Compatibility Audit ===")
    print(f"[DIAGNOSTIC] Detected Platform: {sys.platform}")
    print(f"[DIAGNOSTIC] Python Executable: {sys.executable}")
    print(f"[DIAGNOSTIC] TTY attached to stdin: {sys.stdin.isatty()}")

    emulators = ["gnome-terminal", "xterm", "osascript"]
    for em in emulators:
        path = shutil.which(em)
        print(f"[DIAGNOSTIC] Binary '{em}': {'FOUND at ' + path if path else 'NOT FOUND'}")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            print(f"[DIAGNOSTIC] Port {port}: AVAILABLE for binding")
        except OSError as e:
            print(f"[DIAGNOSTIC] Port {port}: IN USE / CONFLICT detected ({e})")
    print("[DIAGNOSTIC] =========================================\n")


def spawn_in_terminal(cmd_list, workdir):
    """Spawn a command in a new terminal window (macOS/Linux), falling back to background."""
    shell_cmd = " ".join(shlex.quote(arg) for arg in cmd_list)

    if sys.platform == "darwin":
        full_cmd = f"cd {shlex.quote(workdir)} && {shell_cmd}"
        escaped_cmd = full_cmd.replace("\\", "\\\\").replace('"', '\\"')
        script = f'tell application "Terminal" to do script "{escaped_cmd}"'
        subprocess.Popen(["osascript", "-e", script])
        return

    if shutil.which("gnome-terminal"):
        subprocess.Popen(["gnome-terminal", "--working-directory", workdir, "--", *cmd_list])
        return

    if shutil.which("xterm"):
        subprocess.Popen(["xterm", "-e", f"cd {shlex.quote(workdir)} && {shell_cmd}"])
        return

    print(f"[!] No terminal emulator found. Running in background: {shell_cmd}")
    subprocess.Popen(cmd_list, cwd=workdir)


def main():
    parser = argparse.ArgumentParser(description="Launch Global Thermonuclear War Server and 2 Clients")
    parser.add_argument("-p", "--port", type=int, default=5000, help="Server port 1024-65535 (default: 5000)")
    parser.add_argument("-g", "--grace", type=float, default=60.0, help="Reconnect grace period in seconds (default: 60)")
    parser.add_argument("-i", "--host", default="127.0.0.1", help="Host/DNS name for clients to connect to (default: 127.0.0.1)")
    parser.add_argument("-l", "--log", default="match_replay.jsonl", help="Path to JSONL replay log (default: match_replay.jsonl, empty to disable)")
    parser.add_argument("--p1-session", default="player_1_terminal", help="Session ID for Player 1 (default: player_1_terminal)")
    parser.add_argument("--p2-session", default="player_2_terminal", help="Session ID for Player 2 (default: player_2_terminal)")
    parser.add_argument("--no-color", action="store_true", help="Pass --no-color to both clients")
    args = parser.parse_args()

    if not (1024 <= args.port <= 65535):
        print(f"[ERROR] Invalid port {args.port}. Port must be in the range 1024-65535.")
        sys.exit(1)

    repo_root = os.path.dirname(os.path.abspath(__file__))
    server_script = os.path.join("code", "server.py")
    client_script = os.path.join("code", "client.py")

    for rel_path in (server_script, client_script):
        abs_path = os.path.join(repo_root, rel_path)
        if not os.path.isfile(abs_path):
            print(f"[ERROR] Required script not found: {abs_path}")
            sys.exit(1)

    py_exec = sys.executable or "python3"

    check_diagnostics(args.port)
    print(f"[*] Launching Global Thermonuclear War Game Session on {args.host}:{args.port}...")

    # 1. Start Server
    server_cmd = [
        py_exec,
        server_script,
        "-p", str(args.port),
        "-g", str(args.grace),
        "-l", args.log,
    ]
    print(f"[*] Starting Server on port {args.port} (grace: {int(args.grace)}s, log: {args.log or 'disabled'})...")
    spawn_in_terminal(server_cmd, repo_root)
    time.sleep(1.0)

    # 2. Start Player 1 Client
    p1_cmd = [py_exec, client_script, "-i", args.host, "-p", str(args.port), "-s", args.p1_session]
    if args.no_color:
        p1_cmd.append("--no-color")
    print(f"[*] Starting Player 1 Client (session: {args.p1_session})...")
    spawn_in_terminal(p1_cmd, repo_root)
    time.sleep(1.0)

    # 3. Start Player 2 Client
    p2_cmd = [py_exec, client_script, "-i", args.host, "-p", str(args.port), "-s", args.p2_session]
    if args.no_color:
        p2_cmd.append("--no-color")
    print(f"[*] Starting Player 2 Client (session: {args.p2_session})...")
    spawn_in_terminal(p2_cmd, repo_root)

    color_flag = " --no-color" if args.no_color else ""
    print("[*] All game processes initiated successfully!")
    print("[*] Tip: To test stateful reconnect, press Ctrl+C in Player 1 and re-run:")
    print(f"    python3 {client_script} -i {args.host} -p {args.port} -s {args.p1_session}{color_flag}")


if __name__ == "__main__":
    main()
