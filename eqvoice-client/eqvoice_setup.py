"""PyInstaller entry point for EqVoice-Setup.exe: the installer (a windowed program). The program it installs is eqvoice_gui.py."""
import sys

from eqvoice_client.logbuf import setup_logging
from eqvoice_client.setup_app import run_setup

if __name__ == "__main__":
    setup_logging("INFO", console=False)
    sys.exit(run_setup(sys.argv[1:]))
