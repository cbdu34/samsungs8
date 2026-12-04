"""Client principal orienté objet pour piloter le serveur REST du Samsung Galaxy S8."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

import requests

from .capteurs import GestionnaireCapteurs


TIMEOUT_DEFAUT = 10.0
TIMEOUT_BLOQUANT = 20.0


class SamsungS8Error(Exception):
    """Erreur de base levée par le paquet samsungs8."""


class AuthentificationError(SamsungS8Error):
    """Levée lorsque la clé API (X-API-Key) est absente ou refusée (HTTP 401/403)."""


class ConnexionError(SamsungS8Error):
    """Levée lors d'une erreur réseau ou d'un dépassement de délai (timeout)."""


class RequeteError(SamsungS8Error):
    """Levée lorsque le serveur Android renvoie une erreur HTTP 4xx/5xx."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        reponse: requests.Response | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.reponse = reponse


class GestionnaireFichiers:
    """Opérations sur les fichiers du Samsung Galaxy S8."""

    def __init__(self, client: SamsungS8) -> None:
        self._client = client

    def lister(self, chemin: str = "/") -> Any:
        """Liste les fichiers et dossiers présents dans ``chemin``."""
        return self._client._requete_json("GET", "/files/list", params={"path": chemin})

    def envoyer(
        self,
        source_locale: str | Path,
        destination_distante: str,
    ) -> Any:
        """Envoie un fichier local vers ``destination_distante`` sur le S8."""
        fichier = Path(source_locale)
        if not fichier.is_file():
            raise FileNotFoundError(f"Fichier local introuvable : {fichier}")

        with fichier.open("rb") as f:
            return self._client._requete_json(
                "POST",
                "/files/upload",
                headers={"Content-Type": "application/octet-stream"},
                params={"path": destination_distante},
                data=f,
                timeout=self._client.timeout_bloquant,
            )

    def telecharger(
        self,
        source_distante: str,
        destination_locale: str | Path | None = None,
    ) -> Path | bytes:
        """Télécharge un fichier depuis le S8 (vers un fichier local ou en bytes)."""
        reponse = self._client._requete(
            "GET",
            "/files/download",
            params={"path": source_distante},
            timeout=self._client.timeout_bloquant,
        )
        return _sauvegarder_ou_bytes(reponse.content, destination_locale)


class SamsungS8:
    """Interface Python orientée objet pour le serveur REST du Samsung Galaxy S8."""

    def __init__(
        self,
        ip: str,
        cle: str,
        port: int = 8080,
        *,
        timeout: float = TIMEOUT_DEFAUT,
        timeout_bloquant: float = TIMEOUT_BLOQUANT,
    ) -> None:
        if not ip or not ip.strip():
            raise ValueError("L'adresse IP ou l'URL du téléphone ne peut pas être vide.")
        if not cle:
            raise ValueError("La clé API ne peut pas être vide.")

        self.base_url = _construire_base_url(ip, port)
        self.timeout = float(timeout)
        self.timeout_bloquant = float(timeout_bloquant)

        self._session = requests.Session()
        self._session.headers.update({"X-API-Key": cle})

        self.capteurs = GestionnaireCapteurs(self)
        self.fichiers = GestionnaireFichiers(self)
        self._camera_stream_actif = False
        self._ferme = False

    def __enter__(self) -> SamsungS8:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.fermer()

    def fermer(self) -> None:
        """Coupe proprement les flux actifs (capteurs, caméra) et ferme la session HTTP."""
        if self._ferme:
            return

        if self.capteurs.actif:
            try:
                self.capteurs.desactiver()
            except SamsungS8Error:
                pass

        if self._camera_stream_actif:
            try:
                self._requete_json("POST", "/camera/stream", json={"action": "stop"})
            except SamsungS8Error:
                pass
            finally:
                self._camera_stream_actif = False

        self._session.close()
        self._ferme = True

    def _requete(
        self,
        methode: str,
        route: str,
        *,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> requests.Response:
        url = f"{self.base_url}{route}"
        delai = self.timeout if timeout is None else timeout

        try:
            reponse = self._session.request(methode, url, timeout=delai, **kwargs)
        except requests.Timeout as exc:
            raise ConnexionError(
                f"Dépassement du délai ({delai}s) lors de l'appel à {route}."
            ) from exc
        except requests.RequestException as exc:
            raise ConnexionError(
                f"Erreur réseau lors de l'appel à {url} : {exc}"
            ) from exc

        if reponse.status_code in (401, 403):
            raise AuthentificationError(
                f"Authentification refusée par le S8 (HTTP {reponse.status_code}). "
                "Vérifiez votre X-API-Key."
            )
        if reponse.status_code >= 400:
            raise RequeteError(
                f"Erreur HTTP {reponse.status_code} sur {route} : {reponse.text}",
                status_code=reponse.status_code,
                reponse=reponse,
            )
        return reponse

    def _requete_json(
        self,
        methode: str,
        route: str,
        *,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> Any:
        reponse = self._requete(methode, route, timeout=timeout, **kwargs)
        if not reponse.content:
            return {}
        try:
            return reponse.json()
        except ValueError:
            return {"text": reponse.text}

    # --- État système & Capteurs ---

    @property
    def systeme(self) -> dict[str, Any]:
        """Retourne l'état système du S8 (batterie, RAM, stockage, Wi-Fi...)."""
        return self._requete_json("GET", "/system/status")

    @property
    def gyroscope(self) -> Any:
        """Dernière mesure du gyroscope (live si activé, sinon snapshot)."""
        return self.capteurs.lire_capteur("gyroscope")

    @property
    def accelerometre(self) -> Any:
        """Dernière mesure de l'accéléromètre (live si activé, sinon snapshot)."""
        return self.capteurs.lire_capteur("accelerometre")

    @property
    def gps(self) -> Any:
        """Dernières coordonnées GPS (live si activé, sinon snapshot)."""
        return self.capteurs.lire_capteur("gps")

    @property
    def lumiere(self) -> Any:
        """Dernière mesure du capteur de luminosité ambiante."""
        return self.capteurs.lire_capteur("lumiere")

    @property
    def proximite(self) -> Any:
        """Dernière mesure du capteur de proximité."""
        return self.capteurs.lire_capteur("proximite")

    @property
    def barometre(self) -> Any:
        """Dernière mesure de pression atmosphérique (baromètre)."""
        return self.capteurs.lire_capteur("barometre")

    @property
    def magnetometre(self) -> Any:
        """Dernière mesure du magnétomètre."""
        return self.capteurs.lire_capteur("magnetometre")

    # --- Actions rapides ---

    def flash(self, etat: bool = True) -> Any:
        """Allume (True) ou éteint (False) la LED flash du téléphone."""
        return self._requete_json("POST", "/action/flashlight", json={"state": bool(etat)})

    def vibrer(self, duree: int = 500) -> Any:
        """Fait vibrer le téléphone pendant ``duree`` millisecondes."""
        if duree < 0:
            raise ValueError("La durée de vibration doit être positive.")
        return self._requete_json("POST", "/action/vibrate", json={"duration": int(duree)})

    def parler(
        self,
        texte: str,
        vitesse: float = 1.0,
        ton: float = 1.0,
        langue: str = "fr-FR",
    ) -> Any:
        """Lit un texte via la synthèse vocale (TTS) du téléphone."""
        return self._requete_json(
            "POST",
            "/action/tts",
            json={
                "text": texte,
                "pitch": float(ton),
                "speed": float(vitesse),
                "lang": langue,
            },
            timeout=self.timeout_bloquant,
        )

    def bip(self, freq: int = 880, duree: int = 300) -> Any:
        """Émet un bip audio à ``freq`` Hz pendant ``duree`` ms."""
        return self._requete_json(
            "POST",
            "/action/beep",
            json={"freq": int(freq), "duration": int(duree)},
        )

    def volume(self, niveau: int, canal: str = "media") -> Any:
        """Règle le volume (0 à 100) d'un canal (``media``, ``ring``, ``alarm``)."""
        return self._requete_json(
            "POST",
            "/action/volume",
            json={"stream": canal, "level": int(niveau)},
        )

    def luminosite(self, niveau: int) -> Any:
        """Règle la luminosité de l'écran (0 à 255)."""
        return self._requete_json(
            "POST",
            "/action/brightness",
            json={"level": int(niveau)},
        )

    def reveiller(self) -> Any:
        """Réveille l'écran du téléphone."""
        return self._requete_json("POST", "/action/wake")

    # --- Écran ---

    def afficher(
        self,
        titre: str = "",
        message: str = "",
        duree: int = 10,
        fond: str = "#000000",
        texte: str = "#FFFFFF",
    ) -> Any:
        """Réveille l'écran et affiche un message plein écran."""
        return self._requete_json(
            "POST",
            "/screen/display",
            json={
                "title": titre,
                "body": message,
                "bg_color": fond,
                "text_color": texte,
                "duration": int(duree),
            },
        )

    def effacer_ecran(self) -> Any:
        """Ferme immédiatement l'affichage plein écran."""
        return self._requete_json("POST", "/screen/clear")

    def toast(self, texte: str) -> Any:
        """Affiche une notification Toast discrète à l'écran."""
        return self._requete_json("POST", "/screen/toast", json={"text": texte})

    # --- Caméra & Audio ---

    def photo(
        self,
        chemin: str | Path | None = None,
        camera: str = "back",
    ) -> Path | bytes:
        """Prend une photo silencieuse (``back`` ou ``front``).

        Sauvegarde directement l'image si ``chemin`` est fourni, sinon retourne
        les octets JPEG bruts.
        """
        reponse = self._requete(
            "GET",
            "/camera/snap",
            params={"lens": camera},
            timeout=self.timeout_bloquant,
        )
        return _sauvegarder_ou_bytes(reponse.content, chemin)

    def video_flux(
        self,
        camera: str = "back",
        *,
        decoder: bool = True,
    ) -> Iterator[Any]:
        """Générateur vidéo MJPEG depuis la caméra du S8.

        Démarre ``/camera/stream``, lit le flux ``/camera/mjpeg`` et décode
        chaque image JPEG avec OpenCV si disponible (sinon retourne les bytes
        JPEG bruts). Coupe toujours le flux caméra dans un bloc ``finally``.
        """
        cv2_mod, np_mod = _charger_opencv() if decoder else (None, None)

        self._requete_json(
            "POST",
            "/camera/stream",
            json={"action": "start", "lens": camera},
        )
        self._camera_stream_actif = True

        stream: requests.Response | None = None
        try:
            stream = self._requete(
                "GET",
                "/camera/mjpeg",
                stream=True,
                timeout=self.timeout_bloquant,
            )
            buf = b""
            for chunk in stream.iter_content(chunk_size=4096):
                if not chunk:
                    continue
                buf += chunk
                while True:
                    start = buf.find(b"\xff\xd8")
                    if start == -1:
                        # Garde uniquement le dernier octet au cas où 0xff termine le buffer
                        buf = buf[-1:] if buf.endswith(b"\xff") else b""
                        break
                    if start > 0:
                        buf = buf[start:]
                    end = buf.find(b"\xff\xd9", 2)
                    if end == -1:
                        break
                    jpg = buf[: end + 2]
                    buf = buf[end + 2 :]

                    if cv2_mod is not None and np_mod is not None:
                        frame = cv2_mod.imdecode(
                            np_mod.frombuffer(jpg, dtype=np_mod.uint8),
                            cv2_mod.IMREAD_COLOR,
                        )
                        if frame is not None:
                            yield frame
                    else:
                        yield jpg
        finally:
            if stream is not None:
                stream.close()
            if self._camera_stream_actif and not self._ferme:
                try:
                    self._requete_json("POST", "/camera/stream", json={"action": "stop"})
                except SamsungS8Error:
                    pass
                finally:
                    self._camera_stream_actif = False

    def enregistrer_audio(
        self,
        chemin: str | Path | None = None,
        duree: int = 5,
    ) -> Path | bytes:
        """Enregistre le microphone pendant ``duree`` secondes (.m4a)."""
        if duree <= 0:
            raise ValueError("La durée d'enregistrement doit être supérieure à 0.")
        timeout = max(self.timeout_bloquant, float(duree) + 10.0)
        reponse = self._requete(
            "POST",
            "/audio/record",
            json={"duration": int(duree)},
            timeout=timeout,
        )
        return _sauvegarder_ou_bytes(reponse.content, chemin)

    def jouer_audio(self, source: str | Path) -> Any:
        """Joue un fichier audio local (upload binaire) ou une URL HTTP(S)."""
        if isinstance(source, str) and source.lower().startswith(("http://", "https://")):
            return self._requete_json("POST", "/audio/play", json={"url": source})

        fichier = Path(source)
        if not fichier.is_file():
            raise FileNotFoundError(f"Fichier audio introuvable : {fichier}")

        with fichier.open("rb") as f:
            return self._requete_json(
                "POST",
                "/audio/play",
                headers={"Content-Type": "application/octet-stream"},
                data=f,
                timeout=self.timeout_bloquant,
            )

    def stopper_audio(self) -> Any:
        """Stoppe la lecture audio en cours."""
        return self._requete_json("POST", "/audio/stop")

    # --- SMS, Notifications, Presse-papier & Shell ---

    def envoyer_sms(self, numero: str, message: str) -> Any:
        """Envoie un SMS au ``numero`` spécifié."""
        return self._requete_json(
            "POST",
            "/sms/send",
            json={"phone": numero, "message": message},
        )

    def lire_sms(self, limite: int = 10) -> Any:
        """Retourne les ``limite`` derniers SMS reçus."""
        return self._requete_json("GET", "/sms/list", params={"limit": int(limite)})

    def notifications(self) -> Any:
        """Retourne la liste des notifications actives sur le téléphone."""
        return self._requete_json("GET", "/notifications")

    @property
    def presse_papier(self) -> Any:
        """Lit le contenu du presse-papier du S8."""
        data = self._requete_json("GET", "/clipboard")
        if isinstance(data, dict):
            for cle in ("text", "content", "clipboard"):
                if cle in data:
                    return data[cle]
        return data

    @presse_papier.setter
    def presse_papier(self, valeur: str) -> None:
        """Écrit une chaîne dans le presse-papier du S8."""
        self._requete_json("POST", "/clipboard", json={"text": str(valeur)})

    def shell(self, commande: str) -> Any:
        """Exécute une commande shell sur le S8 (timeout bloquant 20s)."""
        return self._requete_json(
            "POST",
            "/execute/shell",
            params={"command": commande},
            timeout=self.timeout_bloquant,
        )


def connecter(
    ip: str,
    cle: str,
    port: int = 8080,
    *,
    timeout: float = TIMEOUT_DEFAUT,
    timeout_bloquant: float = TIMEOUT_BLOQUANT,
) -> SamsungS8:
    """Crée et retourne une instance connectée de :class:`SamsungS8`."""
    return SamsungS8(
        ip=ip,
        cle=cle,
        port=port,
        timeout=timeout,
        timeout_bloquant=timeout_bloquant,
    )


def _construire_base_url(ip: str, port: int) -> str:
    brut = ip.strip().rstrip("/")
    if brut.startswith(("http://", "https://")):
        parsed = urlparse(brut)
        if parsed.port is None and ":" not in parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}:{port}{parsed.path}".rstrip("/")
        return brut
    return f"http://{brut}:{port}"


def _sauvegarder_ou_bytes(contenu: bytes, chemin: str | Path | None) -> Path | bytes:
    if chemin is None:
        return contenu
    cible = Path(chemin)
    if cible.parent and not cible.parent.exists():
        cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_bytes(contenu)
    return cible


def _charger_opencv() -> tuple[Any, Any]:
    try:
        import cv2  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]

        return cv2, np
    except ImportError:
        return None, None
