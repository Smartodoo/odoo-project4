"""Script relais : lit la pointeuse ZKTeco (câble / réseau local)
et envoie les pointages à Odoo (API JSON-2 d'Odoo 20).

Installation sur le PC relais :
    pip install pyzk
    copier relais.ini.exemple en relais.ini et le remplir
À lancer toutes les 10 minutes :
    Linux   : crontab -e  →  */10 * * * * python3 /chemin/relais_pointeuse.py
    Windows : Planificateur de tâches → répéter toutes les 10 minutes
              action : python.exe C:\\relais\\relais_pointeuse.py
"""
import configparser
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from zk import ZK

CONFIG_FILE = Path(__file__).with_name("relais.ini")


def load_config():
    if not CONFIG_FILE.exists():
        sys.exit(f"Fichier de configuration introuvable : {CONFIG_FILE}")
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_FILE, encoding="utf-8")
    return cfg


def read_device(cfg):
    """Lit tous les pointages en mémoire de la pointeuse."""
    p = cfg["pointeuse"]
    conn = None
    try:
        conn = ZK(
            p.get("ip"),
            port=p.getint("port", 4370),
            timeout=p.getint("timeout", 15),
            password=p.getint("comm_key", 0),
            ommit_ping=True,
        ).connect()
        conn.disable_device()  # écran en pause pendant la lecture
        return [
            [str(a.user_id).strip(), a.timestamp.strftime("%Y-%m-%d %H:%M:%S"), a.punch or 0]
            for a in conn.get_attendance()
        ]
    finally:
        if conn:
            try:
                conn.enable_device()  # toujours réactiver l'écran
            finally:
                conn.disconnect()


def send_to_odoo(cfg, punches):
    o = cfg["odoo"]
    req = urllib.request.Request(
        f"{o.get('url').rstrip('/')}/json/2/biometric.device/rpc_push_punches",
        data=json.dumps({"ids": [o.getint("device_id")], "punches": punches}).encode(),
        headers={
            "Authorization": f"bearer {o.get('api_key')}",
            "X-Odoo-Database": o.get("database"),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        sys.exit(f"Odoo a refusé l'envoi ({e.code}) : {e.read().decode(errors='replace')[:500]}")


if __name__ == "__main__":
    config = load_config()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    punches = read_device(config)
    count = send_to_odoo(config, punches)
    print(f"[{now}] {len(punches)} pointage(s) lu(s), {count} nouveau(x) importé(s).")
