"""Operator-only recovery of an existing username account's PIN."""
import argparse
import asyncio
import getpass
import re
import sqlite3
import sys
from contextlib import closing

from . import auth, config


async def reset_pin(username: str, pin: str) -> bool:
    username = re.sub(r"\s+", " ", username.strip())
    if not auth.USERNAME_RE.fullmatch(username):
        raise ValueError("Geçerli bir kullanıcı adı girin.")
    if not re.fullmatch(r"[0-9]{4,8}", pin):
        raise ValueError("PIN 4–8 rakamdan oluşmalı.")
    digest = await auth._hash_pin(pin)
    # mode=rw prevents a failed operator invocation from creating a database.
    uri = config.DB_PATH.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as conn, conn:
        change = conn.execute("UPDATE users SET pin_hash=? WHERE email=?",
                              (digest, auth.login_ident(username)))
        return change.rowcount == 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Var olan kullanıcı adı hesabının PIN'ini yenile.")
    parser.add_argument("username", help="Profil adı değil, girişte kullanılan kullanıcı adı")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.exit(2, "Etkileşimli bir terminal gerekir. PIN'i komut satırına yazmayın.\n")
    print(f"Giriş hesabı: {args.username!r}. Yalnızca hesap sahibini doğruladıysanız devam edin.")
    if input("Onaylamak için EVET yazın: ") != "EVET":
        parser.exit(1, "İptal edildi.\n")
    try:
        pin = getpass.getpass("Yeni PIN: ")
        if pin != getpass.getpass("Yeni PIN tekrar: "):
            parser.exit(2, "PIN'ler aynı değil; hiçbir değişiklik yapılmadı.\n")
        if not asyncio.run(reset_pin(args.username, pin)):
            parser.exit(1, "Bu giriş adı bulunamadı; hiçbir değişiklik yapılmadı.\n")
    except (ValueError, sqlite3.Error) as exc:
        parser.exit(2, f"PIN yenilenemedi: {exc}\n")
    print("PIN yenilendi. Profil ve puanlar korundu. Açık oturumlar değiştirilmedi.")


if __name__ == "__main__":
    main()
