"""Exemple complet d'utilisation du paquet samsungs8."""

import time

import samsungs8

IP_TELEPHONE = "192.168.1.42"
CLE_API = "MA_CLE_API"


def main() -> None:
    with samsungs8.connecter(IP_TELEPHONE, CLE_API, port=8080) as tel:
        # 1. État système
        print("État système :", tel.systeme)

        # 2. Capteurs en mode snapshot ponctuel (sans flux continu)
        print("Accéléromètre (snapshot) :", tel.accelerometre)
        print("GPS (snapshot) :", tel.gps)

        # 3. Capteurs en temps réel (Thread + Watchdog automatique)
        tel.capteurs.activer()
        try:
            for _ in range(5):
                print(
                    "Live -> gyro:",
                    tel.gyroscope,
                    "| accel:",
                    tel.accelerometre,
                    "| lumiere:",
                    tel.lumiere,
                    "| proximite:",
                    tel.proximite,
                    "| barometre:",
                    tel.barometre,
                    "| magnetometre:",
                    tel.magnetometre,
                )
                time.sleep(0.2)
        finally:
            tel.capteurs.desactiver()

        # 4. Actions rapides
        tel.reveiller()
        tel.luminosite(180)
        tel.volume(70, canal="media")
        tel.flash(True)
        time.sleep(0.3)
        tel.flash(False)
        tel.vibrer(500)
        tel.bip(freq=880, duree=300)
        tel.parler("Système opérationnel", vitesse=1.0, ton=1.0, langue="fr-FR")

        # 5. Écran
        tel.toast("Script connecté")
        tel.afficher(
            titre="ALERTE",
            message="Capteur porte ouvert",
            duree=10,
            fond="#110000",
            texte="#FF4444",
        )
        time.sleep(2)
        tel.effacer_ecran()

        # 6. Caméra : photo et flux vidéo MJPEG
        tel.photo("photo.jpg", camera="back")
        jpeg_bytes = tel.photo(None, camera="front")
        print(f"Photo frontale reçue en mémoire : {len(jpeg_bytes)} octets")

        # Parcours de quelques frames du flux MJPEG (OpenCV ou bytes JPEG)
        for index, frame in enumerate(tel.video_flux(camera="back")):
            print(f"Frame #{index + 1} reçue ({type(frame).__name__})")
            if index >= 4:
                break

        # 7. Audio
        tel.enregistrer_audio("micro.m4a", duree=5)
        tel.jouer_audio("http://192.168.1.10:8000/alerte.mp3")
        # Ou fichier local : tel.jouer_audio("son.mp3")
        time.sleep(1)
        tel.stopper_audio()

        # 8. SMS & Notifications
        tel.envoyer_sms("+33600000000", "Test depuis Python")
        print("Derniers SMS :", tel.lire_sms(limite=10))
        print("Notifications :", tel.notifications())

        # 9. Presse-papier
        print("Presse-papier actuel :", tel.presse_papier)
        tel.presse_papier = "Copié depuis Python"

        # 10. Fichiers
        print("Contenu /Download :", tel.fichiers.lister("/Download"))
        # tel.fichiers.envoyer("local.txt", "/Download/local.txt")
        # tel.fichiers.telecharger("/Download/local.txt", "recup.txt")

        # 11. Shell
        resultat = tel.shell("uname -a")
        print("Shell :", resultat)


if __name__ == "__main__":
    main()
