import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.addons.base.models.res_partner import _tz_get
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

try:
    from zk import ZK
except ImportError:  # pyzk absent : external_dependencies bloque l'installation
    ZK = None


class BiometricDevice(models.Model):
    _name = "biometric.device"
    _description = "Pointeuse biométrique"

    name = fields.Char("Nom", required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", "Société", required=True, default=lambda self: self.env.company
    )
    sync_method = fields.Selection(
        [
            ("relay", "Script relais (un PC du site envoie les pointages)"),
            ("direct", "Odoo lit la pointeuse (même réseau)"),
            ("adms", "La pointeuse envoie à Odoo (Configuration serveur cloud)"),
        ],
        "Méthode de synchronisation", default="relay", required=True,
        help="Script relais : Odoo est hébergé et ne peut pas joindre la pointeuse ; "
        "un PC branché sur la pointeuse envoie les pointages.\n"
        "Odoo lit la pointeuse : Odoo tourne sur le même réseau que la pointeuse ; "
        "l'action planifiée la lit toutes les 10 minutes.\n"
        "Configuration serveur cloud : la pointeuse envoie elle-même chaque pointage "
        "à Odoo par Internet (menu « Configuration serveur cloud » / ADMS), sans PC.",
    )
    # --- Connexion ---
    ip_address = fields.Char("Adresse IP")
    serial_number = fields.Char(
        "N° de série", copy=False,
        help="Numéro de série de la pointeuse (Menu > Info système). "
        "En mode « Configuration serveur cloud », Odoo n'accepte que les envois "
        "d'une pointeuse dont le numéro de série est enregistré ici.",
    )
    adms_attlog_stamp = fields.Char(
        "Repère du dernier envoi", copy=False,
        help="Repère renvoyé à la pointeuse quand elle redémarre, pour qu'elle reprenne "
        "après le dernier envoi reçu. Vider ce champ pour qu'elle renvoie tous ses pointages.",
    )
    adms_server_host = fields.Char(
        "Adresse du serveur (à saisir sur la pointeuse)", compute="_compute_adms_server",
        help="Paramètre système zk_attendance.adms_server_host.",
    )
    adms_server_port = fields.Char(
        "Port du serveur (à saisir sur la pointeuse)", compute="_compute_adms_server",
        help="Paramètre système zk_attendance.adms_server_port.",
    )
    adms_unknown_sn = fields.Char(
        "Pointeuse inconnue", compute="_compute_adms_unknown_sn",
        help="Dernière pointeuse qui a contacté Odoo avec un numéro de série non enregistré.",
    )
    port = fields.Integer("Port", default=4370, required=True)
    comm_key = fields.Integer(
        "Clé de communication", default=0,
        help="Comm Key réglée sur la pointeuse (0 par défaut).",
    )
    timeout = fields.Integer("Délai d'attente (s)", default=15)
    force_udp = fields.Boolean("Forcer UDP", help="À cocher pour certains anciens modèles.")
    # --- Règles d'import ---
    timezone = fields.Selection(
        _tz_get, "Fuseau horaire de la pointeuse", required=True,
        default=lambda self: self.env.user.tz or "UTC",
    )
    pairing_mode = fields.Selection(
        [("auto", "Alterner entrée / sortie"), ("device", "Suivre la touche de la pointeuse")],
        "Entrée ou sortie", default="auto", required=True,
    )
    import_from = fields.Date(
        "Importer à partir du", default=fields.Date.context_today, required=True,
        help="Les pointages plus anciens restent dans la pointeuse mais ne sont pas importés.",
    )
    min_gap_minutes = fields.Integer("Ignorer les doubles pointages (min)", default=2)
    max_shift_hours = fields.Integer("Durée max. d'une présence (h)", default=16)
    # --- Suivi ---
    last_sync = fields.Datetime("Dernière synchronisation", readonly=True)
    last_punch_time = fields.Datetime("Dernier pointage importé", readonly=True)
    last_error = fields.Text("Dernière erreur", readonly=True)
    punch_ids = fields.One2many("biometric.punch", "device_id", "Pointages")
    punch_count = fields.Integer(compute="_compute_punch_count")

    _serial_number_uniq = models.Constraint(
        "unique (serial_number)",
        "Ce numéro de série est déjà attribué à une autre pointeuse.",
    )

    @api.constrains("sync_method", "ip_address", "serial_number")
    def _check_connection_fields(self):
        for device in self:
            if device.sync_method == "adms" and not device.serial_number:
                raise UserError(_("Indiquez le numéro de série de la pointeuse."))
            if device.sync_method != "adms" and not device.ip_address:
                raise UserError(_("Indiquez l'adresse IP de la pointeuse."))

    def _compute_adms_server(self):
        params = self.env["ir.config_parameter"].sudo()
        host = params.get_str("zk_attendance.adms_server_host") or _("à demander à l'administrateur")
        port = params.get_str("zk_attendance.adms_server_port") or "80"
        for device in self:
            device.adms_server_host = host
            device.adms_server_port = port

    def _compute_adms_unknown_sn(self):
        value = self.env["ir.config_parameter"].sudo().get_str("zk_attendance.adms_unknown_sn")
        for device in self:
            device.adms_unknown_sn = value if device.sync_method == "adms" else False

    def _compute_punch_count(self):
        groups = self.env["biometric.punch"]._read_group(
            [("device_id", "in", self.ids)], ["device_id"], ["__count"]
        )
        counts = {device.id: count for device, count in groups}
        for device in self:
            device.punch_count = counts.get(device.id, 0)

    # ------------------------------------------------------------------
    # Connexion à l'appareil
    # ------------------------------------------------------------------
    def _zk(self):
        self.ensure_one()
        if ZK is None:
            raise UserError(_("La librairie Python pyzk n'est pas installée sur le serveur."))
        return ZK(
            self.ip_address,
            port=self.port,
            timeout=self.timeout,
            password=self.comm_key,
            force_udp=self.force_udp,
            ommit_ping=True,  # le serveur n'a pas toujours la commande ping
        )

    def _fetch_raw_punches(self):
        """Lit tous les pointages en mémoire.

        Renvoie [(user_id, datetime locale naïve, code touche), ...]
        """
        self.ensure_one()
        conn = None
        try:
            conn = self._zk().connect()
            conn.disable_device()  # écran en pause pendant la lecture
            records = conn.get_attendance()
            return [(str(r.user_id).strip(), r.timestamp, r.punch) for r in records]
        finally:
            if conn:
                try:
                    conn.enable_device()  # toujours réactiver, même après une erreur
                finally:
                    conn.disconnect()

    def _notify(self, title, message, kind="success"):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": title,
                "message": message,
                "type": kind,
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    # ------------------------------------------------------------------
    # Boutons
    # ------------------------------------------------------------------
    def action_test_connection(self):
        self.ensure_one()
        conn = None
        try:
            conn = self._zk().connect()
            serial = conn.get_serialnumber()
            users = len(conn.get_users())
        except UserError:
            raise
        except Exception as e:
            raise UserError(
                _("Connexion impossible à %(name)s : %(error)s", name=self.name, error=e)
            ) from e
        finally:
            if conn:
                conn.disconnect()
        return self._notify(
            _("Connexion réussie"),
            _("N° de série %(serial)s, %(count)s utilisateur(s).", serial=serial, count=users),
        )

    def action_sync_now(self):
        total = 0
        for device in self:
            try:
                total += device._sync()
            except UserError:
                raise
            except Exception as e:
                raise UserError(
                    _("Synchronisation impossible avec %(name)s : %(error)s",
                      name=device.name, error=e)
                ) from e
        return self._notify(
            _("Synchronisation terminée"),
            _("%s nouveau(x) pointage(s) importé(s).", total),
        )

    def action_view_punches(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Pointages"),
            "res_model": "biometric.punch",
            "view_mode": "list,form",
            "domain": [("device_id", "=", self.id)],
            "context": {"default_device_id": self.id},
        }

    # ------------------------------------------------------------------
    # Synchronisation
    # ------------------------------------------------------------------
    @api.model
    def _cron_sync_all(self):
        """Action planifiée : lit les pointeuses en mode « direct ».

        Une pointeuse en panne ne bloque pas les autres.
        """
        for device in self.search([("sync_method", "=", "direct")]):
            try:
                with self.env.cr.savepoint():
                    device._sync()
            except Exception as e:
                _logger.warning("Pointeuse %s : synchronisation impossible (%s)", device.name, e)
                device.last_error = str(e)

    def _sync(self):
        self.ensure_one()
        raw = self._fetch_raw_punches()
        count = self._import_raw(raw)
        self.write({"last_sync": fields.Datetime.now(), "last_error": False})
        return count

    def _local_to_utc(self, local_dt):
        """La pointeuse donne l'heure locale ; Odoo stocke tout en UTC."""
        tz = pytz.timezone(self.timezone or "UTC")
        return tz.localize(local_dt, is_dst=False).astimezone(pytz.utc).replace(tzinfo=None)

    def _import_raw(self, raw):
        """Crée les pointages encore inconnus puis les transforme en présences."""
        self.ensure_one()
        Punch = self.env["biometric.punch"]
        start = self._local_to_utc(datetime.combine(self.import_from, time.min))
        if self.last_punch_time:
            # on relit seulement la dernière journée déjà importée
            start = max(start, self.last_punch_time - timedelta(days=1))
        known = {
            (p.device_user_id, p.timestamp)
            for p in Punch.search([("device_id", "=", self.id), ("timestamp", ">=", start)])
        }
        vals_list = []
        for user_id, local_dt, punch_code in raw:
            ts = self._local_to_utc(local_dt)
            if ts < start or (user_id, ts) in known:
                continue
            known.add((user_id, ts))
            vals_list.append({
                "device_id": self.id,
                "device_user_id": user_id,
                "timestamp": ts,
                "punch_code": punch_code or 0,
            })
        punches = Punch.create(vals_list)
        if punches:
            newest = max(punches.mapped("timestamp"))
            if not self.last_punch_time or newest > self.last_punch_time:
                self.last_punch_time = newest
        # les nouveaux + ceux restés « à traiter » d'une synchro précédente
        (punches | Punch.search([("device_id", "=", self.id), ("state", "=", "new")]))._process()
        return len(punches)

    def rpc_push_punches(self, punches):
        """Point d'entrée du script relais (API JSON-2 d'Odoo 20).

        punches : [["101", "2026-12-05 08:02:11", 0], ...] en heure locale de la pointeuse.
        Renvoie le nombre de nouveaux pointages importés.
        """
        self.ensure_one()
        raw = [
            (str(user_id).strip(), fields.Datetime.to_datetime(when), int(code or 0))
            for user_id, when, code in punches
        ]
        count = self._import_raw(raw)
        self.write({"last_sync": fields.Datetime.now(), "last_error": False})
        return count

    # ------------------------------------------------------------------
    # Configuration serveur cloud (protocole ADMS de ZKTeco)
    # ------------------------------------------------------------------
    @api.model
    def _adms_find(self, serial):
        """Pointeuse active en mode ADMS ayant ce numéro de série, sinon note l'inconnue."""
        serial = (serial or "").strip()
        device = serial and self.sudo().search(
            [("sync_method", "=", "adms"), ("serial_number", "=", serial)], limit=1
        )
        if not device:
            _logger.warning("ADMS : pointeuse inconnue (N° de série %r) refusée.", serial)
            if serial:
                self.env["ir.config_parameter"].sudo().set_str(
                    "zk_attendance.adms_unknown_sn",
                    f"{serial} ({fields.Datetime.now():%d/%m/%Y %H:%M} UTC)",
                )
        return device or self.browse()

    def _adms_utc_offset_hours(self):
        self.ensure_one()
        offset = pytz.timezone(self.timezone or "UTC").utcoffset(datetime.now())
        return int(offset.total_seconds() // 3600)

    def _adms_handshake(self):
        """Réponse au démarrage de la pointeuse : ce qu'elle doit envoyer et quand."""
        self.ensure_one()
        self.write({"last_sync": fields.Datetime.now(), "last_error": False})
        return "\n".join([
            f"GET OPTION FROM: {self.serial_number}",
            f"ATTLOGStamp={self.adms_attlog_stamp or 'None'}",
            "OPERLOGStamp=9999",
            "ATTPHOTOStamp=None",
            "ErrorDelay=30",
            "Delay=10",
            "TransTimes=00:00;14:05",
            "TransInterval=1",
            "TransFlag=TransData AttLog",
            f"TimeZone={self._adms_utc_offset_hours()}",
            "Realtime=1",
            "Encrypt=None",
            "",
        ])

    @api.model
    def _adms_parse_attlog(self, body):
        """Lignes « ID<TAB>AAAA-MM-JJ HH:MM:SS<TAB>code<TAB>… » -> [(id, datetime, code)]."""
        raw = []
        for line in (body or "").splitlines():
            parts = line.strip().split("\t")
            if len(parts) < 2 or not parts[0].strip():
                continue
            try:
                when = datetime.strptime(parts[1].strip(), "%Y-%m-%d %H:%M:%S")
                code = int(parts[2]) if len(parts) > 2 and parts[2].strip() else 0
            except ValueError:
                _logger.warning("ADMS : ligne de pointage illisible ignorée : %r", line)
                continue
            raw.append((parts[0].strip(), when, code))
        return raw

    def _adms_receive_attlog(self, body, stamp=None):
        self.ensure_one()
        raw = self._adms_parse_attlog(body)
        count = self._import_raw(raw)
        vals = {"last_sync": fields.Datetime.now(), "last_error": False}
        if stamp:
            vals["adms_attlog_stamp"] = stamp
        self.write(vals)
        return len(raw), count
