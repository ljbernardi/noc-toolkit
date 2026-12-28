"""Regravação atômica (core/atomicwrite.py): leitor nunca vê parte do arquivo, e os acessos continuam os mesmos."""
import errno
import os
import struct
import threading
import time

import pytest

from noc_toolkit.core import atomicwrite as A


def test_reader_never_sees_a_partial_file(tmp_path):
    """Leitores em paralelo com gravações pelo mesmo caminho do painel: sempre YAML inteiro."""
    from noc_toolkit.core.yamledit import edit_inventory
    p = tmp_path / "devices.yaml"
    p.write_text("devices:\n" + "".join(f"  - name: d{i}\n" for i in range(3000)) + "fim: 1\n")
    bad, reads, stop = [], [], threading.Event()

    def read():
        while not stop.is_set():
            t = p.read_text()
            reads.append(1)
            if not t.endswith("fim: 1\n"):
                bad.append(len(t))
    ts = [threading.Thread(target=read) for _ in range(2)]
    for t in ts:
        t.start()
    for i in range(4):
        edit_inventory(p, lambda d, i=i: d["devices"].insert(0, {"name": f"n{i}"}), backup=False)
    stop.set()
    for t in ts:
        t.join(10)
    assert reads and not bad


def test_open_reader_keeps_the_old_content(tmp_path):
    p = tmp_path / "settings.yaml"
    p.write_text("a: 1\n")
    with p.open() as fh:
        assert A.rewrite(p, "b: 2\n") is True
        assert fh.read() == "a: 1\n"
    assert p.read_text() == "b: 2\n" and os.listdir(tmp_path) == ["settings.yaml"]


def test_keeps_mode_and_symlink(tmp_path):
    real = tmp_path / "real.yaml"
    real.write_text("a")
    real.chmod(0o640)
    link = tmp_path / "settings.yaml"
    link.symlink_to(real)
    A.rewrite(link, "b")
    assert link.is_symlink() and real.read_text() == "b" and real.stat().st_mode & 0o777 == 0o640


@pytest.mark.skipif(not hasattr(os, "setxattr"), reason="xattr")
def test_keeps_acl(tmp_path):
    p = tmp_path / "settings.yaml"
    p.write_text("a")
    none = 0xFFFFFFFF
    acl = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in (
        (0x01, 6, none), (0x02, 4, 33), (0x04, 4, none), (0x10, 4, none), (0x20, 0, none)))      # user:33:r--
    try:
        os.setxattr(p, A._ACL, acl)
    except OSError:
        pytest.skip("sistema de arquivos sem ACL")
    assert A.rewrite(p, "b") is True
    assert os.getxattr(p, A._ACL) == acl and p.read_text() == "b"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="root")
def test_keeps_owner(tmp_path):
    p = tmp_path / "settings.yaml"
    p.write_text("a")
    os.chown(p, 1234, 1235)
    A.rewrite(p, "b")
    assert (p.stat().st_uid, p.stat().st_gid) == (1234, 1235)


def test_falls_back_when_access_cannot_be_kept(tmp_path, monkeypatch):
    p = tmp_path / "settings.yaml"
    p.write_text("conteudo antigo")
    ino = p.stat().st_ino

    def denied(*a):
        raise PermissionError(errno.EPERM, "chown")
    monkeypatch.setattr(A, "_copy_access", denied)
    assert A.rewrite(p, "novo") is False
    assert p.read_text() == "novo" and p.stat().st_ino == ino and os.listdir(tmp_path) == ["settings.yaml"]


def test_full_disk_keeps_the_current_file(tmp_path, monkeypatch):
    p = tmp_path / "settings.yaml"
    p.write_text("antigo")

    def full(*a):
        raise OSError(errno.ENOSPC, "disco cheio")
    monkeypatch.setattr(A.os, "fsync", full)
    with pytest.raises(OSError):
        A.rewrite(p, "novo")
    assert p.read_text() == "antigo" and os.listdir(tmp_path) == ["settings.yaml"]
