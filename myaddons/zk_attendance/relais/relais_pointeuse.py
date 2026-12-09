"""Script relais : lit la pointeuse ZKTeco (câble / réseau local)
et envoie les pointages à Odoo (API JSON-2 d'Odoo 20).

Installation sur le PC relais :
    pip install pyzk
    copier relais.ini.exemple en relais.ini et le remplir

Deux façons de le lancer :

1. Mode continu (recommandé) : les pointages arrivent dans Odoo en quelques secondes.
       python3 relais_pointeuse.py --continu
   Le script reste ouvert : la pointeuse le prévient à chaque pointage.
   Toutes les 10 minutes il relit aussi toute la pointeuse, pour rattraper
   un pointage perdu (coupure internet, pointeuse débranchée…).
   À démarrer avec le PC :
       Linux   : service systemd (voir README)
       Windows : Planificateur de tâches → « Au démarrage »
                 action : python.exe C:\\relais\\relais_pointeuse.py --continu

2. Mode ponctuel : une lecture complète puis le script s'arrête.
       python3 relais_pointeuse.py
   À lancer régulièrement (cron / Planificateur de tâches).
"""
import configparser
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from zk import ZK

CONFIG_FILE = Path(__file__).with_name("relais.ini")

# Mode continu
FULL_SYNC_SECONDS = 10 * 60   # relecture complète de la pointeuse
LISTEN_TIMEOUT = 10           # la boucle d'écoute se réveille au moins toutes les 10 s
RETRY_SECONDS = 30            # attente avant de retenter après une erreur


class RelayError(Exception):
    """Erreur d'envoi à Odoo (réseau, clé API refusée…)."""


def log(message):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def load_config():
    if not CONFIG_FILE.exists():
        sys.exit(f"Fichier de configuration introuvable : {CONFIG_FILE}")
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_FILE, encoding="utf-8")
    return cfg


def connect(cfg):
    p = cfg["pointeuse"]
    return ZK(
        p.get("ip"),
        port=p.getint("port", 4370),
        timeout=p.getint("timeout", 15),
        password=p.getint("comm_key", 0),
        ommit_ping=True,
    ).connect()


def as_row(att):
    return [str(att.user_id).strip(), att.timestamp.strftime("%Y-%m-%d %H:%M:%S"), att.punch or 0]


def read_all(conn):
    """Lit tous les pointages en mémoire de la pointeuse."""
    conn.disable_device()  # écran en pause pendant la lecture
    try:
        return [as_row(a) for a in conn.get_attendance()]
    finally:
        conn.enable_device()  # toujours réactiver l'écran


def send_to_odoo(cfg, punches):
    o = cfg["odoo"]
    req = urllib.request.Request(
        f"{o.get('url').rstrip('/')}/json/2/biometric.device/rpc_push_punches",
        data=json.dumps({"ids": [o.getint("device_id")], "punches": punches}).encode(),
        headers={
            "Authorization": f"bearer {o.get('api_key')}",
            "X-Odoo-Database": o.get("database"),
            "Content-Type": "application/json",
            # Cloudflare (devant le site) refuse le User-Agent par défaut de Python (erreur 1010)
            "User-Agent": "RelaisPointeuse/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise RelayError(
            f"Odoo a refusé l'envoi ({e.code}) : {e.read().decode(errors='replace')[:500]}"
        ) from e
    except (urllib.error.URLError, OSError) as e:
        raise RelayError(f"Odoo injoignable : {e}") from e


def full_sync(cfg, conn):
    punches = read_all(conn)
    count = send_to_odoo(cfg, punches)
    log(f"{len(punches)} pointage(s) lu(s), {count} nouveau(x) importé(s).")


def run_once(cfg):
    conn = connect(cfg)
    try:
        full_sync(cfg, conn)
    finally:
        conn.disconnect()


def listen(cfg, conn):
    """Écoute la pointeuse jusqu'à la prochaine relecture complète."""
    deadline = time.monotonic() + FULL_SYNC_SECONDS
    capture = conn.live_capture(new_timeout=LISTEN_TIMEOUT)
    try:
        for att in capture:
            if att is not None:
                row = as_row(att)
                try:
                    count = send_to_odoo(cfg, [row])
                    log(f"Pointage en direct : ID {row[0]} à {row[1]} → {count} importé(s).")
                except RelayError as e:
                    # pas grave : la prochaine relecture complète le rattrapera
                    log(f"{e} (pointage ID {row[0]} à {row[1]} rattrapé plus tard)")
            if time.monotonic() >= deadline:
                conn.end_live_capture = True  # la boucle de pyzk se termine proprement
    finally:
        capture.close()


def run_forever(cfg):
    log("Relais démarré en mode continu.")
    while True:
        conn = None
        try:
            conn = connect(cfg)
            while True:
                full_sync(cfg, conn)
                listen(cfg, conn)
        except KeyboardInterrupt:
            log("Relais arrêté.")
            return
        except Exception as e:  # pointeuse débranchée, Odoo injoignable…
            log(f"Erreur : {e} — nouvel essai dans {RETRY_SECONDS} s.")
        finally:
            if conn:
                try:
                    conn.disconnect()
                except Exception:
                    pass
        time.sleep(RETRY_SECONDS)


if __name__ == "__main__":
    config = load_config()
    if "--continu" in sys.argv[1:]:
        run_forever(config)
    else:
        try:
            run_once(config)
        except RelayError as e:
            sys.exit(str(e))
