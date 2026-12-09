from datetime import timedelta

from odoo import _, fields, models

# Codes « punch » de ZKTeco considérés comme une ENTRÉE (mode « Suivre la touche »)
# 0 entrée, 1 sortie, 2 début de pause, 3 fin de pause, 4 entrée h. sup., 5 sortie h. sup.
IN_CODES = (0, 3, 4)


class BiometricPunch(models.Model):
    _name = "biometric.punch"
    _description = "Pointage brut de pointeuse"
    _order = "timestamp desc, id desc"
    _rec_name = "device_user_id"

    device_id = fields.Many2one(
        "biometric.device", "Pointeuse", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(related="device_id.company_id", store=True)
    device_user_id = fields.Char("ID pointeuse", required=True, index=True)
    employee_id = fields.Many2one("hr.employee", "Employé", index=True)
    timestamp = fields.Datetime("Date et heure", required=True, index=True)
    punch_code = fields.Integer(
        "Code touche",
        help="0 entrée, 1 sortie, 2 début de pause, 3 fin de pause, "
        "4 entrée heures sup., 5 sortie heures sup.",
    )
    state = fields.Selection(
        [("new", "À traiter"), ("done", "Traité"), ("ignored", "Ignoré"), ("error", "À vérifier")],
        "État", default="new", required=True, index=True,
    )
    note = fields.Char("Remarque")
    attendance_id = fields.Many2one("hr.attendance", "Présence", ondelete="set null")

    _punch_uniq = models.Constraint(
        "unique (device_id, device_user_id, timestamp)",
        "Ce pointage existe déjà.",
    )

    def _find_employee(self):
        self.ensure_one()
        return self.env["hr.employee"].sudo().search([
            ("device_user_id", "=", self.device_user_id),
            ("company_id", "=", self.company_id.id),
        ], limit=1)

    def _process(self):
        """Transforme les pointages « À traiter » en présences, dans l'ordre chronologique."""
        Attendance = self.env["hr.attendance"].sudo()
        for punch in self.filtered(lambda p: p.state == "new").sorted("timestamp"):
            try:
                with self.env.cr.savepoint():
                    vals = punch._process_one(Attendance)
            except Exception as e:  # ex. ValidationError de hr.attendance
                vals = {"state": "error", "note": str(e)[:250]}
            punch.write(vals)

    def _process_one(self, Attendance):
        self.ensure_one()
        device = self.device_id
        employee = self.employee_id or self._find_employee()
        if not employee:
            return {"state": "error",
                    "note": _("Aucun employé avec l'ID pointeuse %s.", self.device_user_id)}
        res = {"employee_id": employee.id}

        last = Attendance.search([("employee_id", "=", employee.id)], order="check_in desc", limit=1)
        last_time = last and (last.check_out or last.check_in)
        if last_time and self.timestamp == last_time:
            return dict(res, state="ignored", note=_("Déjà enregistré dans les présences."))
        if last_time and self.timestamp < last_time:
            return dict(res, state="error",
                        note=_("Antérieur à la dernière présence (pointeuse synchronisée en retard ?)."))
        if last_time and self.timestamp - last_time < timedelta(minutes=device.min_gap_minutes):
            return dict(res, state="ignored",
                        note=_("Double pointage (moins de %s min).", device.min_gap_minutes))

        note = False
        open_att = last if last and not last.check_out else Attendance.browse()
        if open_att and self.timestamp - open_att.check_in > timedelta(hours=device.max_shift_hours):
            # Sortie oubliée : on ferme l'ancienne présence à 0 h pour que le RH la corrige
            open_att.check_out = open_att.check_in
            note = _("Sortie oubliée le %s : présence fermée à 0 h, à corriger.",
                     fields.Date.to_string(open_att.check_in))
            open_att = Attendance.browse()

        if device.pairing_mode == "device":
            direction = "in" if self.punch_code in IN_CODES else "out"
        else:
            direction = "out" if open_att else "in"

        if direction == "in":
            if open_att:
                return dict(res, state="ignored", note=_("Entrée alors que l'employé est déjà présent."))
            attendance = Attendance.create({"employee_id": employee.id, "check_in": self.timestamp})
        else:
            if not open_att:
                return dict(res, state="error", note=_("Sortie sans entrée."))
            open_att.check_out = self.timestamp
            attendance = open_att
        return dict(res, state="done", attendance_id=attendance.id, note=note)

    def action_reprocess(self):
        """Bouton « Retraiter » : après avoir corrigé un ID pointeuse ou une présence."""
        to_redo = self.filtered(lambda p: p.state in ("error", "ignored"))
        to_redo.write({"state": "new", "note": False, "employee_id": False})
        to_redo._process()
