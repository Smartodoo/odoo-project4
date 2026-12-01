import base64
import io

from PIL import Image

from odoo import api, fields, models, tools
from odoo.tools import BinaryBytes

# Photos fournies avec le module (static/src/img/photos, licence CC0 /
# domaine public, voir SOURCES.txt) : posées seulement là où il n'y a pas
# encore de vraie photo, pour que le site ne montre jamais d'image vide.
HOTEL_PHOTOS = {
    'dortoir_femmes': ['dortoir_femmes_1', 'dortoir_femmes_2'],
    'dortoir': ['dortoir_mixte_1', 'dortoir_mixte_2', 'dortoir_mixte_3'],
    'famil': ['chambre_familiale_1', 'chambre_familiale_2', 'chambre_familiale_3'],
    'room': ['chambre_privee_1', 'chambre_privee_2', 'chambre_privee_3'],
}


class Website(models.Model):
    _inherit = 'website'

    # Bloc « vitrine » de la page d'accueil, personnalisable depuis Auberge > Configuration
    hotel_home_image = fields.Image(
        string="Photo de l'auberge", max_width=2400, max_height=1600,
        help="Grande photo affichée sous le bandeau de la page d'accueil "
             "(idéalement la façade ou le salon, format paysage 1600×1000 px ou plus). "
             "Sans photo, une illustration de l'auberge est affichée.")
    hotel_home_kicker = fields.Char(string="Sur-titre", translate=True, default="Notre maison")
    hotel_home_title = fields.Char(string="Titre", translate=True, default="Bienvenue à L'Auberge")
    hotel_home_text = fields.Text(
        string="Texte", translate=True,
        default="Une auberge où l'on pose ses valises comme chez soi : chambres privées "
                "ou lits en dortoir, dans un cadre propre, calme et soigné.")
    hotel_home_badge = fields.Char(string="Badge", translate=True, default="Réservation en ligne 24h/24")

    # Galerie de la section « Notre engagement » (à défaut : photos des chambres)
    hotel_gallery_image_1 = fields.Image(string="Grande photo", max_width=1600, max_height=1600)
    hotel_gallery_image_2 = fields.Image(string="Photo en haut à droite", max_width=1200, max_height=1200)
    hotel_gallery_image_3 = fields.Image(string="Photo en bas à droite", max_width=1200, max_height=1200)

    def _hotel_gallery_urls(self):
        """URL des photos de galerie renseignées, dans l'ordre d'affichage."""
        self.ensure_one()
        unique = self.write_date and self.write_date.strftime('%Y%m%d%H%M%S')
        website = self.with_context(bin_size=True)
        return ['/web/image/website/%s/%s?unique=%s' % (self.id, fname, unique)
                for fname in ('hotel_gallery_image_1', 'hotel_gallery_image_2', 'hotel_gallery_image_3')
                if website[fname]]

    @api.model
    def _hotel_set_default_logo(self):
        """Pose le logo de l'auberge sur les sites qui ont encore le logo Odoo par défaut."""
        with tools.file_open('hotel_management/static/src/img/auberge_logo.png', 'rb') as f:
            logo = base64.b64encode(f.read())
        default = self._default_logo()
        for website in self.search([]):
            if not website.logo or website.logo == default:
                website.logo = logo

    @api.model
    def _hotel_setup_homepage(self):
        """En-tête transparent posé sur le bandeau de la page d'accueil, et textes
        par défaut du bloc vitrine pour les sites qui ne les ont pas encore saisis."""
        self.env['website.page'].search([('url', '=', '/')]).write({'header_overlay': True})
        text_fields = ['hotel_home_kicker', 'hotel_home_title', 'hotel_home_text', 'hotel_home_badge']
        defaults = self.default_get(text_fields)
        for website in self.search([]):
            missing = {f: defaults[f] for f in text_fields if not website[f] and defaults.get(f)}
            if missing:
                website.write(missing)

    # ------------------------------------------------------------------
    # Photos du site
    # ------------------------------------------------------------------
    @api.model
    def _hotel_photo(self, name):
        with tools.file_open('hotel_management/static/src/img/photos/%s.jpg' % name, 'rb') as f:
            return BinaryBytes(f.read(), filename='%s.jpg' % name)

    @api.model
    def _hotel_has_photo(self, value):
        """Vraie photo : image lisible, qui n'est pas un des dessins posés par
        les premières versions du module (PNG 800x560 très légers)."""
        if not value:
            return False
        try:
            raw = bytes(value.content) if hasattr(value, 'content') else bytes(value)
            image = Image.open(io.BytesIO(raw))
            image.verify()
        except Exception:
            return False
        is_drawing = image.format == 'PNG' and image.size == (800, 560) and len(raw) < 15000
        return not is_drawing

    @api.model
    def _hotel_photo_set(self, name, dorm=False):
        """Série de photos selon le nom (dortoir femmes, dortoir, familiale,
        privée) ou, à défaut, dortoir si ``dorm`` sinon chambre privée."""
        key = (name or '').lower()
        if 'dortoir' in key and ('femme' in key or 'fille' in key):
            return HOTEL_PHOTOS['dortoir_femmes']
        if 'dortoir' in key or 'dorm' in key:
            return HOTEL_PHOTOS['dortoir']
        if 'famil' in key:
            return HOTEL_PHOTOS['famil']
        if 'priv' in key or 'double' in key or 'simple' in key:
            return HOTEL_PHOTOS['room']
        return HOTEL_PHOTOS['dortoir' if dorm else 'room']

    @api.model
    def _hotel_setup_photos(self):
        """Photos réelles sur les types de chambre, les chambres et la page
        d'accueil, uniquement là où il n'y en a pas (ou une image abîmée) :
        les photos déjà saisies par l'auberge ne sont jamais remplacées."""
        cache = {}

        def photo(name):
            if name not in cache:
                cache[name] = self._hotel_photo(name)
            return cache[name]

        for rtype in self.env['hotel.room.type'].sudo().with_context(active_test=False).search([]):
            if not self._hotel_has_photo(rtype.image):
                rtype.image = photo(self._hotel_photo_set(rtype.name, not rtype.room_price)[0])
        counters = {}
        rooms = self.env['hotel.room'].sudo().with_context(active_test=False).search([], order='name, id')
        for room in rooms:
            if self._hotel_has_photo(room.image):
                continue
            # Les chambres n'ont plus de type : grande chambre -> photo de dortoir
            names = self._hotel_photo_set(room.name, room.capacity >= 3)
            index = counters.get(tuple(names), 0)
            counters[tuple(names)] = index + 1
            room.image = photo(names[index % len(names)])
        defaults = {
            'hotel_home_image': 'dortoir_femmes_1',
            'hotel_gallery_image_1': 'salon',
            'hotel_gallery_image_2': 'chambre_privee_1',
            'hotel_gallery_image_3': 'dortoir_mixte_1',
        }
        for website in self.sudo().search([]):
            vals = {f: photo(n) for f, n in defaults.items()
                    if not self._hotel_has_photo(website[f])}
            if vals:
                website.write(vals)
