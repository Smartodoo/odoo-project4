{
    "name": "Pointeuse ZKTeco",
    "summary": "Importe les pointages des pointeuses ZKTeco dans les Présences (relais PC ou envoi direct ADMS)",
    "version": "20.0.1.1.3",
    "category": "Human Resources/Attendances",
    "author": "SmartOdoo",
    "license": "LGPL-3",
    "depends": ["hr_attendance"],
    # Odoo refuse d'installer le module si la librairie pyzk manque,
    # au lieu de planter au démarrage.
    "external_dependencies": {"python": ["pyzk"]},
    "data": [
        "security/ir.access.csv",
        "views/biometric_device_views.xml",
        "views/biometric_punch_views.xml",
        "views/hr_employee_views.xml",
        "views/hr_attendance_views.xml",
        "views/menus.xml",
        "data/ir_cron.xml",
    ],
    "installable": True,
}
