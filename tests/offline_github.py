"""Stand in for GitHub without reaching the internet."""

import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

# Replace curl where only the installation matters. Files come from the current folder.
OFFLINE_CURL = """#!/bin/sh
for address do :; done
case $address in
    '{address}' | '{address}.sha256') ;;
    *) exit 64 ;;
esac
file=${{address##*/}}
if [ ! -f "$file" ]; then
    printf 000
    exit 7
fi
if [ "$file" = "${{INSTALL_TEST_SHORT_CHECKSUM:-}}" ]; then
    printf %s "$(cat "$file")"
else
    cat "$file"
fi
printf 200
"""
ASSETS = "release-assets.githubusercontent.com"
CERTIFICATE = f"""[req]
distinguished_name = name
x509_extensions = extensions
prompt = no
[name]
CN = Goblins offline test
[extensions]
subjectAltName = DNS:github.com, DNS:{ASSETS}
basicConstraints = critical, CA:TRUE
extendedKeyUsage = serverAuth
"""


class Handler(BaseHTTPRequestHandler):
    host = "unencrypted"

    def do_CONNECT(self):
        # Act as the proxy for every host so no request can leave this computer.
        self.send_response(200)
        self.end_headers()
        try:
            self.request = self.server.context.wrap_socket(
                self.connection, server_side=True
            )
        except OSError:
            return
        self.setup()
        self.host = self.path.removesuffix(":443")
        self.close_connection = False

    def do_GET(self):
        self.server.requests.append((self.host, self.path))
        name = self.path.rsplit("/", 1)[-1]
        if name in self.server.replies:
            try:
                self.server.replies[name](self)
            except OSError:
                # The installer closed the connection.
                return
        elif self.host == "github.com":
            self.reply(302, headers={"Location": f"https://{ASSETS}/{name}"})
        else:
            self.reply(200, self.server.files[name])

    def reply(self, status, body=b"", *, missing=0, headers=()):
        self.send_response(status)
        for key, value in dict(headers).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body) + missing))
        self.end_headers()
        self.wfile.write(body)

    def finish(self):
        super().finish()
        self.connection.close()

    def log_message(self, *arguments):
        pass


class OfflineGitHub(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, folder, files):
        self.files = files
        self.replies = {}
        self.requests = []
        self.certificate = folder / "certificate.pem"
        key = folder / "key.pem"
        settings = folder / "openssl.cnf"
        settings.write_text(CERTIFICATE, encoding="ascii")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256"]
            + ["-days", "2", "-config", settings, "-keyout", key]
            + ["-out", self.certificate],
            capture_output=True,
            check=True,
            timeout=30,
        )
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(self.certificate, key)
        super().__init__(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server_port}"

    def start(self):
        Thread(target=self.serve_forever, daemon=True).start()

    def stop(self):
        self.shutdown()
        self.server_close()
