# projet4 - Odoo 20 (CE)

Addons custom du projet 4, en **Odoo 20 Community**.
Migré depuis Odoo 17 le 2026-11-10 (données migrées 17 → 18 → 19 → 20 via OpenUpgrade + scripts maison).
La dernière version Odoo 17 est conservée dans la branche **`odoo17`**.

## Informations du projet

- **Version Odoo :** 20 (Community)
- **Instance serveur :** `projet420` (PostgreSQL 18, port 5433)
- **Bases :**
  - `base1` — port HTTP 8120 / websocket 7120
  - `base2` (Auberge) — port HTTP 8121 / websocket 7121 — https://auberge.smartodoo.com
- **Utilisateur base de données :** `projet420`
- **Mot de passe maître :** voir `admin_passwd` dans `.odoo/odoo-base1.conf` / `.odoo/odoo-base2.conf` (non versionné)

## Modules (`myaddons/`)

| Module | Rôle |
|---|---|
| `hotel_management` | Auberge : chambres, lits, réservations, paiements, ménage, travaux, site de réservation |
| `custom_project` | Projets / sous-traitants / situations |
| `Purchase_custom` | Achats et versements fournisseurs |
| `HR_customization` | Personnalisations contacts / RH |
| `sinistre` | Sinistres et parc automobile |
| `vente_personalisation` | Personnalisations ventes et rapports |
| `custom_groups`, `hide_menu_user`, `purchase_report_preview_ldtech` | Utilitaires |
| `sh_entmate_theme` | Thème backend |
| `zk_attendance` | Pointeuse ZKTeco K50 Pro → Présences (pointages bruts, ID pointeuse sur l'employé, script relais) |

## Développement

Le code cible **Odoo 20** : vues `list` (plus `tree`), `<chatter/>`, templates kanban `card`,
`t-out` (plus `t-esc`), `ir.access.csv`, groupes via `res.groups.privilege`, OWL 3 (`this.` dans
les templates), états de paiement `paid` / `reconciled`.

## Pointeuse ZKTeco (`zk_attendance`)

Importe les pointages d'une pointeuse **ZKTeco K50 Pro** dans les **Présences** Odoo
(`hr.attendance`). Librairie Python : **pyzk** (protocole ZKTeco, port 4370).

### Architecture retenue (auberge)

L'Odoo de l'auberge est hébergé : le serveur ne peut pas joindre la pointeuse, qui est sur
le réseau local. Un PC de l'auberge sert de relais :

```
Pointeuse ──câble RJ45──> PC de l'auberge ──internet──> Serveur Odoo
                          (relais_pointeuse.py, toutes les 10 min)
```

Le relais lit toute la mémoire de la pointeuse et l'envoie à Odoo par l'API JSON-2
(`biometric.device.rpc_push_punches`). Odoo ignore les pointages déjà reçus.

### Contenu du module

- **Présences → Configuration → Pointeuses** (`biometric.device`) : IP, port, Comm Key,
  fuseau horaire, méthode (`relay` = script relais, par défaut / `direct` = Odoo lit la
  pointeuse via l'action planifiée, seulement si Odoo est sur le même réseau).
- **Présences → Gestion → Pointages bruts** (`biometric.punch`) : chaque pointage reçu, avec
  son état (à traiter, traité, ignoré, à vérifier) et un bouton « Retraiter ».
- Champ **« ID pointeuse »** (`device_user_id`) sur la fiche employé : doit être égal à
  l'« ID utilisateur » saisi dans la pointeuse.
- Entrée / sortie : mode « Alterner » par défaut (1er pointage = arrivée, suivant = départ).
  La K50 Pro renvoie le code touche 4 pour tous les pointages, le mode « Suivre la touche »
  n'est donc pas utilisable avec elle.
- Doubles pointages à moins de 2 min ignorés ; présence ouverte depuis plus de 16 h fermée
  à 0 h avec une remarque, pour que les RH la corrigent.

### Script relais (`myaddons/zk_attendance/relais/`)

- `relais_pointeuse.py` : lit la pointeuse et envoie les pointages à Odoo.
- `relais.ini.exemple` : modèle de configuration à copier en `relais.ini`.
- `relais.ini` contient la clé API : **non versionné** (`.gitignore`), à ne jamais partager.

Sur le PC relais : installer Python 3 et `pip install pyzk`, remplir `relais.ini`, puis
planifier le script toutes les 10 minutes (crontab sous Linux, Planificateur de tâches sous
Windows).

### Pièges Odoo 20 rencontrés

- Droits d'accès : `security/ir.access.csv` (colonnes `id,name,model_id,group_id/id,operation,domain`,
  opérations `crud`, `ru`, `r`…). L'ancien `ir.model.access.csv` provoque
  `KeyError: 'ir.model.access'` à l'installation.
- Clé API pour l'API JSON-2 : elle doit avoir le scope **`rpc`**. C'est le cas d'une clé créée
  depuis Préférences → Sécurité du compte → Nouvelle clé API.

### Journal — 2026-12-08

1. **Pointeuse identifiée** : ZKTeco K50 Pro, firmware Ver 6.60 (13/04/2022), n° de série
   non publié (voir la fiche de la pointeuse dans Odoo), port TCP 4370, Comm Key 0.
2. **Réseau de test** (câble direct pointeuse ↔ PC de dev, le WiFi reste pour internet) :
   - PC : profil NetworkManager `pointeuse` sur `enp0s31f6`, IP fixe `192.168.50.1/24`,
     jamais route par défaut :
     `nmcli con add type ethernet ifname enp0s31f6 con-name pointeuse ipv4.method manual ipv4.addresses 192.168.50.1/24 ipv4.never-default yes ipv6.method disabled autoconnect yes`
     (pour annuler : `nmcli con delete pointeuse`).
   - Pointeuse (Menu → Comm. → Ethernet) : IP `192.168.50.201`, masque `255.255.255.0`,
     passerelle (« Portail ») `192.168.50.1`, DHCP non, port 4370.
3. **Test de lecture** avec pyzk : connexion TCP OK, heure de la pointeuse = heure du PC.
4. **Employés enregistrés dans la pointeuse** (profil « Utilisateur normal », empreinte) :
   1 Lina, 2 Nawal, 3 Amar. 3 pointages d'essai lus correctement.
5. **Module `zk_attendance` écrit et installé** sur la base locale `auberge20`
   (corrections Odoo 20 : `ir.access.csv`, scope `rpc` de la clé API).
6. **Données de test dans `auberge20`** : employés « Lina / Nawal / Amar (test pointeuse) »
   (ID pointeuse 1 / 2 / 3), fiche « Pointeuse K50 Pro » (id 1, fuseau Africa/Algiers, mode
   relais), utilisateur technique `relais.pointeuse` (Présences : Administrateur) avec clé API.
7. **Test du relais** : 3 pointages lus → 3 présences créées à la bonne heure ; 2ᵉ passage :
   0 nouveau pointage (pas de doublon).

**Reste à faire :**
- Tester les départs (2ᵉ pointage → présence fermée).
- Commit du module.
- Déploiement : installer le module (et pyzk) sur le serveur de l'auberge, créer l'utilisateur
  relais et sa clé API, créer la fiche pointeuse, installer le relais sur le PC de l'auberge
  (Windows ou Linux : à confirmer) et le planifier toutes les 10 minutes.
