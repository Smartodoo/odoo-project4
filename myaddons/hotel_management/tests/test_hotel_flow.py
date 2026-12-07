from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestHotelFlow(TransactionCase):
    """Parcours du cahier des charges : tarifs, remise, consommations, caisse,
    facturation automatique, remboursement, ménage, statistiques."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(user=cls.env.ref('base.user_admin'))
        cls.today = fields.Date.context_today(cls.env['hotel.reservation'])
        cls.ci = cls.today + timedelta(days=500)
        cls.co = cls.ci + timedelta(days=3)
        cls.env.company.hotel_bed_price = 2000  # prix fixe du lit (configuration)
        cls.rtype = cls.env['hotel.room.type'].create({
            'name': 'Type test', 'room_price': 5000})
        cls.floor = cls.env['hotel.floor'].create({'name': 'T étage'})
        cls.room = cls.env['hotel.room'].create({
            'name': 'T-01', 'capacity': 2, 'floor_id': cls.floor.id})
        cls.partner = cls.env['res.partner'].create({
            'hotel_last_name': 'Flow', 'hotel_first_name': 'Test', 'phone': '0550000001', 'street': '1 rue Test', 'hotel_id_type': 'cni', 'hotel_id_number': 'ID0001', 'hotel_birthdate': '1990-01-01'})

    def _reservation(self, **vals):
        values = {
            'partner_id': self.partner.id, 'checkin': self.ci, 'checkout': self.co,
            'room_type_id': self.rtype.id,
            'line_ids': [(0, 0, {'room_id': self.room.id, 'price_unit': 5000})],
        }
        values.update(vals)
        return self.env['hotel.reservation'].create(values)

    def _pay(self, resa, mode, amount, **ctx):
        vals = {'reservation_id': resa.id, 'payment_mode': mode, 'amount': amount}
        if mode == 'transfer' and not ctx.get('hotel_refund'):
            vals.update({'bank_name': 'BNA', 'transfer_reference': 'VIR-001'})
        if mode == 'card' and not ctx.get('hotel_refund'):
            vals.update({
                'card_type': 'cib', 'card_last_name': 'Test', 'card_first_name': 'Client',
                'card_number': '6280 1234 5678 9012', 'card_expiry': '12/99'})
        wizard = self.env['hotel.reservation.payment.wizard'].with_context(**ctx).create(vals)
        wizard.action_confirm()
        return wizard

    def test_seasonal_and_special_prices(self):
        self.env['hotel.rate.season'].create({
            'name': 'Pic', 'date_start': self.ci, 'date_end': self.ci,
            'room_type_id': self.rtype.id, 'price': 8000, 'bed_price': 9999})
        rtype = self.rtype
        self.assertEqual(self.room._get_stay_unit_price(self.ci, self.co, 'room', room_type=rtype),
                         round((8000 + 5000 * 2) / 3, 2))
        # par lit : pas de type -> le tarif saisonnier d'un type ne joue pas
        self.assertEqual(self.room._get_night_price(self.ci, 'bed', room_type=rtype), 2000)
        # tarif saisonnier sans type : prix lit de la période
        self.env['hotel.rate.season'].create({
            'name': 'Pic global', 'date_start': self.ci, 'date_end': self.ci,
            'price': 8000, 'bed_price': 3000})
        self.assertEqual(self.room._get_night_price(self.ci, 'bed'), 3000)
        self.assertEqual(self.room._get_night_price(self.co, 'bed'), 2000)
        self.partner.hotel_special_room_price = 4000
        self.assertEqual(self.room._get_night_price(self.ci, 'room', self.partner, rtype), 4000)

    def test_price_from_reservation_room_type(self):
        """Le prix vient du type de chambre choisi dans la réservation ;
        changer de type recalcule les lignes."""
        other = self.env['hotel.room.type'].create({
            'name': 'Type test 2', 'room_price': 7000})
        ci = self.co + timedelta(days=30)
        resa = self.env['hotel.reservation'].create({
            'partner_id': self.partner.id, 'checkin': ci, 'checkout': ci + timedelta(days=2),
            'room_type_id': self.rtype.id, 'floor_id': self.floor.id,
            'line_ids': [(0, 0, {'room_id': self.room.id})]})
        resa.line_ids._apply_price()
        self.assertEqual(resa.line_ids.price_unit, 5000)
        with Form(resa) as form:
            form.room_type_id = other
        self.assertEqual(resa.line_ids.price_unit, 7000)
        self.assertEqual(resa.line_ids.room_type_id, other)
        # par lit : pas de type de chambre, prix fixe du lit (configuration)
        bed_resa = self.env['hotel.reservation'].create({
            'partner_id': self.partner.id, 'checkin': ci + timedelta(days=5),
            'checkout': ci + timedelta(days=6), 'booking_type': 'bed',
            'room_type_id': other.id,
            'line_ids': [(0, 0, {'bed_id': self.room.bed_ids[0].id})]})
        self.assertFalse(bed_resa.room_type_id)
        bed_resa.line_ids._apply_price()
        self.assertEqual(bed_resa.line_ids.price_unit, 2000)
        bed_resa.room_type_id = other
        self.assertFalse(bed_resa.room_type_id)
        self.env.company.hotel_bed_price = 2500
        bed_resa.line_ids._apply_price()
        self.assertEqual(bed_resa.line_ids.price_unit, 2500)

    def _pay_balance(self, resa):
        """Solde le séjour (le check-out exige une réservation payée)."""
        if resa.amount_due > 0:
            self._pay(resa, 'cash', resa.amount_due)

    def test_full_stay(self):
        resa = self._reservation(discount_type='amount', discount_value=1000)
        self.env['hotel.reservation.service'].create({
            'reservation_id': resa.id,
            'product_id': self.env.ref('hotel_management.product_hotel_breakfast').id,
            'name': 'Petit-déjeuner', 'quantity': 2, 'price_unit': 300})
        self.assertEqual(resa.amount_gross, 15600)
        self.assertEqual(resa.amount_total, 14600)
        resa.action_confirm()
        resa.action_checkin()

        self._pay(resa, 'card', 4000)
        self.assertEqual(resa.deposit_amount, 4000)

        # Pas entièrement payée : check-out refusé
        with self.assertRaises(UserError):
            resa.action_checkout()
        self.assertEqual(resa.state, 'checkin')
        # Remboursement partiel puis solde : avant le départ
        self._pay(resa, 'transfer', 500, hotel_refund=True)
        self._pay(resa, 'transfer', resa.amount_due)
        self.assertAlmostEqual(resa.amount_due, 0)
        self.assertAlmostEqual(resa.amount_paid, 14600)

        resa.action_checkout()
        invoice = resa.invoice_ids.filtered(lambda m: m.state == 'posted')
        self.assertEqual(len(invoice), 1, "Facture générée et validée au départ")
        self.assertAlmostEqual(invoice.amount_total, 14600)
        self.assertEqual(len(invoice.invoice_line_ids), 3, "Chambre, consommation, remise")
        self.assertAlmostEqual(invoice.amount_residual, 0, msg="Paiements déduits")
        self.assertEqual(self.room.housekeeping_status, 'dirty')

        # Après le check-out : plus aucune modification (messagerie seulement)
        with self.assertRaises(UserError):
            resa.note = "Modifiée après départ"
        with self.assertRaises(UserError):
            resa.line_ids.price_unit = 1
        with self.assertRaises(UserError):
            resa.unlink()
        resa.message_post(body="Note interne après départ")
        arch = resa.get_views([(False, 'form')])['views']['form']['arch']
        self.assertIn("state == 'checkout'", arch)
        # Après le check-out : plus d'encaissement, remboursement toujours possible
        with self.assertRaises(UserError):
            resa.action_register_hotel_payment()
        self.assertTrue(resa.action_refund_hotel_payment())
        self._pay(resa, 'transfer', 500, hotel_refund=True)
        self.assertAlmostEqual(resa.amount_paid, 14100)
        with self.assertRaises(UserError):
            self.env['account.payment'].create({
                'payment_type': 'inbound', 'partner_type': 'customer',
                'partner_id': resa.partner_id.id, 'amount': 100,
                'hotel_reservation_id': resa.id})

        self.env.flush_all()
        nights = self.env['hotel.revenue.report'].search([('reservation_id', '=', resa.id)])
        self.assertAlmostEqual(sum(nights.mapped('room_nights')), 3)

    def test_housekeeping_cycle(self):
        task = self.env['hotel.housekeeping'].create({'room_id': self.room.id})
        task.action_start()
        self.assertEqual(self.room.housekeeping_status, 'inprogress')
        task.action_done()
        task.action_inspect()
        self.assertEqual(self.room.housekeeping_status, 'inspected')
        self.assertEqual(self.room.status, 'available')
        task.action_to_repair()
        self.assertEqual(self.room.housekeeping_status, 'to_repair')
        self.assertTrue(task.maintenance_id)
        task.maintenance_id.action_done()
        self.assertEqual(self.room.housekeeping_status, 'dirty')

    def test_bed_housekeeping(self):
        dorm = self.env['hotel.room'].create({
            'name': 'T-D', 'capacity': 3})
        bed1, bed2, bed3 = dorm.bed_ids
        # Ménage de deux lits : la chambre et le 3e lit ne bougent pas
        task = self.env['hotel.housekeeping'].create({
            'room_id': dorm.id, 'target': 'bed', 'bed_ids': [(6, 0, (bed1 | bed2).ids)]})
        self.assertEqual((bed1 | bed2).mapped('housekeeping_status'), ['dirty', 'dirty'])
        self.assertEqual(bed3.housekeeping_status, 'clean')
        self.assertEqual(dorm.housekeeping_status, 'clean')
        # Statut « En nettoyage » sur la barre d'état, comme les chambres
        self.assertEqual(bed1.status, 'cleaning')
        self.assertEqual(bed3.status, 'free')
        # Seuls les lits sont signalés (pastilles orange) ; la chambre reste
        # disponible tant que tous ses lits ne sont pas en nettoyage
        dorm.invalidate_recordset()
        self.assertEqual(dorm.status, 'available')
        self.assertEqual(str(dorm.bed_map).count('o_hotel_bed_chip_cleaning'), 2)
        self.assertEqual(str(dorm.bed_map).count('o_hotel_bed_chip_free'), 1)
        # Kanban : 1 lit libre, 2 en nettoyage (pas comptés libres)
        self.assertEqual(dorm.beds_free_count, 1)
        self.assertEqual(dorm.beds_cleaning_count, 2)
        self.assertEqual(dorm.bed_availability, "1 / 3 lits libres, 2 en nettoyage")
        bed3.housekeeping_status = 'dirty'
        dorm.invalidate_recordset()
        self.assertEqual(dorm.status, 'cleaning')
        bed3.housekeeping_status = 'clean'
        self.assertTrue(bed1.is_available(self.ci, self.co), "Reste vendable")
        self.assertEqual(
            self.env['hotel.reservation'].get_dashboard_data()['beds']['free'] >= 2, True)
        self.assertIn('Lits', task.display_name)
        task.action_start()
        self.assertEqual(bed1.housekeeping_status, 'inprogress')
        task.action_done()
        task.action_inspect()
        self.assertEqual((bed1 | bed2).mapped('housekeeping_status'), ['inspected'] * 2)
        self.assertEqual(bed1.status, 'free')
        dorm.invalidate_recordset()
        self.assertEqual(dorm.status, 'available')
        self.assertNotIn('o_hotel_bed_chip_cleaning', str(dorm.bed_map))
        task.action_to_repair()
        self.assertEqual(bed1.housekeeping_status, 'to_repair')
        task.maintenance_id.action_done()
        self.assertEqual(bed1.housekeeping_status, 'dirty')
        self.assertEqual(bed1.housekeeping_count, 1)
        # Ménage des lits sans lit choisi : refusé
        with self.assertRaises(ValidationError):
            self.env['hotel.housekeeping'].create({'room_id': dorm.id, 'target': 'bed'})
        # Bouton « Ménage » depuis la liste des lits
        action = bed3.action_create_housekeeping()
        new_task = self.env['hotel.housekeeping'].browse(action['domain'][0][2])
        self.assertEqual(new_task.bed_ids, bed3)
        # Ménage de la chambre entière : la chambre et tous ses lits
        room_task = self.env['hotel.housekeeping'].create({'room_id': dorm.id})
        room_task.action_start()
        room_task.action_done()
        self.assertEqual(dorm.housekeeping_status, 'clean')
        self.assertEqual(set(dorm.bed_ids.mapped('housekeeping_status')), {'clean'})

    def test_bed_checkout_cleans_beds_only(self):
        dorm = self.env['hotel.room'].create({
            'name': 'T-D2', 'capacity': 3})
        bed = dorm.bed_ids[0]
        resa = self._reservation(booking_type='bed', line_ids=[(0, 0, {
            'room_id': dorm.id, 'bed_id': bed.id})])
        resa.action_confirm()
        resa.action_checkin()
        self._pay_balance(resa)
        resa.action_checkout()
        task = self.env['hotel.housekeeping'].search([('reservation_id', '=', resa.id)])
        self.assertEqual(len(task), 1)
        self.assertEqual(task.target, 'bed')
        self.assertEqual(task.bed_ids, bed)
        self.assertEqual(bed.housekeeping_status, 'dirty')
        self.assertEqual(dorm.housekeeping_status, 'clean')
        self.assertEqual(set((dorm.bed_ids - bed).mapped('housekeeping_status')), {'clean'})

    def test_services_locked_after_invoice(self):
        resa = self._reservation()
        resa.action_confirm()
        resa.action_checkin()
        self._pay_balance(resa)
        resa.action_checkout()
        with self.assertRaises(UserError):
            self.env['hotel.reservation.service'].create({
                'reservation_id': resa.id,
                'product_id': self.env.ref('hotel_management.product_hotel_meal').id,
                'name': 'Repas', 'quantity': 1, 'price_unit': 800})

    def test_planning_data(self):
        resa = self._reservation()
        resa.action_confirm()
        data = self.env['hotel.planning'].get_planning_data(fields.Date.to_string(self.ci), 7)
        row = next(r for r in data['rooms'] if r['id'] == self.room.id)
        # une ligne par lit : la chambre entière occupe tous les lits
        self.assertEqual(len(row['beds']), 2)
        for bed_row in row['beds']:
            self.assertEqual(bed_row['bookings'][0]['start'], 0)
            self.assertEqual(bed_row['bookings'][0]['end'], 3)
        self.assertEqual(data['days'][0]['rooms_busy'] >= 1, True)

    def test_partner_has_no_discount(self):
        """La remise se saisit sur la réservation, plus sur la fiche client."""
        self.assertNotIn('hotel_discount', self.env['res.partner']._fields)
        with Form(self.env['hotel.reservation']) as form:
            form.floor_id = self.floor
            form.partner_id = self.partner
            form.checkout = self.today + timedelta(days=1)
            self.assertEqual(form.discount_value, 0)
