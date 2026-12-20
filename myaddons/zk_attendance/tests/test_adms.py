from datetime import date, datetime

from odoo.tests import HttpCase, tagged

SN = "TESTSN0001"


@tagged("post_install", "-at_install")
class TestAdms(HttpCase):
    """La pointeuse envoie elle-même ses pointages (« Configuration serveur cloud » / ADMS)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.device = cls.env["biometric.device"].create({
            "name": "K50 Pro test ADMS",
            "sync_method": "adms",
            "serial_number": SN,
            "timezone": "Africa/Algiers",
            "pairing_mode": "auto",
            "import_from": date(2026, 1, 1),
        })
        cls.employee = cls.env["hr.employee"].create({
            "name": "Employé ADMS", "device_user_id": "777",
        })

    def _get(self, path):
        return self.url_open(path, timeout=30)

    def _post(self, path, body):
        return self.url_open(
            path, data=body.encode(), timeout=30,
            headers={"Content-Type": "text/plain"},
        )

    def test_handshake_known_device(self):
        resp = self._get(f"/iclock/cdata?SN={SN}&options=all&pushver=2.4.1")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(f"GET OPTION FROM: {SN}", resp.text)
        self.assertIn("ATTLOGStamp=", resp.text)
        self.assertIn("Realtime=1", resp.text)
        self.assertIn("TimeZone=1", resp.text)  # Africa/Algiers = UTC+1
        self.device.invalidate_recordset()
        self.assertTrue(self.device.last_sync, "le contact doit être visible sur la fiche")

    def test_unknown_device_is_rejected_and_remembered(self):
        resp = self._get("/iclock/cdata?SN=INCONNU999&options=all")
        self.assertNotEqual(resp.status_code, 200)
        param = self.env["ir.config_parameter"].sudo().get_str("zk_attendance.adms_unknown_sn")
        self.assertIn("INCONNU999", param or "")
        resp = self._post("/iclock/cdata?SN=INCONNU999&table=ATTLOG&Stamp=1",
                          "777\t2026-12-20 08:00:00\t0\t1\t0\t0\t0\n")
        self.assertNotEqual(resp.status_code, 200)
        self.assertFalse(self.env["biometric.punch"].search([("device_user_id", "=", "777")]))

    def test_attlog_creates_attendance(self):
        body = (
            "777\t2026-12-20 08:00:00\t0\t1\t0\t0\t0\n"
            "777\t2026-12-20 17:30:00\t1\t1\t0\t0\t0\n"
        )
        resp = self._post(f"/iclock/cdata?SN={SN}&table=ATTLOG&Stamp=9999", body)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.text.startswith("OK"))
        punches = self.env["biometric.punch"].search([("device_id", "=", self.device.id)])
        self.assertEqual(len(punches), 2)
        att = self.env["hr.attendance"].search([("employee_id", "=", self.employee.id)])
        self.assertEqual(len(att), 1)
        # heure locale Alger (UTC+1) -> UTC en base
        self.assertEqual(att.check_in, datetime(2026, 12, 20, 7, 0, 0))
        self.assertEqual(att.check_out, datetime(2026, 12, 20, 16, 30, 0))
        self.device.invalidate_recordset()
        self.assertEqual(self.device.adms_attlog_stamp, "9999")
        # la pointeuse renvoie le même lot (coupure réseau) : pas de doublon
        self._post(f"/iclock/cdata?SN={SN}&table=ATTLOG&Stamp=9999", body)
        self.assertEqual(
            self.env["biometric.punch"].search_count([("device_id", "=", self.device.id)]), 2)
        # au prochain démarrage la pointeuse reprend après le dernier lot reçu
        resp = self._get(f"/iclock/cdata?SN={SN}&options=all")
        self.assertIn("ATTLOGStamp=9999", resp.text)

    def test_form_encoded_body_is_read(self):
        """Certaines pointeuses annoncent un corps « formulaire » : il ne doit pas être perdu."""
        resp = self.url_open(
            f"/iclock/cdata?SN={SN}&table=ATTLOG&Stamp=5",
            data=b"777\t2026-12-21 08:00:00\t0\t1\t0\t0\t0\n", timeout=30,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            self.env["biometric.punch"].search_count([("device_id", "=", self.device.id)]), 1)

    def test_other_tables_and_polling_answer_ok(self):
        resp = self._post(f"/iclock/cdata?SN={SN}&table=OPERLOG&Stamp=1", "OPLOG 4\t0\t2026-12-20 08:00:00\n")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.text.startswith("OK"))
        resp = self._get(f"/iclock/getrequest?SN={SN}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.text.strip(), "OK")
        resp = self._post(f"/iclock/devicecmd?SN={SN}", "ID=1&Return=0&CMD=INFO")
        self.assertEqual(resp.status_code, 200)

    def test_server_address_comes_from_parameters(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_str("zk_attendance.adms_server_host", "203.0.113.10")
        params.set_str("zk_attendance.adms_server_port", "8085")
        self.device.invalidate_recordset()
        self.assertEqual(self.device.adms_server_host, "203.0.113.10")
        self.assertEqual(self.device.adms_server_port, "8085")

    def test_bad_lines_do_not_break_batch(self):
        body = "garbage line\n777\t2026-12-22 08:00:00\t0\t1\n\n"
        resp = self._post(f"/iclock/cdata?SN={SN}&table=ATTLOG&Stamp=7", body)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            self.env["biometric.punch"].search_count([("device_id", "=", self.device.id)]), 1)
