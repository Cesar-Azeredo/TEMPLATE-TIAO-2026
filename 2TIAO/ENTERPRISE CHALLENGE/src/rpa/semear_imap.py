"""Carrega os e-mails de data/ambiente_simulado/caixa_entrada na caixa IMAP de teste (GreenMail).

Uso (a partir de src/, com `docker compose -f docker-compose.imap.yml up -d`):
  python -m rpa.semear_imap
"""
import imaplib
import os
import time

from guardapt.paths import SIMULADO


def main():
    imap = imaplib.IMAP4(os.getenv("RPA_IMAP_HOST", "127.0.0.1"), int(os.getenv("RPA_IMAP_PORT", "3143")))
    imap.login(os.getenv("RPA_IMAP_USER", "robo@empresa-ficticia.com.br"), os.getenv("RPA_IMAP_PASSWORD", "robo"))
    n = 0
    for f in sorted((SIMULADO / "caixa_entrada").glob("*.eml")):
        imap.append("INBOX", "", imaplib.Time2Internaldate(time.time()), f.read_bytes())
        n += 1
    imap.logout()
    print(f"{n} e-mails carregados na INBOX de teste")


if __name__ == "__main__":
    main()
