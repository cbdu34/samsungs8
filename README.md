# samsungs8

Paquet Python orienté objet en français pour piloter un Samsung Galaxy S8 équipé du serveur REST Android.

## Installation

```bash
pip install -e .
```

Pour activer le décodage automatique des frames OpenCV dans `video_flux()` :

```bash
pip install -e ".[video]"
```

## Démarrage rapide

```python
import samsungs8

with samsungs8.connecter("192.168.1.42", "MA_CLE_API") as tel:
    print(tel.systeme)
    tel.flash(True)
    tel.parler("Système opérationnel")
    tel.flash(False)
```

Le gestionnaire de contexte `with` coupe automatiquement les flux actifs (capteurs continus et caméra MJPEG) et ferme la session HTTP à la sortie.

## Fonctionnalités

### État système & Capteurs
- `tel.systeme` : état batterie, RAM, stockage, Wi-Fi, luminosité, volumes (`GET /system/status`).
- Mode snapshot automatique : `tel.gyroscope`, `tel.accelerometre`, `tel.gps`, `tel.lumiere`, `tel.proximite`, `tel.barometre`, `tel.magnetometre` appellent `GET /sensors/snapshot` si le flux continu n'est pas actif.
- Mode temps réel avec Watchdog automatique :
  - `tel.capteurs.activer(intervalle=0.1)` : démarre `POST /sensors/stream` (`start`) et maintient un thread silencieux qui interroge `GET /sensors/live` en boucle.
  - Les propriétés capteurs lisent alors instantanément les dernières valeurs en mémoire.
  - `tel.capteurs.desactiver()` : arrête le thread et envoie `POST /sensors/stream` (`stop`).

### Actions rapides
- `tel.flash(True)` / `tel.flash(False)`
- `tel.vibrer(500)`
- `tel.parler("Bonjour", vitesse=1.0, ton=1.0, langue="fr-FR")`
- `tel.bip(freq=880, duree=300)`
- `tel.volume(70, canal="media")` (`"media"`, `"ring"`, `"alarm"`)
- `tel.luminosite(180)` (0 à 255)
- `tel.reveiller()`

### Écran
- `tel.afficher(titre="ALERTE", message="...", duree=10, fond="#110000", texte="#FF4444")`
- `tel.effacer_ecran()`
- `tel.toast("Message discret")`

### Caméra & Audio
- `tel.photo("photo.jpg", camera="back")` (ou `tel.photo(None)` pour récupérer les bytes JPEG)
- `tel.video_flux(camera="back")` : générateur Python (`yield frame`) gérant `/camera/stream` + `/camera/mjpeg`, décodage OpenCV si `[video]` est installé (sinon bytes JPEG), arrêt garanti dans `finally`.
- `tel.enregistrer_audio("micro.m4a", duree=5)`
- `tel.jouer_audio("son.mp3")` ou `tel.jouer_audio("http://192.168.1.10:8000/alerte.mp3")`
- `tel.stopper_audio()`

### SMS, Notifications, Presse-papier, Fichiers & Shell
- `tel.envoyer_sms("+33600000000", "Message")`
- `tel.lire_sms(limite=10)`
- `tel.notifications()`
- `tel.presse_papier` (lecture et écriture : `tel.presse_papier = "nouveau texte"`)
- `tel.fichiers.lister("/Download")`
- `tel.fichiers.envoyer("local.txt", "/Download/local.txt")`
- `tel.fichiers.telecharger("/Download/local.txt", "recup.txt")`
- `tel.shell("uname -a")`

## Gestion des erreurs

Toutes les erreurs héritent de `samsungs8.SamsungS8Error` :
- `AuthentificationError` : clé API absente ou invalide (HTTP 401/403).
- `ConnexionError` : téléphone inaccessible ou timeout dépassé.
- `RequeteError` : autre erreur HTTP renvoyée par le serveur.
