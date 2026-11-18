import subprocess
import sys

def test_cli():
    print("=" * 60)
    print("Starting Comprehensive CLI Argument & DNS Exception Test Suite")
    print("=" * 60)

    # Helper to run and print verbose details
    def run_test(name, cmd, expected_code):
        print(f"\n[TEST] {name}")
        print(f"  Command: {' '.join(cmd)}")
        res = subprocess.run(cmd, capture_output=True, text=True)
        print(f"  Exit Code: {res.returncode} (Expected: {expected_code})")
        if res.stdout:
            print(f"  STDOUT:\n{res.stdout.strip()}")
        if res.stderr:
            print(f"  STDERR:\n{res.stderr.strip()}")
        assert res.returncode == expected_code
        print(f"  [PASS] {name}")
        return res

    # 1. Test server help (-h)
    run_test("Server Help Instruction (-h)", [sys.executable, "server.py", "-h"], 0)

    # 2. Test server missing required argument (-p)
    run_test("Server Missing Required Port (-p)", [sys.executable, "server.py"], 2)

    # 3. Test client help (-h)
    run_test("Client Help Instruction (-h)", [sys.executable, "client.py", "-h"], 0)

    # 4. Test client missing required arguments (-i, -p)
    run_test("Client Missing Required Arguments (-i, -p)", [sys.executable, "client.py"], 2)

    # 5. Test client graceful DNS resolution failure (socket.gaierror)
    res = run_test("Client Graceful DNS Error Handling", [sys.executable, "client.py", "-i", "nonesuchdomain.invalid", "-p", "5000"], 1)
    assert "Unable to resolve DNS hostname" in res.stdout
    assert "Cisco router DNS configuration" in res.stdout

    print("\n" + "=" * 60)
    print("All CLI tests passed successfully with verbose verification!")
    print("=" * 60)

if __name__ == "__main__":
    test_cli()
