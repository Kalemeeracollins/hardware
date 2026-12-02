"""
Single-Command Entry Point for KBHTS Management Information System Prototype.
Run: python run_mis.py [--port 8080] [--no-browser]
"""
import argparse
import threading
import webbrowser
from backend.server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="KBHTS Management Information System (MIS) Prototype")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    url = f"http://{args.host}:{args.port}"
    print("=" * 68)
    print("  KAMPALA BUILDERS HARDWARE & TIMBER SUPPLIES LTD (KBHTS) - MIS")
    print(f"  Running on: {url}")
    print("-" * 68)
    print("  Demo Accounts (Role / Username / Password):")
    print("    * Managing Director : director   / Director@2026")
    print("    * Operations Manager: manager    / Manager@2026")
    print("    * Sales Clerk (POS) : sales      / Sales@2026")
    print("    * Yard Storekeeper  : store      / Store@2026")
    print("    * Contractor Portal : contractor / Client@2026")
    print("=" * 68)
    print("  Press Ctrl+C to stop the server.")

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down KBHTS MIS server...")
        server.shutdown()


if __name__ == "__main__":
    main()
