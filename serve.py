import os
from waitress import serve
from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 5000))
    threads = int(os.environ.get("THREADS", 8))
    print(f"Serving production WSGI (Waitress) on http://{host}:{port} (threads={threads})")
    serve(app, host=host, port=port, threads=threads)
