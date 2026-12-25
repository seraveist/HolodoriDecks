"""Run the CI font installer against isolated package and transport fixtures."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not all(shutil.which(tool) for tool in ("bash", "sha256sum")), reason="Linux CI")
@pytest.mark.parametrize("mode,attempts,success", [
    ("installed", 0, True), ("normal", 1, True), ("timeout", 2, True),
    ("offline", 2, False), ("corrupt", 1, False), ("wrong-font", 1, False), ("invalid-index", 0, False),
])
def test_verified_font_download(tmp_path, mode, attempts, success):
    def stub(name, command):
        file = tmp_path / name
        file.write_text("#!/bin/bash\nset -eu\n" + command + "\n")
        file.chmod(0o755)

    stub("sudo", '[[ "$1" == timeout && "$5" == apt-get ]]')
    stub("apt-cache", """
        echo "Filename: pool/main/f/fonts-noto-cjk/fonts-noto-cjk_20240730+repack1-1build1_all.deb"
        if [[ "$MODE" != invalid-index ]]; then echo "SHA256: $DIGEST"; fi
    """)
    stub("curl", """
        echo "$*" >> requests
        [[ "$*" == *"--max-time 60"* && "$*" == *"--connect-timeout 10"* ]]
        if [[ "$MODE" == offline || ("$MODE" == timeout && "$*" == *https://archive.*) ]]; then exit 28; fi
        while [[ "$1" != "-o" ]]; do shift; done
        if [[ "$MODE" == corrupt ]]; then printf broken > "$2"; else printf package > "$2"; fi
    """)
    stub("dpkg-deb", 'mkdir -p "$3/usr/share/fonts" && touch "$3/usr/share/fonts/fixture.ttc"')
    stub("fc-cache", 'test -f "$2/fixture.ttc" && touch installed')
    stub("fc-match", """
        if [[ "$MODE" == installed || ( -e installed && "$MODE" != wrong-font ) ]]; then
          echo "Noto Sans CJK KR"
        else
          echo "DejaVu Sans"
        fi
    """)
    env = {**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"], "MODE": mode,
           "XDG_DATA_HOME": str(tmp_path), "DIGEST": hashlib.sha256(b"package").hexdigest()}
    result = subprocess.run(["bash", ROOT / "scripts/install-ci-fonts.sh"], env=env, cwd=tmp_path,
                            capture_output=True, text=True, timeout=10)
    assert (result.returncode == 0) == success, result
    requests = tmp_path / "requests"
    assert (len(requests.read_text().splitlines()) if requests.exists() else 0) == attempts
    if mode == "corrupt":
        assert not (tmp_path / "installed").exists()
