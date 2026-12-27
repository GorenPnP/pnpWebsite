""" enum for SkilltreeEntry"""
skilltreeentry_enum = [
    ('a', 'AP'),
    ('f', 'FP'),
    ('F', 'FG'),
    ('p', 'SP'),
    ('i', 'IP'),
    ('t', 'TP'),

    ('z', 'Zauber-Upgradepunkt/e'),

    ('v', 'neuer Vorteil'),
    ('n', 'neuer Nachteil'),

    ('s', 'neue Spezialfertigkeit'),
    ('w', 'neue Wissensfertigkeit'),
    ('S', 'WP in Spezialfertigkeit'),
    ('W', 'WP in Wissensfertigkeit'),

    ('B', 'Bonus in Fertigkeit'),

    ('A', 'Crit-Angriff'),
    ('V', 'Crit-Verteidigung'),
    ('K', 'körperliche HP'),
    ('G', 'geistige HP'),
    ('k', 'HP Schaden waff. Kampf'),

    ('I', 'Initiative fix'),
    ('r', 'physische Reaktion'),
    ('N', 'physischer Widerstand'),
    ('T', 'astrale Reaktion'),

    ('h', 'magisches Item'),

    ('R', 'Roleplay-Text'),
]


teil_erstellung_enum = [
    ("i", "immer"),
    ("e", "in Erstellung"),
    ("n", "nicht Erstelllung"),
    ("g", "gar nicht")
]

talent_enum = [
    ('k', 'Kampfkunst'),
    ('g', 'Geistig'),
    ('m', 'Magisch'),
    ('a', 'Kampfmagisch'),
    ('u', 'Support'),
    ('o', 'Sozial'),
    ('w', 'Schwächend'),
    ('p', 'Gameplay'),
    ('v', 'Verteidigung'),
]

gruppen_enum = [
    ('a', 'Athletiker'),
    ('b', 'Gelehrter'),
    ('c', 'Weiser'),
    ('d', 'Akrobat'),
    ('e', 'Tank'),
    ('f', 'Heiler'),
    ('g', 'Techniker'),
    ('h', 'Dieb'),
    ('i', 'Händler'),
    ('j', 'Zauberer'),
    ('k', 'Hexer'),
    ('l', 'Metamagier'),
    ('m', 'Selbstkenner'),
    ('n', 'Schütze'),
    ('o', 'Artillerist'),
    ('p', 'Barbar'),
    ('q', 'Ritter'),
]

item_location_enum = [
    ('a', 'mitgenommen und aktiv'),
    ('i', 'mitgenommen und nicht aktiv'),
    ('h', 'nicht mitgenommen'),
]