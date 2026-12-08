"""Minimal HTTP CONNECT proxy that pins GitHub hosts to reachable IPs.

System DNS for github.com is polluted on this network (returns 20.x / 57.x
blackholes), while 140.82.112.3 answers correctly over TLS. Git already has
http.proxy=127.0.0.1:7890 configured, so this listens there and only rewrites
the TCP destination for a small host allow-list. TLS is passed through
untouched (SNI/certificates stay github.com), so no MITM and no CA needed.
"""
import select
import socket
import sys
import threading

MAPPING = {
    "github.com": "140.82.112.3",
    "api.github.com": "140.82.112.6",
    "codeload.github.com": "140.82.112.3",
    "objects.githubusercontent.com": "185.199.108.133",
    "raw.githubusercontent.com": "185.199.108.133",
}


def relay(a: socket.socket, b: socket.socket) -> None:
    try:
        while True:
            readable, _, _ = select.select([a, b], [], [], 120)
            if not readable:
                return
            for sock in readable:
                data = sock.recv(65536)
                if not data:
                    return
                (b if sock is a else a).sendall(data)
    except OSError:
        pass
    finally:
        for sock in (a, b):
            try:
                sock.close()
            except OSError:
                pass


def handle(conn: socket.socket) -> None:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            conn.close()
            return
        data += chunk
    line = data.split(b"\r\n", 1)[0].decode("latin-1")
    parts = line.split(" ")
    if len(parts) != 3 or parts[0].upper() != "CONNECT":
        conn.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
        conn.close()
        return
    host, _, port_text = parts[1].rpartition(":")
    port = int(port_text)
    address = MAPPING.get(host, host)
    try:
        upstream = socket.create_connection((address, port), timeout=15)
    except OSError as exc:
        conn.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        conn.close()
        print(f"[proxy] {host}:{port} -> {address} failed: {exc}", flush=True)
        return
    print(f"[proxy] {host}:{port} -> {address}:{port}", flush=True)
    conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
    threading.Thread(target=relay, args=(conn, upstream), daemon=True).start()


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 7890
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(50)
    print(f"[proxy] listening on 127.0.0.1:{port}", flush=True)
    while True:
        client, _ = server.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


if __name__ == "__main__":
    main()
