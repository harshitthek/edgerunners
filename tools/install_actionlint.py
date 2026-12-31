"""Install only the verified actionlint executable in the local sandbox."""

import hashlib
import io
import platform
import tarfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.7.12"
SHA256 = {
    "darwin_amd64": "5b44c3bc2255115c9b69e30efc0fecdf498fdb63c5d58e17084fd5f16324c644",
    "darwin_arm64": "aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f",
    "linux_amd64": "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
    "linux_arm64": "325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6",
    "windows_amd64": "6e7241b51e6817ea6a047693d8e6fed13b31819c9a0dd6c5a726e1592d22f6e9",
    "windows_arm64": "cadcf7ea4efe3a68728893813643cebe1185e5b1d4be5b96245f65c9a4d5ea41",
}


def install() -> None:
    system = platform.system().lower()
    cpu = platform.machine().lower()
    cpu = {"x86_64": "amd64", "aarch64": "arm64"}.get(cpu, cpu)
    target = f"{system}_{cpu}"
    if target not in SHA256:
        raise SystemExit("Install actionlint on PATH for this platform.")
    windows = system == "windows"
    suffix = "zip" if windows else "tar.gz"
    asset = f"actionlint_{VERSION}_{target}.{suffix}"
    url = f"https://github.com/rhysd/actionlint/releases/download/v{VERSION}/{asset}"
    with urllib.request.urlopen(url, timeout=45) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256[target]:
        raise SystemExit("Unexpected actionlint archive checksum.")
    exe = "actionlint.exe" if windows else "actionlint"
    if windows:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            binary = archive.read(exe)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as package:
            member = package.extractfile(exe)
            if member is None:
                raise SystemExit("Missing actionlint binary.")
            binary = member.read()
    path = Path(".edgerunners/bin") / exe
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(binary)
    path.chmod(0o755)
    print(f"Verified actionlint {VERSION} for {target}.")


if __name__ == "__main__":
    install()
