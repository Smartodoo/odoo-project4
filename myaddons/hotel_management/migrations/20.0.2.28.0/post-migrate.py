def migrate(cr, version):
    """Prix du lit fixe (Configuration) à la place du « Prix lit » des types de
    chambre : repris du plus petit prix lit renseigné sur les types (colonne
    conservée en base), si la société n'en a pas encore."""
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'hotel_room_type' AND column_name = 'bed_price'
    """)
    if not cr.fetchone():
        return
    cr.execute("""
        UPDATE res_company
           SET hotel_bed_price = (SELECT MIN(bed_price) FROM hotel_room_type
                                   WHERE active AND bed_price > 0)
         WHERE COALESCE(hotel_bed_price, 0) = 0
           AND EXISTS (SELECT 1 FROM hotel_room_type WHERE active AND bed_price > 0)
    """)
