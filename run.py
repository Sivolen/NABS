import os

from app import app

# Start flask app
if __name__ == "__main__":
    # Local development only. Opt into the debugger explicitly.
    #   FLASK_DEBUG=1 python run.py
    debug_enabled = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = "0.0.0.0" if debug_enabled else "127.0.0.1"
    app.run(debug=debug_enabled, host=host)
