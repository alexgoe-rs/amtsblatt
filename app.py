import base64
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import cgi


def load_dotenv(path: Path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_dotenv(Path(__file__).resolve().parent / ".env")

HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8080"))
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "")
N8N_API_KEY = os.getenv("N8N_API_KEY", "")
MAX_UPLOAD_SIZE = int(os.getenv("MAX_UPLOAD_SIZE", str(25 * 1024 * 1024)))

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
REPORT_DIR = BASE_DIR / "reports"
INDEX_FILE = BASE_DIR / "index.html"
STYLE_FILE = BASE_DIR / "styles.css"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)

REPORT_MAP = {}


def build_multipart_form(file_name: str, file_bytes: bytes):
    boundary = f"----amtsblatt-{secrets.token_hex(8)}"
    head = (
        f"--{boundary}\r\n"
        f"Content-Disposition: form-data; name=\"file\"; filename=\"{file_name}\"\r\n"
        "Content-Type: application/pdf\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return boundary, head + file_bytes + tail


def fetch_report_to_disk(report_url: str, report_path: Path):
    with urllib.request.urlopen(report_url, timeout=120) as response:
        data = response.read()
    report_path.write_bytes(data)


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send_json(self, payload, status=HTTPStatus.OK):
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_file(self, path: Path, content_type: str):
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND, "Datei nicht gefunden")
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            return self._send_file(INDEX_FILE, "text/html; charset=utf-8")
        if parsed.path == "/styles.css":
            return self._send_file(STYLE_FILE, "text/css; charset=utf-8")
        if parsed.path.startswith("/download/"):
            token = parsed.path.split("/download/")[-1].strip()
            report_path = REPORT_MAP.get(token)
            if not report_path:
                return self.send_error(HTTPStatus.NOT_FOUND, "Unbekannter Download-Link")
            file_path = Path(report_path)
            if not file_path.exists():
                return self.send_error(HTTPStatus.NOT_FOUND, "Bericht nicht mehr vorhanden")
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{file_path.name}"')
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self):
        if self.path != "/api/upload":
            return self.send_error(HTTPStatus.NOT_FOUND, "Not found")

        if not N8N_WEBHOOK_URL:
            return self._send_json(
                {"error": "N8N_WEBHOOK_URL ist nicht gesetzt."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length > MAX_UPLOAD_SIZE:
            return self._send_json(
                {"error": f"Datei ist zu groß (max. {MAX_UPLOAD_SIZE // 1024 // 1024} MB)."},
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )

        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            },
        )
        file_item = form["pdf"] if "pdf" in form else None
        if not file_item or not getattr(file_item, "filename", ""):
            return self._send_json({"error": "Bitte eine PDF-Datei auswählen."}, status=HTTPStatus.BAD_REQUEST)

        file_name = os.path.basename(file_item.filename)
        file_bytes = file_item.file.read()
        if not file_name.lower().endswith(".pdf"):
            return self._send_json({"error": "Nur PDF-Dateien sind erlaubt."}, status=HTTPStatus.BAD_REQUEST)

        upload_name = f"{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}-{file_name}"
        upload_path = UPLOAD_DIR / upload_name
        upload_path.write_bytes(file_bytes)

        try:
            boundary, body = build_multipart_form(file_name, file_bytes)
            headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
            if N8N_API_KEY:
                headers["X-API-Key"] = N8N_API_KEY

            req = urllib.request.Request(N8N_WEBHOOK_URL, method="POST", data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=180) as response:
                raw = response.read().decode("utf-8")
                payload = json.loads(raw) if raw else {}

            report_token = secrets.token_urlsafe(16)
            report_name = payload.get("reportFilename") or f"bericht-{report_token[:8]}.pdf"
            report_path = REPORT_DIR / report_name

            if payload.get("reportBase64"):
                report_path.write_bytes(base64.b64decode(payload["reportBase64"]))
            elif payload.get("reportUrl"):
                fetch_report_to_disk(payload["reportUrl"], report_path)
            else:
                return self._send_json(
                    {"error": "n8n-Antwort enthält weder reportBase64 noch reportUrl."},
                    status=HTTPStatus.BAD_GATEWAY,
                )

            REPORT_MAP[report_token] = str(report_path)
            return self._send_json(
                {
                    "message": "Bericht wurde erstellt.",
                    "downloadUrl": f"/download/{report_token}",
                    "reportName": report_name,
                },
                status=HTTPStatus.OK,
            )

        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="ignore")
            return self._send_json(
                {"error": f"n8n lieferte HTTP {err.code}", "detail": detail[:500]},
                status=HTTPStatus.BAD_GATEWAY,
            )
        except Exception as err:
            return self._send_json(
                {"error": "Verarbeitung fehlgeschlagen", "detail": str(err)},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"Server läuft auf http://{HOST}:{PORT}")
    server.serve_forever()
