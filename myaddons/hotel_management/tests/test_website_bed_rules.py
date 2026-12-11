from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestWebsiteBedRules(TransactionCase):
    """Site web, location par lit : cas 1 à 6 de la recherche (cf.
    `hotel.room._hotel_website_bed_choice`)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(user=cls.env.ref('base.user_admin'))
        cls.ci = fields.Date.today() + timedelta(days=1500)
        cls.co = cls.ci + timedelta(days=2)
        Room = cls.env['hotel.room']
        # seules les chambres du test sont publiées
        Room.search([]).write({'website_published': False})
        floor = cls.env['hotel.floor'].create({'name': 'WR étage'})

        def room(name, cap):
            return Room.create({'name': name, 'capacity': cap, 'floor_id': floor.id,
                                'website_published': True, 'website_booking_mode': 'bed'})
        cls.room = staticmethod(room)
        cls.e1, cls.e2, cls.e3 = room('WR-E1', 1), room('WR-E2', 2), room('WR-E3', 3)
        cls.partner = cls.env['res.partner'].create({
            'hotel_last_name': 'WR', 'hotel_first_name': 'Test', 'phone': '0550000009',
            'street': '1 rue Test', 'hotel_id_type': 'cni', 'hotel_id_number': 'WR0001',
            'email': 'wr@example.com', 'hotel_birthdate': '1990-01-01'})

    def _book(self, beds, checkin=None, checkout=None):
        for bed in beds:  # une réservation (1 personne) par lit
            self.env['hotel.reservation'].create({
                'partner_id': self.partner.id, 'checkin': checkin or self.ci,
                'checkout': checkout or self.co, 'booking_type': 'bed',
                'line_ids': [(0, 0, {'bed_id': bed.id})]}).action_confirm()

    def _site(self, guests):
        res = self.env['hotel.room']._hotel_website_proposal(self.ci, self.co, guests, 'bed')
        return res['rooms'], res.get('bed_case')

    def test_free_rooms_only(self):
        """Aucune partielle : chambres libres de M <= N si elles logent le
        groupe (cas 4), sinon la plus petite M > N (cas 5), sinon complet."""
        e1, e2, e3 = self.e1, self.e2, self.e3
        self.assertEqual(self._site(1), (e1, 4))            # M = 1
        self.assertEqual(self._site(2), (e1 | e2, 4))       # M = 1 et 2
        self.assertEqual(self._site(3), (e1 | e2 | e3, 4))  # M = 1, 2 et 3
        self.assertEqual(self._site(6), (e1 | e2 | e3, 4))
        self.assertEqual(self._site(7), (e1.browse(), 6))   # 6 lits : complet
        # pas de M = 1 : N = 1 -> M = 2 ; N = 2 -> M = 2 seule
        e1.website_published = False
        self.assertEqual(self._site(1), (e2, 5))
        self.assertEqual(self._site(2), (e2, 4))
        self.assertEqual(self._site(3), (e2 | e3, 4))
        # M <= N insuffisantes (E1 seule pour 2) : plus petite M > N (E3)
        e1.website_published = True
        e2.website_published = False
        self.assertEqual(self._site(2), (e3, 5))
        # deux chambres libres de même M : les deux proposées
        twin = self.room('WR-E3B', 3)
        self.assertEqual(self._site(2), (e3 | twin, 5))

    def test_partial_rooms(self):
        """Partielles B (M=1), C (M=1), A (M=2) ; libres E1, E2, E3."""
        a, b, c = self.room('WR-A', 3), self.room('WR-B', 3), self.room('WR-C', 2)
        self._book(a.bed_ids[:1])
        self._book(b.bed_ids[:2])
        self._book(c.bed_ids[:1])
        # cas 1 : une partielle, M = N puis N+1…
        self.assertEqual(self._site(1), (b | c, 1))
        self.assertEqual(self._site(2), (a, 1))
        # cas 2 : plusieurs partielles, le moins de chambres
        self.assertEqual(self._site(3), (b | a, 2))
        self.assertEqual(self._site(4), (b | c | a, 2))
        # cas 3 : toutes les partielles (4 lits) + libres de M <= reste
        self.assertEqual(self._site(5), (b | c | a | self.e1, 3))              # reste 1
        self.assertEqual(self._site(6), (b | c | a | self.e1 | self.e2, 3))    # reste 2
        self.assertEqual(self._site(10), (b | c | a | self.e1 | self.e2 | self.e3, 3))
        # cas 6 : 4 + 6 = 10 lits libres
        self.assertEqual(self._site(11)[1], 6)
        # seuls les lits libres des partielles sont proposés
        beds = self.env['hotel.room']._hotel_website_proposal(self.ci, self.co, 1, 'bed')['beds']
        self.assertEqual(beds, b.bed_ids[2:] | c.bed_ids[1:])

    def test_free_beds_over_whole_stay(self):
        """M est compté sur tout le séjour : un lit loué la 2e nuit seulement
        rend la chambre partielle."""
        self._book(self.e3.bed_ids[:1], checkin=self.ci + timedelta(days=1))
        self.assertEqual(self._site(2), (self.e3, 1))

    def test_cleaning_not_proposed(self):
        """Chambre ou lit « En nettoyage » (À nettoyer, En nettoyage, À
        réparer) : jamais proposé, par lit comme par chambre, site et
        réception ; de nouveau proposé une fois nettoyé ou contrôlé."""
        Room = self.env['hotel.room']
        e1, e2, e3 = self.e1, self.e2, self.e3

        def reception_beds(guests):
            return Room._hotel_ordered_free_beds(self.ci, self.co, False, guests).room_id

        def reception_rooms(guests):
            return Room._hotel_ordered_free_rooms(self.ci, self.co, False, guests)

        def site_rooms(guests):
            # recherche par chambre : chambres publiées « par chambre »
            ours = e1 | e2 | e3
            ours.website_booking_mode = 'room'
            rooms = Room._hotel_website_proposal(self.ci, self.co, guests, 'room')['rooms']
            ours.website_booking_mode = 'bed'
            return rooms

        # chambre E1 en nettoyage : 1 personne -> M = 2 (E2)
        for state in ('dirty', 'inprogress', 'to_repair'):
            e1.housekeeping_status = state
            self.assertEqual(self._site(1), (e2, 5))
            self.assertNotIn(e1, reception_beds(1))
            self.assertNotIn(e1, reception_rooms(1))
            self.assertNotIn(e1, site_rooms(1))
        e1.housekeeping_status = 'inspected'
        self.assertEqual(self._site(1), (e1, 4))
        self.assertIn(e1, reception_rooms(1))
        # un lit de E3 en nettoyage : ce lit n'est pas proposé, E3 n'est pas
        # « partielle » (M = 2) ; la chambre entière n'est plus proposée
        dirty = e3.bed_ids[0]
        dirty.housekeeping_status = 'dirty'
        beds = Room._hotel_website_proposal(self.ci, self.co, 3, 'bed')['beds']
        self.assertNotIn(dirty, beds)
        self.assertEqual(beds & e3.bed_ids, e3.bed_ids - dirty)
        self.assertNotIn(dirty, Room._hotel_ordered_free_beds(self.ci, self.co, False, 3))
        self.assertNotIn(e3, reception_rooms(3))
        self.assertNotIn(e3, site_rooms(3))
        dirty.housekeeping_status = 'clean'
        self.assertIn(e3, reception_rooms(3))
