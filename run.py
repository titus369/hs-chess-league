from app import create_app

app = create_app()

if __name__ == "__main__":
    # Debug mode (auto-reload and the in-browser debugger) is off unless
    # FLASK_DEBUG=1 is set in .env. Use it only on your own computer.
    app.run()
