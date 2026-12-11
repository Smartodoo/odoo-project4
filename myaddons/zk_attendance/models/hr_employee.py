from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    device_user_id = fields.Char(
        string="ID pointeuse",
        groups="hr.group_hr_user",
        copy=False,
        help="Identifiant de l'employé dans la pointeuse "
        "(champ « ID utilisateur » de l'appareil). Exemple : 101.",
    )

    _device_user_id_uniq = models.Constraint(
        "unique (device_user_id, company_id)",
        "Cet ID pointeuse est déjà attribué à un autre employé de la société.",
    )
