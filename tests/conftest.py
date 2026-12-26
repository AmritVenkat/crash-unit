import os
import pathlib
import tempfile

# A test crash must never ring a real phone: keep the app alert code away from the one in data/.
os.environ["CS_APP_ALERTS_FILE"] = str(pathlib.Path(tempfile.mkdtemp(prefix="cg-test-")) / "app_alerts.txt")
os.environ.pop("CS_APP_TOPIC", None)
