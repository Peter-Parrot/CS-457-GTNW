import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_SCRIPT = os.path.join(BASE_DIR, "code", "server.py")
CLIENT_SCRIPT = os.path.join(BASE_DIR, "code", "client.py")


def test_cli():
    print("=" * 60)
    print("Starting Comprehensive CLI Argument & DNS Exception Test Suite")
    print("=" * 60)

    def run_test(name, cmd, expected_code):
        print(f"\n[TEST] {name}")
        print(f"  Command: {' '.join(cmd)}")
        res = subprocess.run(cmd, cwd=BASE_DIR, capture_output=True, text=True)
        print(f"  Exit Code: {res.returncode} (Expected: {expected_code})")
        if res.stdout:
            print(f"  STDOUT:\n{res.stdout.strip()}")
        if res.stderr:
            print(f"  STDERR:\n{res.stderr.strip()}")
        assert res.returncode == expected_code, f"Expected {expected_code}, got {res.returncode}"
        print(f"  [PASS] {name}")
        return res

    # 1. Test server help (-h) and verify -g/--grace flag
    res_srv_h = run_test("Server Help Instruction (-h)", [sys.executable, SERVER_SCRIPT, "-h"], 0)
    assert "--grace" in res_srv_h.stdout

    # 2. Test server missing required argument (-p)
    run_test("Server Missing Required Port (-p)", [sys.executable, SERVER_SCRIPT], 2)

    # 3. Test server invalid port range
    res_srv_p = run_test("Server Invalid Port Range (-p 80)", [sys.executable, SERVER_SCRIPT, "-p", "80"], 1)
    assert "Invalid port" in res_srv_p.stdout

    # 4. Test client help (-h)
    res_cli_h = run_test("Client Help Instruction (-h)", [sys.executable, CLIENT_SCRIPT, "-h"], 0)
    assert "--session" in res_cli_h.stdout

    # 5. Test client missing required arguments (-i, -p)
    run_test("Client Missing Required Arguments (-i, -p)", [sys.executable, CLIENT_SCRIPT], 2)

    # 6. Test client invalid port range
    res_cli_p = run_test(
        "Client Invalid Port Range (-p 80)",
        [sys.executable, CLIENT_SCRIPT, "-i", "127.0.0.1", "-p", "80"],
        1,
    )
    assert "Invalid port" in res_cli_p.stdout

    # 7. Test client graceful DNS resolution failure (socket.gaierror)
    res = run_test(
        "Client Graceful DNS Error Handling",
        [sys.executable, CLIENT_SCRIPT, "-i", "nonesuchdomain.invalid", "-p", "5000"],
        1,
    )
    assert "Unable to resolve DNS hostname" in res.stdout
    assert "Cisco router DNS configuration" in res.stdout

    print("\n" + "=" * 60)
    print("All CLI tests passed successfully with verbose verification!")
    print("=" * 60)


if __name__ == "__main__":
    test_cli()
