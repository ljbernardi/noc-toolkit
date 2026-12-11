"""Servidor SSH mínimo para testes: só a troca de chaves (host key configurável), recusa autenticação."""
import socket
import threading

import paramiko


class FakeSSH:
    def __init__(self, key: paramiko.PKey):
        self.key = key
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(20)
        self.port = self.sock.getsockname()[1]
        self._stop = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        t = paramiko.Transport(c)
        t.add_server_key(self.key)
        try:
            t.start_server(server=paramiko.ServerInterface())
            t.accept(2)
        except Exception:  # noqa: BLE001
            pass
        finally:
            t.close()

    def close(self):
        self._stop = True
        self.sock.close()
