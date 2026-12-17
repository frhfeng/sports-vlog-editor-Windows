"""Sports Vlog Studio launcher."""
import os
import sys

if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    if base not in sys.path:
        sys.path.insert(0, base)
    from slv.gui import run_app
    sys.exit(run_app(sys.argv))
