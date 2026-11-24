#!/usr/bin/env python3
import subprocess
import time
import sys

def main():
    print("[*] Launching Global Thermonuclear War Game Session...")
    
    # 1. Start Server on port 5000
    print("[*] Starting Server on port 5000...")
    server_cmd = ["gnome-terminal", "--", "python3", "server.py", "-p", "5000"]
    try:
        subprocess.Popen(server_cmd)
    except FileNotFoundError:
        # Fallback to xterm or screen if gnome-terminal is not available
        try:
            subprocess.Popen(["xterm", "-e", "python3 server.py -p 5000"])
        except FileNotFoundError:
            print("[!] No terminal emulator found (gnome-terminal, xterm). Running server in background...")
            subprocess.Popen([sys.executable, "server.py", "-p", "5000"])

    time.sleep(1)

    # 2. Start Player 1 Client
    print("[*] Starting Player 1 Client...")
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
