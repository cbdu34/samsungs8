"""Gestion des capteurs en mode snapshot et flux continu (Watchdog 15s)."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .client import SamsungS8


_ALIASES_CAPTEURS: dict[str, tuple[str, ...]] = {
    "gyroscope": ("gyroscope", "gyro"),
    "accelerometre": ("accelerometer", "accelerometre"),
    "lumiere": ("light", "lumiere"),
    "proximite": ("proximity", "proximite"),
    "barometre": ("pressure", "barometer", "barometre"),
    "magnetometre": ("magnetic_field", "magnetometer", "magnetometre"),
}


class GestionnaireCapteurs:
    """Pilote la lecture ponctuelle (/sensors/snapshot) et continue (/sensors/live).

    En mode continu, un thread d'arrière-plan silencieux interroge régulièrement
    ``GET /sensors/live`` afin de maintenir actif le Watchdog de 15 secondes
    du serveur Android et de conserver les dernières mesures en mémoire.
    """

    def __init__(self, client: SamsungS8, intervalle_defaut: float = 0.1) -> None:
        self._client = client
        self._intervalle_defaut = intervalle_defaut
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._donnees: dict[str, Any] | None = None
        self._derniere_erreur: Exception | None = None
        self._actif = False

    @property
    def actif(self) -> bool:
        """Indique si le flux continu des capteurs est actif."""
        with self._lock:
            return self._actif

    @property
    def derniere_erreur(self) -> Exception | None:
        """Dernière erreur rencontrée par le thread de polling, le cas échéant."""
        with self._lock:
            return self._derniere_erreur

    @property
    def donnees(self) -> dict[str, Any]:
        """Retourne le dictionnaire complet des capteurs (cache live ou snapshot)."""
        if self.actif:
            with self._lock:
                if self._donnees is not None:
                    return dict(self._donnees)
            return self._lire_live()
        return self.snapshot()

    def activer(self, intervalle: float | None = None) -> None:
        """Démarre le flux continu des capteurs et le thread de maintien Watchdog."""
        delai = self._intervalle_defaut if intervalle is None else float(intervalle)
        if delai <= 0:
            raise ValueError("L'intervalle de rafraîchissement doit être supérieur à 0.")

        with self._lock:
            if self._actif:
                return

        self._client._requete_json("POST", "/sensors/stream", json={"action": "start"})

        # Lecture initiale pour que les propriétés soient immédiatement disponibles
        initial: dict[str, Any] | None = None
        try:
            initial = self._client._requete_json("GET", "/sensors/live", timeout=5.0)
        except Exception:
            initial = None

        with self._lock:
            self._donnees = initial
            self._derniere_erreur = None
            self._stop_event.clear()
            self._actif = True
            self._thread = threading.Thread(
                target=self._boucle_lecture,
                args=(delai,),
                name="samsungs8-capteurs",
                daemon=True,
            )
            self._thread.start()

    def desactiver(self) -> None:
        """Arrête le thread d'arrière-plan et coupe le flux matériel sur le S8."""
        self._stop_event.set()

        with self._lock:
            thread = self._thread
            self._thread = None
            self._actif = False

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

        self._client._requete_json("POST", "/sensors/stream", json={"action": "stop"})

    def snapshot(self) -> dict[str, Any]:
        """Effectue une capture ponctuelle via ``GET /sensors/snapshot``."""
        return self._client._requete_json(
            "GET",
            "/sensors/snapshot",
            timeout=self._client.timeout_bloquant,
        )

    def lire_capteur(self, nom_fr: str) -> Any:
        """Retourne la valeur d'un capteur depuis le cache live ou via snapshot."""
        payload = self.donnees
        return self._extraire_capteur(payload, nom_fr)

    def _lire_live(self) -> dict[str, Any]:
        data = self._client._requete_json("GET", "/sensors/live", timeout=5.0)
        with self._lock:
            self._donnees = data
            self._derniere_erreur = None
        return dict(data)

    def _boucle_lecture(self, intervalle: float) -> None:
        while not self._stop_event.is_set():
            try:
                data = self._client._requete_json("GET", "/sensors/live", timeout=5.0)
                with self._lock:
                    self._donnees = data
                    self._derniere_erreur = None
            except Exception as exc:
                with self._lock:
                    self._derniere_erreur = exc
            if self._stop_event.wait(intervalle):
                break

    @staticmethod
    def _extraire_capteur(payload: dict[str, Any], nom_fr: str) -> Any:
        if not isinstance(payload, dict):
            return None

        sensors = payload.get("sensors")
        sensors_dict = sensors if isinstance(sensors, dict) else {}

        if nom_fr == "gps":
            if "gps" in payload:
                return payload["gps"]
            return sensors_dict.get("gps")

        aliases = _ALIASES_CAPTEURS.get(nom_fr, (nom_fr,))
        for cle in aliases:
            if cle in sensors_dict:
                return sensors_dict[cle]
        for cle in aliases:
            if cle in payload:
                return payload[cle]
        return None
