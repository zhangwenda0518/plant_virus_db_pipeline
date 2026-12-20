from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

root = Path(__file__).resolve().parents[3]


class Preview(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = unquote(urlsplit(path).path).lstrip("/")
        base = root / "src/web/site"
        if path.startswith("data/virus_pages/"):
            base = root / "data/site/virus_pages"
            path = path[len("data/virus_pages/") :]
        elif not path.startswith(("viruspage/", "lib/", "i18n.js", "favicon.svg")):
            return str(root / "_not_served_")
        p = (base / path).resolve()
        return str(p if p.is_relative_to(base.resolve()) else root / "_not_served_")

    def list_directory(self, path):
        return self.send_error(404)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8776), Preview).serve_forever()
