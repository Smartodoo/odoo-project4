from odoo import _, api, fields, models


class HotelRoomType(models.Model):
    _name = 'hotel.room.type'
    _description = "Type de chambre"
    _order = 'sequence, name'

    name = fields.Char(string="Type", required=True, translate=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Code")
    # Prix de la location PAR CHAMBRE (le type n'est choisi que dans ce cas ;
    # la location par lit a un prix fixe : Configuration > Prix du lit / nuit)
    room_price = fields.Monetary(
        string="Prix chambre / nuit", currency_field='currency_id',
        help="Prix d'une nuit pour une chambre entière réservée avec ce type.")
    currency_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)
    capacity = fields.Integer(
        string="Capacité (personnes)",
        help="Facultatif. Nombre maximum de personnes autorisé pour ce type "
             "(ex. Double = 2) : une réservation avec ce type ne peut pas "
             "dépasser ce nombre de personnes. Vide : pas de limite.")
    amenity_ids = fields.Many2many('hotel.amenity', string="Équipements")
    description = fields.Text(string="Description")
    image = fields.Image(string="Photo")
    active = fields.Boolean(default=True)
    reservation_count = fields.Integer(
        string="Nb réservations", compute='_compute_reservation_count')

    _capacity_non_negative = models.Constraint(
        'CHECK(capacity IS NULL OR capacity >= 0)',
        "La capacit\u00e9 d'un type de chambre ne peut pas \u00eatre n\u00e9gative.",
    )
    _prices_non_negative = models.Constraint(
        'CHECK(room_price >= 0)',
        "Le prix d'un type de chambre ne peut pas \u00eatre n\u00e9gatif.",
    )

    @api.model
    def _hotel_cheapest(self, booking_type):
        """Type actif le moins cher ayant un prix chambre. Location par lit :
        aucun type (prix du lit fixe, cf. _hotel_min_price)."""
        if booking_type == 'bed':
            return self.browse()
        types = self.search([('room_price', '>', 0)])
        return types.sorted(lambda t: (t.room_price, t.sequence, t.id))[:1]

    @api.model
    def _hotel_min_price(self, booking_type):
        if booking_type == 'bed':
            return self.env.company.hotel_bed_price or 0.0
        return self._hotel_cheapest(booking_type).room_price or 0.0

    def _compute_reservation_count(self):
        groups = self.env['hotel.reservation']._read_group(
            [('room_type_id', 'in', self.ids)], ['room_type_id'], ['__count'])
        mapping = {room_type.id: count for room_type, count in groups}
        for rec in self:
            rec.reservation_count = mapping.get(rec.id, 0)

    def action_view_reservations(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'hotel.reservation',
            'view_mode': 'list,form',
            'domain': [('room_type_id', '=', self.id)],
            'context': {'default_room_type_id': self.id},
        }

    def _website_cards(self, rooms):
        """Données des cartes « types de chambre » de la page d'accueil : les
        types ayant un prix chambre ; capacité = plus grande chambre publiée."""
        amenities = self.env['hotel.amenity'].search([('website_home', '=', True)])
        room_with_image = rooms.filtered('image')[:1]
        capacity = max(rooms.mapped('capacity') or [0])
        cards = []
        for rtype in self.filtered('room_price'):
            if rtype.with_context(bin_size=True).image:
                image_url = '/web/image/hotel.room.type/%s/image' % rtype.id
            elif room_with_image:
                image_url = '/web/image/hotel.room/%s/image' % room_with_image.id
            else:
                image_url = False
            cards.append({
                'type': rtype,
                'image_url': image_url,
                'price': rtype.room_price,
                'per_bed': False,
                'capacity': capacity,
                'amenities': (rtype.amenity_ids & amenities or amenities._website_common_to(rooms))[:5],
            })
        return cards
