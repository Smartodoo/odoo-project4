from odoo import fields, models
from odoo.tools import is_html_empty

# Conditions de location par défaut (site web), modifiables dans
# Configuration > Paramètres > Auberge > Conditions de location.
DEFAULT_TERMS_ROOM = (
    "<ul>"
    "<li>La chambre entière est réservée à votre groupe pour tout le séjour.</li>"
    "<li>Le nombre de personnes ne peut pas dépasser la capacité de la chambre.</li>"
    "<li>Arrivée à partir de 14 h, départ avant 12 h.</li>"
    "<li>La réservation est confirmée après réception de l'acompte demandé.</li>"
    "<li>Une pièce d'identité est demandée à l'arrivée pour chaque adulte.</li>"
    "</ul>"
)
DEFAULT_TERMS_BED = (
    "<ul>"
    "<li>Vous réservez un lit par personne dans une chambre partagée (dortoir).</li>"
    "<li>Les autres lits de la chambre peuvent être occupés par d'autres voyageurs.</li>"
    "<li>Respect du calme et des autres occupants, notamment la nuit.</li>"
    "<li>Arrivée à partir de 14 h, départ avant 12 h.</li>"
    "<li>La réservation est confirmée après réception de l'acompte demandé.</li>"
    "<li>Une pièce d'identité est demandée à l'arrivée pour chaque adulte.</li>"
    "</ul>"
)


class ResCompany(models.Model):
    _inherit = 'res.company'

    hotel_auto_invoice = fields.Boolean(
        string="Facturer automatiquement au départ", default=True,
        help="Au check-out, la facture du séjour est créée et validée "
             "automatiquement ; les acomptes sont déduits.")
    hotel_deposit_percent = fields.Float(
        string="Acompte demandé (%)", default=30.0,
        help="Pourcentage du séjour demandé en acompte aux réservations "
             "en ligne (affiché au client).")
    hotel_deposit_instructions = fields.Text(
        string="Instructions de paiement de l'acompte",
        help="Coordonnées CCP / bancaires affichées au client après une "
             "réservation en ligne et dans l'e-mail de confirmation.")
    hotel_bed_price = fields.Monetary(
        string="Prix du lit / nuit", currency_field='currency_id',
        help="Prix fixe d'une nuit pour UN lit, appliqué à toute location par "
             "lit (réception et site web). Le type de chambre ne sert qu'à la "
             "location par chambre.")
    hotel_terms_room = fields.Html(
        string="Conditions — location par chambre", default=DEFAULT_TERMS_ROOM,
        help="Termes et conditions affichés sur le site, avant les résultats, "
             "quand le client choisit la location d'une chambre entière.")
    hotel_terms_bed = fields.Html(
        string="Conditions — location par lit", default=DEFAULT_TERMS_BED,
        help="Termes et conditions affichés sur le site, avant les résultats, "
             "quand le client choisit la location d'un lit (dortoir).")

    def _hotel_website_terms(self, booking_type):
        """Conditions de location du site pour le type choisi ('room' / 'bed') ;
        False si elles sont vides (la section n'est alors pas affichée)."""
        self.ensure_one()
        terms = {'room': self.hotel_terms_room,
                 'bed': self.hotel_terms_bed}.get(booking_type)
        return False if is_html_empty(terms) else terms


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    hotel_auto_invoice = fields.Boolean(
        related='company_id.hotel_auto_invoice', readonly=False)
    hotel_deposit_percent = fields.Float(
        related='company_id.hotel_deposit_percent', readonly=False)
    hotel_deposit_instructions = fields.Text(
        related='company_id.hotel_deposit_instructions', readonly=False)
    hotel_bed_price = fields.Monetary(
        related='company_id.hotel_bed_price', readonly=False)
    hotel_terms_room = fields.Html(
        related='company_id.hotel_terms_room', readonly=False)
    hotel_terms_bed = fields.Html(
        related='company_id.hotel_terms_bed', readonly=False)
