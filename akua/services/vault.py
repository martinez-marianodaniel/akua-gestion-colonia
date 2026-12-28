"""Copias portátiles. Autenticar antes de abrir el ZIP y validar antes de sustituir."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import zipfile

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from akua.migrations import MIGRATIONS, upgrade
from sqlalchemy import create_engine, URL

MAGIC = b"AKUA01"
BLOCK = 1024 * 1024
MEMBER = re.compile(r"akua\.sqlite3|fotos/[0-9]+/(full|mini)\.png|documentos/[0-9]+/[a-f0-9]{32}\.[a-z0-9]{2,5}")


def cipher(password, salt, nonce, tag=None):
    key = Scrypt(salt=salt, length=32, n=65536, r=8, p=1).derive(password.encode())
    return Cipher(algorithms.AES(key), modes.GCM(nonce, tag))


def validate(folder, profile):
    db = folder / "akua.sqlite3"
    if not db.is_file():
        raise ValueError
    with closing(sqlite3.connect(db)) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        revisions=con.execute("SELECT revision FROM schema_migrations ORDER BY revision").fetchall()
        expected=[(v,) for v,_ in MIGRATIONS]
        if (con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or con.execute("PRAGMA foreign_key_check").fetchone()
                or con.execute("SELECT profile FROM installations WHERE id=1").fetchone() != (profile,)
                or revisions not in (expected,expected[:17],expected[:16],expected[:15],expected[:14],expected[:13],expected[:12],expected[:11])):
            raise ValueError
        files = "SELECT person_id,stored_name,byte_size FROM documents"
        if len(revisions)>=18:
            files += " WHERE stored_name IS NOT NULL"
        for pid, name, size in con.execute(files):
            member = f"documentos/{pid}/{name}"
            if not MEMBER.fullmatch(member) or (folder / member).stat().st_size != size:
                raise ValueError
        for (pid,) in con.execute("SELECT id FROM persons WHERE photo_kind='cargada'"):
            for size in ("full.png", "mini.png"):
                if not (folder / "fotos" / str(pid) / size).is_file():
                    raise ValueError
        count=con.execute("SELECT count(*) FROM persons").fetchone()[0]
    if revisions!=expected:
        # Migrar únicamente la extracción verificada. El original sigue intacto.
        engine=create_engine(URL.create("sqlite",database=str(db)))
        try:
            upgrade(engine)
        finally:
            engine.dispose()
        return validate(folder,profile)
    return count


def unpack(source, password, folder, profile):
    with source.open("rb") as src, tempfile.TemporaryFile(dir=folder) as plain:
        if src.read(6) != MAGIC:
            raise ValueError
        salt, nonce = src.read(16), src.read(12)
        length = src.seek(-16, 2) - 34
        dec = cipher(password, salt, nonce, src.read(16)).decryptor()
        src.seek(34)
        while length > 0:
            chunk = src.read(min(length, BLOCK))
            if not chunk:
                raise ValueError
            plain.write(dec.update(chunk))
            length -= len(chunk)
        plain.write(dec.finalize())
        with zipfile.ZipFile(plain) as z:
            for entry in z.infolist():
                if not MEMBER.fullmatch(entry.filename):
                    raise ValueError
                dest = folder / entry.filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(entry) as inp, dest.open("xb") as out:
                    shutil.copyfileobj(inp, out, BLOCK)
    for name in ("documentos", "fotos"):
        (folder / name).mkdir(exist_ok=True)
    return validate(folder, profile)


def same_drive(root, destination):
    return os.name == "nt" and root.drive.lower() == destination.drive.lower()


def backup(root, destination, password, profile):
    if len(password.strip()) < 12 or not destination.is_dir() or destination.is_relative_to(root):
        raise ValueError
    if same_drive(root, destination):
        raise ValueError
    name = datetime.now().strftime("AKUA-%Y%m%d-%H%M%S-") + secrets.token_hex(3) + ".akua"
    target = destination / name
    part = target.with_suffix(".partial")
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp)
        db = stage / "akua.sqlite3"
        with closing(sqlite3.connect(root / db.name)) as origin, closing(sqlite3.connect(db)) as copy:
            origin.backup(copy)
        salt, nonce = os.urandom(16), os.urandom(12)
        enc = cipher(password, salt, nonce).encryptor()
        try:
            with tempfile.TemporaryFile(dir=stage) as stream, part.open("xb") as out:
                with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
                    z.write(db, db.name)
                    for sub in ("fotos", "documentos"):
                        for path in (root / sub).rglob("*"):
                            key = path.relative_to(root).as_posix()
                            if MEMBER.fullmatch(key) and path.resolve() == path:
                                z.write(path, key)
                stream.seek(0)
                out.write(MAGIC + salt + nonce)
                while chunk := stream.read(BLOCK):
                    out.write(enc.update(chunk))
                out.write(enc.finalize() + enc.tag)
                out.flush()
                os.fsync(out.fileno())
            db.unlink()
            unpack(part, password, stage, profile)
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
    return target


def restore(root, stage):
    # La carpeta previa se conserva completa, incluso si se interrumpe el cambio.
    previous = root.with_name(root.name + "-anterior-" + secrets.token_hex(5))
    for name in ("access.key", "local.key", "forms.url", "forms.url.legacy",
                 *(p.name for p in root.glob("forms-*.json"))):
        if (root / name).is_file():
            shutil.copy2(root / name, stage / name)
    marker = root.with_name(root.name + ".restore")
    marker.write_text(previous.name, encoding="utf8")
    root.rename(previous)
    try:
        stage.rename(root)
    except Exception:
        previous.rename(root)
        raise
    marker.unlink(missing_ok=True)
    return previous


def recover(root):
    marker = root.with_name(root.name + ".restore")
    if marker.exists():
        if not root.exists():
            previous = root.with_name(marker.read_text(encoding="utf8"))
            if not previous.name.startswith(root.name + "-anterior-"):
                raise ValueError
            previous.rename(root)
        marker.unlink()
