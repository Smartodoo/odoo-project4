"""Réception des envois des pointeuses ZKTeco en mode « Configuration serveur cloud » (ADMS).

La pointeuse appelle d'elle-même :
  GET  /iclock/cdata?SN=…&options=all     au démarrage : on lui répond ses réglages
  POST /iclock/cdata?SN=…&table=ATTLOG    les pointages, une ligne par pointage
  GET  /iclock/getrequest?SN=…            « as-tu une commande pour moi ? » -> OK (aucune)
  POST /iclock/devicecmd?SN=…             résultat d'une commande -> OK
Seules les pointeuses dont le N° de série est enregistré dans Odoo sont acceptées.
"""
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


def _text(body, status=200):
    return request.make_response(
        body, status=status, headers=[("Content-Type", "text/plain; charset=utf-8")]
    )


def _raw_body():
    """Corps brut de la requête.

    Si la pointeuse annonce un corps « formulaire », Odoo l'a déjà lu comme formulaire :
    on le reconstitue à partir des champs.
    """
    httprequest = request.httprequest
    data = httprequest.get_data(as_text=True)
    if not data and httprequest.form:
        data = "&".join(
            f"{key}={value}" if value else key
            for key, values in httprequest.form.lists()
            for value in values
        )
    return data


class ZkAdmsController(http.Controller):

    @http.route(["/iclock/cdata", "/iclock/cdata.aspx"], type="http", auth="public",
                methods=["GET", "POST"], csrf=False, save_session=False)
    def adms_cdata(self, **params):
        device = request.env["biometric.device"].sudo()._adms_find(params.get("SN"))
        if not device:
            return _text("UNKNOWN DEVICE", status=403)
        if request.httprequest.method == "GET":
            return _text(device._adms_handshake())
        table = (params.get("table") or "").upper()
        body = _raw_body()
        if table == "ATTLOG":
            try:
                lines, new = device._adms_receive_attlog(body, params.get("Stamp"))
            except Exception:
                _logger.exception("ADMS : erreur à l'import des pointages de %s", device.name)
                # pas de « OK » : la pointeuse renverra ce lot plus tard
                return _text("ERROR", status=500)
            _logger.info("ADMS %s : %s pointage(s) reçu(s), %s nouveau(x).", device.name, lines, new)
            return _text(f"OK: {lines}")
        # OPERLOG, USERINFO, ATTPHOTO… : accusé de réception, rien à importer
        return _text(f"OK: {len(body.splitlines())}")

    @http.route(["/iclock/getrequest", "/iclock/getrequest.aspx"], type="http", auth="public",
                methods=["GET"], csrf=False, save_session=False)
    def adms_getrequest(self, **params):
        device = request.env["biometric.device"].sudo()._adms_find(params.get("SN"))
        if not device:
            return _text("UNKNOWN DEVICE", status=403)
        return _text("OK")

    @http.route(["/iclock/devicecmd", "/iclock/devicecmd.aspx"], type="http", auth="public",
                methods=["POST"], csrf=False, save_session=False)
    def adms_devicecmd(self, **params):
        device = request.env["biometric.device"].sudo()._adms_find(params.get("SN"))
        if not device:
            return _text("UNKNOWN DEVICE", status=403)
        return _text("OK")
