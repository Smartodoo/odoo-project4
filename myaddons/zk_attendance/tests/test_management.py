from datetime import date, datetime

from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install")
class TestManagement(TransactionCase):
    """Présences > Gestion : la présence est visible dès l'arrivée, complétée au départ."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.device = cls.env["biometric.device"].create({
            "name": "K50 Pro test gestion",
            "sync_method": "adms",
            "serial_number": "TESTSN0002",
            "timezone": "Africa/Algiers",
            "pairing_mode": "auto",
            "import_from": date(2026, 1, 1),
        })
        cls.employee = cls.env["hr.employee"].create({
            "name": "Employé gestion", "device_user_id": "778",
        })
        cls.action = cls.env.ref("hr_attendance.hr_attendance_management_action")

    def _listed(self):
        """Présences de l'employé affichées par le menu Gestion."""
        domain = safe_eval(self.action.domain or "[]")
        return self.env["hr.attendance"].search(
            domain + [("employee_id", "=", self.employee.id)])

    def _punch(self, when):
        self.device._adms_receive_attlog(f"778\t{when}\t0\t1\t0\t0\t0\n")

    def test_arrival_is_listed_then_completed_by_departure(self):
        self._punch("2026-12-20 08:00:00")
        attendance = self._listed()
        self.assertEqual(len(attendance), 1, "visible avant le pointage de départ")
        self.assertEqual(attendance.check_in, datetime(2026, 12, 20, 7, 0, 0))
        self.assertFalse(attendance.check_out)
        self._punch("2026-12-20 17:30:00")
        self.assertEqual(self._listed(), attendance, "même présence, pas de doublon")
        self.assertEqual(attendance.check_out, datetime(2026, 12, 20, 16, 30, 0))

    def test_departure_completes_attendance_already_validated(self):
        self._punch("2026-12-20 08:00:00")
        attendance = self.env["hr.attendance"].search([("employee_id", "=", self.employee.id)])
        attendance.action_validate()
        self._punch("2026-12-20 17:30:00")
        self.assertEqual(attendance.check_out, datetime(2026, 12, 20, 16, 30, 0))

    def test_no_default_filter(self):
        context = safe_eval(self.action.context or "{}")
        self.assertFalse([key for key in context if key.startswith("search_default_")])

    def _opened_action(self, group):
        """Action ouverte en cliquant sur l'application Présences."""
        user = self.env["res.users"].create({
            "name": group, "login": f"test_{group}",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref(f"hr_attendance.{group}").id])],
        })
        menus = self.env["ir.ui.menu"].with_user(user).load_web_menus(False)
        return menus[self.env.ref("hr_attendance.menu_hr_attendance_root").id]["actionID"]

    def test_app_opens_on_attendance_list_for_managers(self):
        self.assertEqual(self._opened_action("group_hr_attendance_manager"), self.action.id)

    def test_app_opens_on_own_attendances_for_employees(self):
        self.assertEqual(self._opened_action("group_hr_attendance_own"),
                         self.env.ref("hr_attendance.hr_attendance_my_action").id)
