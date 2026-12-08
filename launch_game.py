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
        script = f'tell application "Terminal" to do script "cd {shlex.quote(workdir)} && {shell_cmd}"'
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
    parser.add_argument("-p", "--port", type=int, default=5000, help="Server port (default: 5000)")
    parser.add_argument("-g", "--grace", type=float, default=60.0, help="Reconnect grace period in seconds (default: 60)")
    parser.add_argument("-i", "--host", default="127.0.0.1", help="Host for clients to connect to (default: 127.0.0.1)")
    args = parser.parse_args()

    workdir = os.path.dirname(os.path.abspath(__file__))
    py_exec = sys.executable or "python3"

    check_diagnostics(args.port)
    print(f"[*] Launching Global Thermonuclear War Game Session on {args.host}:{args.port}...")

    # 1. Start Server
    print(f"[*] Starting Server on port {args.port} (grace period: {int(args.grace)}s)...")
    spawn_in_terminal([py_exec, "server.py", "-p", str(args.port), "-g", str(args.grace)], workdir)
    time.sleep(1.0)

    # 2. Start Player 1 Client
    print("[*] Starting Player 1 Client (session: player_1_terminal)...")
    spawn_in_terminal(
        [py_exec, "client.py", "-i", args.host, "-p", str(args.port), "-s", "player_1_terminal"],
        workdir,
    )
    time.sleep(1.0)

    # 3. Start Player 2 Client
    print("[*] Starting Player 2 Client (session: player_2_terminal)...")
    spawn_in_terminal(
        [py_exec, "client.py", "-i", args.host, "-p", str(args.port), "-s", "player_2_terminal"],
        workdir,
    )

    print("[*] All game processes initiated successfully!")
    print(f"[*] Tip: To test stateful reconnect, press Ctrl+C in Player 1 and re-run:")
    print(f"    python3 client.py -i {args.host} -p {args.port} -s player_1_terminal")


if __name__ == "__main__":
    main()
