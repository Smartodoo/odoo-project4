import io

from PIL import Image

from odoo.tests import TransactionCase, tagged
from odoo.tools import BinaryBytes


def _is_jpeg_photo(value):
    return Image.open(io.BytesIO(bytes(value.content))).format == 'JPEG'


@tagged('post_install', '-at_install')
class TestWebsitePhotos(TransactionCase):
    """Photos réelles posées sur les chambres sans photo (ou à image abîmée),
    jamais à la place d'une photo déjà saisie."""

    def test_setup_photos(self):
        Website = self.env['website']
        rtype = self.env['hotel.room.type'].create({
            'name': 'Dortoir femmes test'})
        empty = self.env['hotel.room'].create({
            'name': 'PH-1', 'capacity': 3})
        broken = self.env['hotel.room'].create({
            'name': 'PH-2', 'capacity': 3})
        # Ancien dessin (PNG 800x560 léger) : remplacé par une photo
        drawing = io.BytesIO()
        Image.new('RGB', (800, 560), 'lightblue').save(drawing, 'PNG')
        broken.image = BinaryBytes(drawing.getvalue())
        own = Website._hotel_photo('salon')
        mine = self.env['hotel.room'].create({
            'name': 'PH-3', 'capacity': 2, 'image': own})
        mine_before = bytes(mine.image.content)
        self.env.invalidate_all()

        Website._hotel_setup_photos()

        self.assertTrue(_is_jpeg_photo(rtype.image))
        for room in empty | broken:
            self.assertTrue(_is_jpeg_photo(room.image))
        self.assertNotEqual(bytes(empty.image.content), bytes(broken.image.content))  # photos variées
        self.assertEqual(bytes(mine.image.content), mine_before)  # photo de l'auberge conservée
        site = Website.search([], limit=1)
        self.assertTrue(_is_jpeg_photo(site.hotel_home_image))

    def test_photo_sets(self):
        Website = self.env['website']
        self.assertEqual(Website._hotel_photo_set('Dortoir mixte', True)[0], 'dortoir_mixte_1')
        self.assertEqual(Website._hotel_photo_set('Chambre familiale', True)[0], 'chambre_familiale_1')
        self.assertEqual(Website._hotel_photo_set('Chambre privée', False)[0], 'chambre_privee_1')
        self.assertEqual(Website._hotel_photo_set('Suite', True)[0], 'dortoir_mixte_1')
        for names in (Website._hotel_photo_set(n, m) for n, m in [('x', False), ('dortoir', True)]):
            for name in names:
                self.assertTrue(Website._hotel_has_photo(Website._hotel_photo(name)))
