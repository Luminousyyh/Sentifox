import json
import os
import subprocess
import sys


def test_json_pipe_encoding_is_utf8_even_on_legacy_windows_codepage(tmp_path):
    result = subprocess.run([sys.executable, "-m", "sentifox", "demo", "--count", "1", "--steps", "0", "--json", "--data-dir", str(tmp_path)],
        env={**os.environ, "PYTHONIOENCODING": "cp936"}, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    payload = json.loads(result.stdout.decode("utf-8"))
    assert payload["config"]["keywords"][0] == "品牌"
    assert payload["status"] == "completed"
