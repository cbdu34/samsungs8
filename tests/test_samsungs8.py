"""Tests unitaires et d'intégration HTTP locale pour le paquet samsungs8."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import samsungs8
from samsungs8 import AuthentificationError, ConnexionError, RequeteError


class _MockState:
    def __init__(self) -> None:
        self.api_key = "CLE_TEST_123"
        self.calls: list[dict] = []
        self.clipboard = "initial"
        self.files: dict[str, bytes] = {"/Download/hello.txt": b"salut s8"}
        self.live_counter = 0
        self.sensor_stream_active = False
        self.camera_stream_active = False
        self.sleep_on_slow = 0.0


def _make_handler(state: _MockState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _check_auth(self) -> bool:
            if self.headers.get("X-API-Key") != state.api_key:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b"Unauthorized")
                return False
            return True

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0"))
            return self.rfile.read(length) if length > 0 else b""

        def _send_json(self, payload, status: int = 200) -> None:
            raw = json.dumps(payload).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except BrokenPipeError:
                pass

        def _send_bytes(self, data: bytes, content_type: str = "application/octet-stream") -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if not self._check_auth():
                return
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            state.calls.append({"method": "GET", "path": parsed.path, "qs": qs})

            if parsed.path == "/system/status":
                self._send_json({"battery": 85, "wifi": "HomeWiFi"})
            elif parsed.path == "/sensors/snapshot":
                if state.sleep_on_slow:
                    time.sleep(state.sleep_on_slow)
                self._send_json(
                    {
                        "sensors": {
                            "accelerometer": [0.1, 0.2, 9.8],
                            "gyroscope": [0.01, 0.02, 0.03],
                            "light": 320.0,
                            "proximity": 5.0,
                            "pressure": 1013.25,
                            "magnetic_field": [20.0, -10.0, 45.0],
                        },
                        "gps": {"lat": 48.8566, "lon": 2.3522},
                    }
                )
            elif parsed.path == "/sensors/live":
                state.live_counter += 1
                self._send_json(
                    {
                        "sensors": {
                            "accelerometer": [float(state.live_counter), 0.0, 9.8],
                            "gyroscope": [0.5, 0.6, 0.7],
                            "light": 123.0,
                            "proximity": 0.0,
                            "barometer": 1012.0,
                            "magnetometer": [1.0, 2.0, 3.0],
                        },
                        "gps": {"lat": 45.0, "lon": 5.0},
                    }
                )
            elif parsed.path == "/camera/snap":
                lens = qs.get("lens", [""])[0]
                self._send_bytes(b"\xff\xd8FAKE_JPEG_" + lens.encode() + b"\xff\xd9", "image/jpeg")
            elif parsed.path == "/camera/mjpeg":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                frames = [
                    b"JUNK\xff\xd9--frame\r\n\xff\xd8FRAME1\xff\xd9--frame\r\n",
                    b"\xff\xd8FRAME2\xff\xd9--frame\r\n\xff\xd8FRAME3\xff\xd9",
                ]
                for chunk in frames:
                    try:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except BrokenPipeError:
                        break
            elif parsed.path == "/sms/list":
                self._send_json({"messages": [{"from": "+336", "body": "ok"}], "limit": int(qs["limit"][0])})
            elif parsed.path == "/notifications":
                self._send_json([{"app": "Messages", "title": "Salut"}])
            elif parsed.path == "/clipboard":
                self._send_json({"text": state.clipboard})
            elif parsed.path == "/files/list":
                self._send_json({"path": qs["path"][0], "entries": ["hello.txt"]})
            elif parsed.path == "/files/download":
                path = qs["path"][0]
                self._send_bytes(state.files[path])
            elif parsed.path == "/erreur500":
                self._send_json({"error": "boom"}, status=500)
            else:
                self._send_json({"error": "not found"}, status=404)

        def do_POST(self) -> None:
            if not self._check_auth():
                return
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            raw = self._read_body()
            ctype = self.headers.get("Content-Type", "")
            payload = json.loads(raw.decode("utf-8")) if raw and "json" in ctype else raw
            state.calls.append(
                {"method": "POST", "path": parsed.path, "qs": qs, "ctype": ctype, "body": payload}
            )

            if parsed.path == "/sensors/stream":
                state.sensor_stream_active = payload["action"] == "start"
                self._send_json({"ok": True})
            elif parsed.path == "/camera/stream":
                state.camera_stream_active = payload["action"] == "start"
                self._send_json({"ok": True})
            elif parsed.path == "/audio/record":
                self._send_bytes(b"M4A_DATA", "audio/mp4")
            elif parsed.path == "/clipboard":
                state.clipboard = payload["text"]
                self._send_json({"ok": True})
            elif parsed.path == "/files/upload":
                state.files[qs["path"][0]] = raw
                self._send_json({"uploaded": len(raw)})
            elif parsed.path == "/execute/shell":
                self._send_json({"stdout": "Linux s8\n", "stderr": "", "exit_code": 0})
            else:
                self._send_json({"ok": True})

    return Handler


class TestSamsungS8(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _MockState()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_auth_error(self) -> None:
        with samsungs8.connecter("127.0.0.1", "MAUVAISE_CLE", port=self.port) as tel:
            with self.assertRaises(AuthentificationError):
                _ = tel.systeme

    def test_http_error_et_timeout(self) -> None:
        with samsungs8.connecter("127.0.0.1", "CLE_TEST_123", port=self.port, timeout_bloquant=0.1) as tel:
            with self.assertRaises(RequeteError) as ctx:
                tel._requete_json("GET", "/erreur500")
            self.assertEqual(ctx.exception.status_code, 500)

            self.state.sleep_on_slow = 0.3
            with self.assertRaises(ConnexionError):
                _ = tel.gyroscope

    def test_systeme_et_capteurs_snapshot_et_live(self) -> None:
        with samsungs8.connecter("127.0.0.1", "CLE_TEST_123", port=self.port) as tel:
            self.assertEqual(tel.systeme["battery"], 85)

            # Mode snapshot automatique
            self.assertEqual(tel.accelerometre, [0.1, 0.2, 9.8])
            self.assertEqual(tel.gyroscope, [0.01, 0.02, 0.03])
            self.assertEqual(tel.gps, {"lat": 48.8566, "lon": 2.3522})
            self.assertEqual(tel.lumiere, 320.0)
            self.assertEqual(tel.proximite, 5.0)
            self.assertEqual(tel.barometre, 1013.25)
            self.assertEqual(tel.magnetometre, [20.0, -10.0, 45.0])

            # Mode live + thread Watchdog
            tel.capteurs.activer(intervalle=0.05)
            self.assertTrue(tel.capteurs.actif)
            self.assertTrue(self.state.sensor_stream_active)
            time.sleep(0.18)
            self.assertGreaterEqual(self.state.live_counter, 2)
            self.assertEqual(tel.barometre, 1012.0)
            self.assertEqual(tel.magnetometre, [1.0, 2.0, 3.0])

        # À la sortie du `with`, le flux capteurs doit être désactivé
        self.assertFalse(tel.capteurs.actif)
        self.assertFalse(self.state.sensor_stream_active)

    def test_actions_rapides_et_ecran(self) -> None:
        with samsungs8.connecter("127.0.0.1", "CLE_TEST_123", port=self.port) as tel:
            tel.flash(True)
            tel.flash(False)
            tel.vibrer(500)
            tel.parler("Bonjour", vitesse=1.1, ton=0.9, langue="fr-FR")
            tel.bip(freq=880, duree=300)
            tel.volume(70, canal="media")
            tel.luminosite(180)
            tel.reveiller()
            tel.afficher(titre="ALERTE", message="Test", duree=10, fond="#110000", texte="#FF4444")
            tel.effacer_ecran()
            tel.toast("Coucou")

        post_calls = [(c["path"], c["body"]) for c in self.state.calls if c["method"] == "POST"]
        self.assertIn(("/action/flashlight", {"state": True}), post_calls)
        self.assertIn(("/action/flashlight", {"state": False}), post_calls)
        self.assertIn(("/action/vibrate", {"duration": 500}), post_calls)
        self.assertIn(
            ("/action/tts", {"text": "Bonjour", "pitch": 0.9, "speed": 1.1, "lang": "fr-FR"}),
            post_calls,
        )
        self.assertIn(("/action/beep", {"freq": 880, "duration": 300}), post_calls)
        self.assertIn(("/action/volume", {"stream": "media", "level": 70}), post_calls)
        self.assertIn(("/action/brightness", {"level": 180}), post_calls)
        self.assertIn(("/action/wake", b""), post_calls)
        self.assertIn(
            (
                "/screen/display",
                {
                    "title": "ALERTE",
                    "body": "Test",
                    "bg_color": "#110000",
                    "text_color": "#FF4444",
                    "duration": 10,
                },
            ),
            post_calls,
        )
        self.assertIn(("/screen/clear", b""), post_calls)
        self.assertIn(("/screen/toast", {"text": "Coucou"}), post_calls)

    def test_camera_audio_fichiers_sms_clipboard_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            with samsungs8.connecter("127.0.0.1", "CLE_TEST_123", port=self.port) as tel:
                # Photo bytes et fichier
                raw_jpg = tel.photo(None, camera="front")
                self.assertEqual(raw_jpg, b"\xff\xd8FAKE_JPEG_front\xff\xd9")

                photo_path = tmp / "sub" / "photo.jpg"
                tel.photo(photo_path, camera="back")
                self.assertEqual(photo_path.read_bytes(), b"\xff\xd8FAKE_JPEG_back\xff\xd9")

                # Flux vidéo MJPEG (bytes sans OpenCV + arrêt garanti dans finally)
                frames = []
                for idx, frame in enumerate(tel.video_flux(camera="back", decoder=False)):
                    frames.append(frame)
                    if idx == 1:
                        break
                self.assertEqual(frames, [b"\xff\xd8FRAME1\xff\xd9", b"\xff\xd8FRAME2\xff\xd9"])
                self.assertFalse(self.state.camera_stream_active)

                # Flux vidéo MJPEG avec OpenCV simulé
                fake_cv2 = types.SimpleNamespace(
                    IMREAD_COLOR=1,
                    imdecode=lambda arr, flag: ("DECODED", bytes(arr)),
                )
                fake_np = types.SimpleNamespace(
                    uint8="uint8",
                    frombuffer=lambda b, dtype=None: b,
                )
                sys.modules["cv2"] = fake_cv2
                sys.modules["numpy"] = fake_np
                try:
                    decoded_frames = list(tel.video_flux(camera="front"))
                    self.assertEqual(len(decoded_frames), 3)
                    self.assertEqual(decoded_frames[0][0], "DECODED")
                finally:
                    sys.modules.pop("cv2", None)
                    sys.modules.pop("numpy", None)

                # Audio enregistrement et lecture (fichier local vs URL)
                rec_path = tmp / "micro.m4a"
                tel.enregistrer_audio(rec_path, duree=5)
                self.assertEqual(rec_path.read_bytes(), b"M4A_DATA")

                local_mp3 = tmp / "son.mp3"
                local_mp3.write_bytes(b"MP3BYTES")
                tel.jouer_audio(local_mp3)
                tel.jouer_audio("http://192.168.1.10:8000/alerte.mp3")
                tel.stopper_audio()

                # SMS, notifications, presse-papier
                tel.envoyer_sms("+33600000000", "Hello")
                self.assertEqual(tel.lire_sms(limite=10)["limit"], 10)
                self.assertEqual(tel.notifications()[0]["app"], "Messages")
                self.assertEqual(tel.presse_papier, "initial")
                tel.presse_papier = "nouveau texte"
                self.assertEqual(tel.presse_papier, "nouveau texte")

                # Fichiers
                self.assertEqual(tel.fichiers.lister("/Download")["entries"], ["hello.txt"])
                up_file = tmp / "local.txt"
                up_file.write_bytes(b"contenu upload")
                tel.fichiers.envoyer(up_file, "/Download/local.txt")
                dl_file = tmp / "recup.txt"
                tel.fichiers.telecharger("/Download/local.txt", dl_file)
                self.assertEqual(dl_file.read_bytes(), b"contenu upload")

                # Shell
                res = tel.shell("uname -a")
                self.assertEqual(res["exit_code"], 0)
                self.assertIn("Linux", res["stdout"])


if __name__ == "__main__":
    unittest.main()
