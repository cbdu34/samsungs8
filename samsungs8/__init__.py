"""Paquet Python orienté objet pour piloter un Samsung Galaxy S8 via son API REST."""

from .capteurs import GestionnaireCapteurs
from .client import (
    AuthentificationError,
    ConnexionError,
    GestionnaireFichiers,
    RequeteError,
    SamsungS8,
    SamsungS8Error,
    connecter,
)

__all__ = [
    "SamsungS8",
    "connecter",
    "GestionnaireCapteurs",
    "GestionnaireFichiers",
    "SamsungS8Error",
    "AuthentificationError",
    "ConnexionError",
    "RequeteError",
]

__version__ = "0.1.0"
