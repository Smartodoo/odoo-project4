import re
from datetime import timedelta

from odoo import fields
from odoo.tests import Form, HttpCase, TransactionCase, tagged


class BookingTypeCommon:
    """Chambres A (3 lits), B, C et D (2 lits) : toutes se louent entières ou
    au lit ; le prix vient du type de chambre de la réservation."""

    @classmethod
    def _setup_rooms(cls):
        cls.ci = fields.Date.today() + timedelta(days=900)
        cls.co = cls.ci + timedelta(days=2)
        # prix fixe du lit (configuration) : 1000 ; type = location par chambre
        cls.env.company.hotel_bed_price = 1000
        cls.rtype = cls.env['hotel.room.type'].create({
            'name': 'Type lits', 'room_price': 400})

        cls.floor = cls.env['hotel.floor'].create({'name': 'BT étage'})

        def room(name, beds):
            r = cls.env['hotel.room'].create({
                'name': name, 'capacity': beds, 'floor_id': cls.floor.id,
                'website_published': True})
            return r

        cls.room_a = room('BT-A', 3)
        cls.room_b = room('BT-B', 2)
        cls.room_c = room('BT-C', 2)
        cls.room_d = room('BT-D', 2)
        cls.partner = cls.env['res.partner'].create({
            'hotel_last_name': 'Lits', 'hotel_first_name': 'Test', 'phone': '0550000001', 'street': '1 rue Test', 'hotel_id_type': 'cni', 'hotel_id_number': 'ID0001', 'email': 'lits@example.com', 'hotel_birthdate': '1990-01-01'})

    def _book_room(self, room):
        resa = self.env['hotel.reservation'].create({
            'partner_id': self.partner.id, 'checkin': self.ci, 'checkout': self.co,
            'booking_type': 'room', 'line_ids': [(0, 0, {'room_id': room.id})]})
        resa.action_confirm()
        return resa

    def _book_bed(self, bed, **vals):
        values = {
            'partner_id': self.partner.id, 'checkin': self.ci, 'checkout': self.co,
            'booking_type': 'bed', 'line_ids': [(0, 0, {'bed_id': bed.id})]}
        values.update(vals)
        resa = self.env['hotel.reservation'].create(values)
        resa.action_confirm()
        return resa


@tagged('post_install', '-at_install')
class TestBookingType(BookingTypeCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(user=cls.env.ref('base.user_admin'))
        cls._setup_rooms()

    def test_bed_line_deduces_room(self):
        bed = self.room_a.bed_ids[1]
        resa = self._book_bed(bed)
        line = resa.line_ids
        self.assertEqual(line.room_id, self.room_a)
        self.assertEqual(line.bed_ids, bed)
        self.assertEqual(resa.places, 1)

    def test_room_line_takes_all_beds(self):
        resa = self._book_room(self.room_c)
        self.assertEqual(resa.line_ids.bed_ids, self.room_c.bed_ids)
        # Impossible de retirer un lit d'une location par chambre
        resa.line_ids.bed_ids = [(6, 0, self.room_c.bed_ids[:1].ids)]
        self.assertEqual(resa.line_ids.bed_ids, self.room_c.bed_ids)

    def test_proposals(self):
        Resa = self.env['hotel.reservation']
        vals = {'checkin': self.ci, 'checkout': self.co, 'booking_type': 'bed'}
        # aucune partielle : chambres vides de M <= N, sinon la plus petite M > N
        doubles = self.room_b | self.room_c | self.room_d
        for guests in (1, 2):   # M <= 2 (ou la plus petite M > 1) : jamais A (3 lits)
            proposed = Resa.new(dict(vals, guest_count=guests)).proposed_bed_ids._origin
            self.assertNotIn(self.room_a, proposed.room_id)
            self.assertTrue(all(len(r.bed_ids) <= 2 for r in proposed.room_id))
        proposed = Resa.new(dict(vals, guest_count=2)).proposed_bed_ids._origin
        self.assertTrue(doubles <= proposed.room_id)
        proposed = Resa.new(dict(vals, guest_count=3)).proposed_bed_ids._origin
        self.assertTrue((doubles | self.room_a) <= proposed.room_id)

        self._book_bed(self.room_a.bed_ids[0])
        # A partiellement réservée (2 lits libres) : seulement A pour 1 ou 2
        for guests in (1, 2):
            proposed = Resa.new(dict(vals, guest_count=guests)).proposed_bed_ids._origin
            self.assertEqual(proposed, self.room_a.bed_ids[1:])
        # 3 personnes : A ne suffit pas -> complétée par des chambres vides
        # pour la personne restante (M = 1, sinon M = 2…)
        proposed = Resa.new(dict(vals, guest_count=3)).proposed_bed_ids._origin
        self.assertEqual(proposed[:2], self.room_a.bed_ids[1:])
        others = proposed.room_id - self.room_a
        self.assertTrue(others)
        self.assertEqual(len({len(r.bed_ids) for r in others}), 1)  # une seule M

        # Par chambre : seulement les chambres libres en entier (C ; pas D
        # déjà réservée, ni A dont un lit est pris)
        self._book_room(self.room_d)
        new = Resa.new({'checkin': self.ci, 'checkout': self.co, 'booking_type': 'room',
                        'guest_count': 2})
        self.assertIn(self.room_c, new.proposed_room_ids._origin)
        self.assertNotIn(self.room_d, new.proposed_room_ids._origin)
        self.assertNotIn(self.room_a, new.proposed_room_ids._origin)

    def test_group_fills_partial_room_first(self):
        """Une fois la chambre partielle pleine, la chambre où le groupe a
        commencé à prendre des lits devient la chambre proposée."""
        self._book_bed(self.room_a.bed_ids[0])
        form = Form(self.env['hotel.reservation'])
        form.floor_id = self.floor
        form.partner_id = self.partner
        form.checkin = self.ci
        form.checkout = self.co
        form.booking_type = 'bed'
        form.children = len(self.room_a.bed_ids) - 2
        for bed in self.room_a.bed_ids[1:]:
            with form.line_ids.new() as line:
                line.bed_id = bed
                self.assertEqual(line.room_id, self.room_a)
        resa = form.save()
        self.assertEqual(len(resa.line_ids), len(self.room_a.bed_ids) - 1)
        self.assertEqual(resa.line_ids.room_id, self.room_a)
        # A est pleine : plus de chambre partielle -> chambres libres proposées
        self.assertTrue(self.room_b.bed_ids <= resa.proposed_bed_ids)

    def test_switch_type_converts_lines(self):
        resa = self.env['hotel.reservation'].new({
            'partner_id': self.partner.id, 'checkin': self.ci, 'checkout': self.co,
            'booking_type': 'room', 'line_ids': [(0, 0, {'room_id': self.room_c.id})]})
        resa.booking_type = 'bed'
        resa._onchange_booking_type()
        self.assertEqual(len(resa.line_ids), 2)   # une ligne par lit de C
        self.assertEqual(resa.line_ids.bed_id._origin, self.room_c.bed_ids)
        self.assertEqual(resa.line_ids.room_id._origin, self.room_c)
        resa.booking_type = 'room'
        resa._onchange_booking_type()
        self.assertEqual(len(resa.line_ids), 1)   # regroupées sur la chambre
        self.assertEqual(resa.line_ids.bed_ids._origin, self.room_c.bed_ids)

    def test_same_bed_twice_refused(self):
        bed = self.room_a.bed_ids[0]
        with self.assertRaises(Exception):
            self.env['hotel.reservation'].create({
                'partner_id': self.partner.id, 'checkin': self.ci, 'checkout': self.co,
                'booking_type': 'bed',
                'line_ids': [(0, 0, {'bed_id': bed.id}), (0, 0, {'bed_id': bed.id})]})


class WebsiteCommon(BookingTypeCommon):
    """Seules les chambres du test sont publiées."""

    @classmethod
    def _setup_web(cls):
        cls._setup_rooms()
        ours = cls.room_a | cls.room_b | cls.room_c | cls.room_d
        cls.env['hotel.room'].search([('id', 'not in', ours.ids)]).write(
            {'website_published': False})

    def _publish_for(self, mode, rooms=None):
        """Recherche du site où les chambres sont publiées (par chambre / lit)."""
        (rooms or (self.room_a | self.room_b | self.room_c | self.room_d)).write(
            {'website_booking_mode': mode})

    def _qs(self, booking_type, guests, separate=False):
        return 'checkin=%s&checkout=%s&guests=%s&booking_type=%s%s' % (
            self.ci, self.co, guests, booking_type, '&separate=1' if separate else '')

    def _book_page(self, booking_type, guests, separate=False, rtype=None):
        return self.url_open('/hotel/book?type_id=%s&%s' % (
            (rtype or self.rtype).id, self._qs(booking_type, guests, separate))).text

    def _submit(self, booking_type, guests, separate=False, room=None, beds=None,
                email='web@example.com', rtype=None, extra=None):
        page = self._book_page(booking_type, guests, separate, rtype)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        data = {'csrf_token': token, 'type_id': (rtype or self.rtype).id,
                'checkin': str(self.ci), 'checkout': str(self.co), 'guests': guests,
                'booking_type': booking_type, 'last_name': 'Client', 'first_name': 'Web',
                'birthdate': '1990-01-01', 'street': '1 rue Test', 'phone': '0550000000',
                'email': email}
        # fiche de chaque voyageur en plus de la personne qui réserve
        for i in range(2, guests + 1):
            data.update({'guest_%s_last_name' % i: 'Voyageur',
                         'guest_%s_first_name' % i: 'N%s' % i,
                         'guest_%s_birthdate' % i: '1992-03-0%s' % min(i, 9),
                         'guest_%s_phone' % i: '055100000%s' % min(i, 9)})
        data.update(extra or {})
        if separate:
            data['separate'] = '1'
        if room:
            data['room_id'] = room.id
        if beds:
            data['bed_ids'] = beds.ids
        return self.url_open('/hotel/booking/submit', data=data, allow_redirects=False)


@tagged('post_install', '-at_install')
class TestBookingTypeWebsite(WebsiteCommon, HttpCase):
    """Site : recherche -> formules (types) avec prix -> chambres / lits
    proposés par le système (mêmes règles que la réception)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_web()

    def test_search_lists_types_with_price(self):
        default = self.url_open('/hotel/rooms?checkin=%s&checkout=%s&guests=1'
                                % (self.ci, self.co)).text
        self.assertIn('Choisissez le type de location', default)
        self._publish_for('bed', self.room_c | self.room_d)
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 2)).text
        # par lit : pas de types de chambre, les lits proposés directement
        self.assertIn('Lits disponibles', page)
        self.assertNotIn('Type lits', page)
        self.assertNotIn('/hotel/book?', page)
        self.assertIn('name="bed_ids"', page)
        self.assertIn('action="/hotel/booking/submit"', page)
        room_page = self.url_open('/hotel/rooms?' + self._qs('room', 2)).text
        self.assertIn('Type lits', room_page)
        self.assertIn('/hotel/book?type_id=%s' % self.rtype.id, room_page)
        # 2 lits x 1000 x 2 nuits
        self.assertRegex(page, r'4[\s\u202f\xa0,.]?000')
        # plus de case « séparés »
        self.assertNotIn('name="separate"', page)
        # catalogue sans dates : chambres publiées seulement
        catalogue = self.url_open('/hotel/rooms').text
        self.assertIn('Chambre BT-B', catalogue)
        self.assertNotIn('Chambre 101<', catalogue)

    def test_types_too_small_hidden(self):
        """Site : un type dont la capacité est inférieure au nombre de personnes
        n'est pas proposé ; type sans capacité toujours proposé. Au lit :
        aucun type proposé."""
        small = self.env['hotel.room.type'].create(
            {'name': 'Single web', 'room_price': 300, 'capacity': 1})
        page = self.url_open('/hotel/rooms?' + self._qs('room', 2)).text
        self.assertNotIn('Single web', page)
        self.assertIn('Type lits', page)            # sans capacité
        page1 = self.url_open('/hotel/rooms?' + self._qs('room', 1)).text
        self.assertIn('Single web', page1)
        bed_page = self.url_open('/hotel/rooms?' + self._qs('bed', 1)).text
        self.assertNotIn('Single web', bed_page)
        self.assertNotIn('Type lits', bed_page)
        # accès direct à la formule trop petite : renvoyé aux formules
        res = self.url_open('/hotel/book?type_id=%s&%s' % (small.id, self._qs('room', 2)),
                            allow_redirects=False)
        self.assertIn(res.status_code, (301, 302, 303))
        page = self.url_open('/hotel/book?type_id=%s&%s' % (small.id, self._qs('room', 1))).text
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        res = self.url_open('/hotel/booking/submit', data={
            'csrf_token': token, 'type_id': small.id, 'checkin': str(self.ci),
            'checkout': str(self.co), 'guests': 2, 'booking_type': 'room',
            'room_id': self.room_b.id, 'last_name': 'Client', 'first_name': 'Web',
            'birthdate': '1990-01-01', 'street': '1 rue', 'phone': '0550000000',
            'email': 'small.web@example.com'}, allow_redirects=False)
        self.assertEqual(res.status_code, 200)
        self.assertIn('Formule introuvable', res.text)
        self.assertFalse(self.env['hotel.reservation'].search(
            [('partner_id.email', '=', 'small.web@example.com')]))

    def test_extra_traveller_forms(self):
        """Une fiche par voyageur en plus de la personne qui réserve ;
        moins de 18 ans = enfant de la réservation."""
        page = self._book_page('room', 3)
        self.assertIn('name="guest_2_last_name"', page)
        self.assertIn('name="guest_3_birthdate"', page)
        self.assertIn('name="guest_3_phone"', page)
        self.assertNotIn('name="guest_4_last_name"', page)
        self.assertNotIn('name="guest_2_last_name"', self._book_page('room', 1))
        # fiche incomplète : refusée, valeurs conservées
        res = self._submit('room', 3, room=self.room_a, email='trav.web@example.com',
                           extra={'guest_3_first_name': ''})
        self.assertEqual(res.status_code, 200)
        self.assertIn('Voyageur 3 : prénom obligatoire', res.text)
        self.assertIn('value="N2"', res.text)
        # adulte sans téléphone : refusé
        res = self._submit('room', 3, room=self.room_a, email='trav.web@example.com',
                           extra={'guest_2_phone': ''})
        self.assertIn('Voyageur 2 : téléphone obligatoire', res.text)
        # complet : adulte 2 + enfant 1 (né il y a 8 ans)
        child_birth = str(fields.Date.today().replace(year=fields.Date.today().year - 8, day=1))
        res = self._submit('room', 3, room=self.room_a, email='trav.web@example.com',
                           extra={'guest_3_last_name': 'Petit', 'guest_3_first_name': 'Enfant',
                                  'guest_3_birthdate': child_birth,
                                  'guest_3_phone': ''})  # enfant : facultatif
        self.assertIn(res.status_code, (302, 303))
        resa = self.env['hotel.reservation'].search(
            [('partner_id.email', '=', 'trav.web@example.com')])
        self.assertEqual((resa.adults, resa.children, resa.guest_count), (2, 1, 3))
        self.assertEqual(resa.guest_adult_ids.mapped('name'), ['Voyageur N2'])
        self.assertEqual(resa.guest_adult_ids.phone, '0551000002')
        self.assertEqual(resa.guest_adult_ids.partner_id.phone, '0551000002')
        self.assertEqual(resa.guest_child_ids.mapped('name'), ['Petit Enfant'])
        self.assertEqual(str(resa.guest_child_ids.birthdate), child_birth)

    def test_room_proposals(self):
        self._book_bed(self.room_a.bed_ids[0])
        self._book_room(self.room_d)
        page = self._book_page('room', 2)
        self.assertIn('id="room_%s"' % self.room_b.id, page)
        self.assertIn('id="room_%s"' % self.room_c.id, page)
        self.assertNotIn('id="room_%s"' % self.room_d.id, page)   # réservée
        self.assertNotIn('id="room_%s"' % self.room_a.id, page)   # un lit loué
        # capacité du type = nombre max de personnes, pas un filtre de chambres
        typed = self.env['hotel.room.type'].create(
            {'name': 'Triple web', 'room_price': 900, 'capacity': 3})
        page = self._book_page('room', 2, rtype=typed)
        self.assertNotIn('Plus de disponibilité', page)
        self.assertIn('id="room_%s"' % self.room_b.id, page)
        # chambre non proposée refusée ; chambre proposée acceptée, prix du type
        res = self._submit('room', 2, room=self.room_a)
        self.assertEqual(res.status_code, 200)
        self.assertIn("plus disponible pour cette formule", res.text)
        res = self._submit('room', 2, room=self.room_b, email='room.web@example.com')
        self.assertIn(res.status_code, (302, 303))
        resa = self.env['hotel.reservation'].search([('partner_id.email', '=', 'room.web@example.com')])
        self.assertEqual(resa.line_ids.room_id, self.room_b)
        self.assertEqual(resa.room_type_id, self.rtype)
        self.assertEqual(resa.floor_id, self.floor)
        self.assertEqual(resa.amount_total, 400 * 2)
        self.assertEqual(resa.state, 'draft')

    def test_bed_partial_rooms_first(self):
        """Par lit : lits des chambres partielles (ordre croissant de lits
        libres) ; les chambres vides ne sont pas proposées s'ils suffisent."""
        self._publish_for('bed')
        # A : 3 lits dont 2 loués -> 1 libre ; B : 2 lits dont 1 loué -> 1 libre
        self._book_bed(self.room_a.bed_ids[0])
        self._book_bed(self.room_a.bed_ids[1])
        self._book_bed(self.room_b.bed_ids[0])
        gaps = self.room_a.bed_ids[2] | self.room_b.bed_ids[1]
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 2)).text
        for bed in gaps:
            self.assertIn('id="bed_%s"' % bed.id, page)
        self.assertNotIn('id="bed_%s"' % self.room_c.bed_ids[0].id, page)
        # lit d'une chambre vide (non proposé) : refusé
        res = self._submit('bed', 2, beds=self.room_c.bed_ids)
        self.assertIn('non proposé', res.text)
        # lits de deux chambres différentes : acceptés, prix fixe du lit
        res = self._submit('bed', 2, beds=gaps, email='gaps.web@example.com')
        self.assertIn(res.status_code, (302, 303))
        resa = self.env['hotel.reservation'].search([('partner_id.email', '=', 'gaps.web@example.com')])
        self.assertEqual(resa.booking_type, 'bed')
        self.assertFalse(resa.room_type_id)
        self.assertEqual(resa.line_ids.bed_id, gaps)
        self.assertEqual(resa.amount_total, 2 * 1000 * 2)

    def test_bed_partial_completed_with_empty_rooms(self):
        self._publish_for('bed')
        self._book_bed(self.room_a.bed_ids[0])     # A : 2 lits libres
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 2)).text
        for bed in self.room_a.bed_ids[1:]:
            self.assertIn('id="bed_%s"' % bed.id, page)
        self.assertNotIn('id="bed_%s"' % self.room_c.bed_ids[0].id, page)
        # 3 personnes : A ne suffit pas -> chambres vides en plus
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 3)).text
        for bed in self.room_a.bed_ids[1:] | self.room_c.bed_ids:
            self.assertIn('id="bed_%s"' % bed.id, page)

    def test_bed_free_rooms_when_no_partial(self):
        self._publish_for('bed')
        # aucune partielle : chambres libres de M <= 3 (A, B, C, D)
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 3)).text
        for room in self.room_a | self.room_b | self.room_c | self.room_d:
            self.assertIn('id="bed_%s"' % room.bed_ids[0].id, page)
        # 1 personne : aucune M = 1 -> chambres de M = 2 seulement (pas A)
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 1)).text
        self.assertIn('id="bed_%s"' % self.room_b.bed_ids[0].id, page)
        self.assertNotIn('id="bed_%s"' % self.room_a.bed_ids[0].id, page)
        res = self._submit('bed', 3, beds=self.room_a.bed_ids, email='free.web@example.com')
        self.assertIn(res.status_code, (302, 303))
        resa = self.env['hotel.reservation'].search([('partner_id.email', '=', 'free.web@example.com')])
        self.assertEqual(len(resa.line_ids), 3)

    def test_max_guests_capped(self):
        """Voyageurs limités à la capacité max des chambres (3), sans bascule
        vers la location par chambre."""
        self._publish_for('bed')
        self.assertEqual(self.env['hotel.room']._hotel_website_max_guests(), 3)
        page = self.url_open('/hotel/rooms?' + self._qs('bed', 7)).text
        self.assertIn('max="3"', page)
        self.assertIn('3 pers.', page)
        self.assertIn('id="bed_%s"' % self.room_a.bed_ids[0].id, page)


    def test_publish_mode_splits_searches(self):
        """Chambre publiée « par chambre » : seulement dans la recherche par
        chambre ; « par lit » : seulement dans la recherche par lit."""
        self._publish_for('bed', self.room_c)
        Room = self.env['hotel.room']
        by_room = Room._hotel_website_proposal(self.ci, self.co, 2, 'room')
        by_bed = Room._hotel_website_proposal(self.ci, self.co, 2, 'bed')
        self.assertIn(self.room_b, by_room['rooms'])
        self.assertNotIn(self.room_c, by_room['rooms'])
        self.assertEqual(by_bed['rooms'], self.room_c)
        self.assertNotIn('id="room_%s"' % self.room_c.id, self._book_page('room', 2))
        bed_page = self.url_open('/hotel/rooms?' + self._qs('bed', 2)).text
        self.assertIn('id="bed_%s"' % self.room_c.bed_ids[0].id, bed_page)
        self.assertNotIn('id="bed_%s"' % self.room_b.bed_ids[0].id, bed_page)
        # lit d'une chambre publiée par chambre : refusé à l'envoi
        res = self._submit('bed', 2, beds=self.room_b.bed_ids, email='mode.web@example.com')
        self.assertIn('non proposé', res.text)


    def test_terms_before_results(self):
        """Termes et conditions du type choisi (Configuration), affichés avant
        les résultats ; masqués s'ils sont vides."""
        self.env.company.write({
            'hotel_terms_room': '<p>Regle chambre XYZ</p>',
            'hotel_terms_bed': '<p>Regle lit XYZ</p>'})
        room_page = self.url_open('/hotel/rooms?' + self._qs('room', 2)).text
        self.assertIn('Regle chambre XYZ', room_page)
        self.assertNotIn('Regle lit XYZ', room_page)
        self.assertLess(room_page.index('Regle chambre XYZ'),
                        room_page.index('Nos formules disponibles'))
        self._publish_for('bed')
        bed_page = self.url_open('/hotel/rooms?' + self._qs('bed', 2)).text
        self.assertIn('Regle lit XYZ', bed_page)
        self.assertNotIn('Regle chambre XYZ', bed_page)
        self.assertLess(bed_page.index('Regle lit XYZ'), bed_page.index('Lits disponibles'))
        self.env.company.hotel_terms_bed = '<p><br></p>'
        bed_page = self.url_open('/hotel/rooms?' + self._qs('bed', 2)).text
        self.assertNotIn('o_hotel_terms', bed_page)


@tagged('post_install', '-at_install')
class TestReservationFormBedsTab(BookingTypeCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_rooms()

    def test_reservation_form_beds_tab(self):
        """Par lit : onglet « Lits » à la place de « Chambres » ; choisir un lit
        remplit sa chambre (proposition : lits restants de la chambre entamée)."""
        self.env.ref('base.user_admin').password = 'admin'
        resa = self.env['hotel.reservation'].create({
            'partner_id': self.partner.id, 'checkin': self.ci, 'checkout': self.co,
            'adults': 1, 'booking_type': 'bed',
            'line_ids': [(0, 0, {'bed_id': self.room_a.bed_ids[0].id})]})
        code = """
            const fail = (msg) => console.error(msg);
            const tabs = [...document.querySelectorAll('.o_notebook_headers .nav-link')]
                .map((a) => a.textContent.trim());
            if (!tabs.includes('Lits') || tabs.includes('Chambres')) {
                fail('Onglets inattendus : ' + tabs.join(', '));
            } else if (!document.querySelector('.o_field_one2many th[data-name="bed_id"]')) {
                fail('Colonne Lit absente');
            } else {
                document.querySelector('.o_field_x2many_list_row_add button').click();
                setTimeout(() => {
                    const input = document.querySelector('.o_selected_row [name="bed_id"] input');
                    input.click();
                    setTimeout(() => {
                        const items = [...document.querySelectorAll('.o-autocomplete--dropdown-item')]
                            .map((i) => i.textContent.trim()).filter((t) => t.startsWith('BT-'));
                        // Ordre du site : d'abord les lits restants de la chambre entamée (A)
                        if (!items.length || !items[0].startsWith('BT-A') || !items[1].startsWith('BT-A')) {
                            fail('Lits proposés inattendus : ' + items.join(', '));
                            return;
                        }
                        document.querySelector('.o-autocomplete--dropdown-item a').click();
                        setTimeout(() => {
                            const room = document.querySelector('.o_selected_row [name="room_id"]');
                            if (room && room.textContent.includes('BT-A')) {
                                document.querySelector('.o_form_button_cancel').click();
                                setTimeout(() => console.log('test successful'), 1000);
                            } else {
                                fail('Chambre non déduite : ' + (room && room.textContent));
                            }
                        }, 1500);
                    }, 1500);
                }, 1500);
            }
        """
        self.browser_js(
            '/odoo/action-hotel_management.action_hotel_reservation/%s' % resa.id,
            code, ready="!!document.querySelector('.o_form_view .o_notebook')",
            login='admin', timeout=90)


@tagged('post_install', '-at_install')
class TestRoomPublish(WebsiteCommon, HttpCase):
    """Bouton Publier / Dépublier : seules les chambres publiées apparaissent
    sur le site et peuvent y être réservées."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_web()

    def test_new_room_unpublished_and_buttons(self):
        room = self.env['hotel.room'].create({'name': 'BT-NEW', 'capacity': 2})
        self.assertFalse(room.website_published)
        room.action_website_publish()
        self.assertTrue(room.website_published)
        room.action_website_unpublish()
        self.assertFalse(room.website_published)
        room.with_context(hotel_publish_mode='bed').action_website_publish()
        self.assertEqual((room.website_published, room.website_booking_mode), (True, 'bed'))
        for xid in ('hotel_management.view_hotel_room_form',
                    'hotel_management.view_hotel_room_config_form'):
            arch = self.env.ref(xid).arch
            self.assertIn('action_website_publish', arch)
            self.assertIn('action_website_unpublish', arch)

    def test_unpublished_room_hidden_and_not_bookable(self):
        self.room_b.action_website_unpublish()
        page = self._book_page('room', 2)
        self.assertNotIn('id="room_%s"' % self.room_b.id, page)
        self.assertIn('id="room_%s"' % self.room_c.id, page)
        self.assertNotIn('Chambre BT-B<', self.url_open('/hotel/rooms').text)
        self.assertNotIn('Chambre BT-B<', self.url_open('/').text)
        detail = self.url_open('/hotel/room/%s' % self.room_b.id, allow_redirects=False)
        self.assertIn(detail.status_code, (301, 302, 303))
        res = self._submit('room', 2, room=self.room_b, email='web.depub@example.com')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.env['hotel.reservation'].search(
            [('partner_id.email', '=', 'web.depub@example.com')]))
