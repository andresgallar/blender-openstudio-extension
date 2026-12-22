"""Download the OpenStudio SDK wheel the extension bundles (see src/blender_manifest.toml).

Run before `blender --command extension build --split-platforms --source-dir src`.
The wheel comes unmodified from PyPI and is checked against its published SHA-256.
"""

import hashlib
import os
import urllib.request

WHEELS = {
    "openstudio-3.11.0-cp313-cp313-win_amd64.whl": (
        "https://files.pythonhosted.org/packages/fc/75/7f6bf6f992dc83bb541261024592ee2a2068127b50c63f21d867b675de5d/"
        "openstudio-3.11.0-cp313-cp313-win_amd64.whl",
        "c7155acd6b6b917d051d0e929efa4b95a08028b6a3e165af2da2fb761dda1839",
    ),
}

DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "wheels")


def main():
    os.makedirs(DEST, exist_ok=True)
    for name, (url, sha) in WHEELS.items():
        path = os.path.join(DEST, name)
        if not os.path.isfile(path):
            print(f"Downloading {name} ...")
            urllib.request.urlretrieve(url, path)
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        if digest != sha:
            os.remove(path)
            raise SystemExit(f"{name}: SHA-256 mismatch, file removed")
        print(f"{name}: OK")


if __name__ == "__main__":
    main()
