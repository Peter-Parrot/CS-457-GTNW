#!/usr/bin/env python3
import subprocess
import time
import sys
import shutil
import socket

def check_diagnostics(port=5000):
    print("[DIAGNOSTIC] === Environment & Compatibility Audit ===")
    print(f"[DIAGNOSTIC] Detected Platform: {sys.platform}")
    print(f"[DIAGNOSTIC] Python Executable: {sys.executable}")
    print(f"[DIAGNOSTIC] TTY attached to stdin: {sys.stdin.isatty()}")
    
    # Check terminal emulator availability
    emulators = ["gnome-terminal", "xterm", "osascript"]
    for em in emulators:
        path = shutil.which(em)
        print(f"[DIAGNOSTIC] Binary '{em}': {'FOUND at ' + path if path else 'NOT FOUND'}")

    # Check port 5000 availability
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            print(f"[DIAGNOSTIC] Port {port}: AVAILABLE for binding")
        except OSError as e:
            print(f"[DIAGNOSTIC] Port {port}: IN USE / CONFLICT detected ({e})")
    print("[DIAGNOSTIC] =========================================\n")

def main():
    check_diagnostics(5000)
    print("[*] Launching Global Thermonuclear War Game Session...")
    
    # 1. Start Server on port 5000
    print("[*] Starting Server on port 5000...")
    if sys.platform == "darwin":
        # macOS AppleScript Terminal spawn
        server_cmd = ["osascript", "-e", 'tell application "Terminal" to do script "cd ' + sys.path[0] + ' && python3 server.py -p 5000"']
    else:
        server_cmd = ["gnome-terminal", "--", "python3", "server.py", "-p", "5000"]

    try:
        subprocess.Popen(server_cmd)
    except FileNotFoundError:
        try:
            subprocess.Popen(["xterm", "-e", "python3 server.py -p 5000"])
        except FileNotFoundError:
            print("[!] No terminal emulator found. Running server in background...")
            subprocess.Popen([sys.executable, "server.py", "-p", "5000"])

    time.sleep(1)

    # 2. Start Player 1 Client
    print("[*] Starting Player 1 Client...")
    if sys.platform == "darwin":
        client1_cmd = ["osascript", "-e", 'tell application "Terminal" to do script "cd ' + sys.path[0] + ' && python3 client.py -i 127.0.0.1 -p 5000 -s player_1_terminal"']
    else:
        client1_cmd = ["gnome-terminal", "--", "python3", "client.py", "-i", "127.0.0.1", "-p", "5000", "-s", "player_1_terminal"]

    try:
        subprocess.Popen(client1_cmd)
    except FileNotFoundError:
        try:
            subprocess.Popen(["xterm", "-e", "python3 client.py -i 127.0.0.1 -p 5000 -s player_1_terminal"])
        except FileNotFoundError:
            print("[!] Running client 1 in background...")
            subprocess.Popen([sys.executable, "client.py", "-i", "127.0.0.1", "-p", "5000", "-s", "player_1_terminal"])

    time.sleep(1)

    # 3. Start Player 2 Client
    print("[*] Starting Player 2 Client...")
    if sys.platform == "darwin":
        client2_cmd = ["osascript", "-e", 'tell application "Terminal" to do script "cd ' + sys.path[0] + ' && python3 client.py -i 127.0.0.1 -p 5000 -s player_2_terminal"']
    else:
        client2_cmd = ["gnome-terminal", "--", "python3", "client.py", "-i", "127.0.0.1", "-p", "5000", "-s", "player_2_terminal"]

    try:
        subprocess.Popen(client2_cmd)
    except FileNotFoundError:
        try:
            subprocess.Popen(["xterm", "-e", "python3 client.py -i 127.0.0.1 -p 5000 -s player_2_terminal"])
        except FileNotFoundError:
            print("[!] Running client 2 in background...")
            subprocess.Popen([sys.executable, "client.py", "-i", "127.0.0.1", "-p", "5000", "-s", "player_2_terminal"])

    print("[*] All game processes initiated successfully!")

if __name__ == "__main__":
    main()
