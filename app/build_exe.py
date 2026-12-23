"""Crea Jarvis.exe en la carpeta principal (junto a CLAVES.env).

Uso (con el entorno de la app):  .venv\\Scripts\\python.exe build_exe.py
Necesita PyInstaller:            .venv\\Scripts\\python.exe -m pip install pyinstaller
"""
import shutil
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent
WORK = APP / "build"
ICO = APP / "jarvis.ico"


def make_icon():
    """Icono del .exe a partir de icono_nuevo.png (la carita), recortado y redondo como el de la extensión."""
    from PIL import Image, ImageDraw
    src_path = ROOT / "icono_nuevo.png"
    if not src_path.exists():
        src_path = ROOT / "extension" / "icons" / "icon128.png"
    src = Image.open(src_path).convert("RGBA")
    if src_path.name == "icono_nuevo.png":
        rgb = src.convert("RGB")
        bg = rgb.getpixel((2, 2))
        px = rgb.load()
        dark = [(x, y) for x in range(src.width) for y in range(src.height)
                if sum(abs(a - b) for a, b in zip(px[x, y], bg)) > 90]
        cx = (min(p[0] for p in dark) + max(p[0] for p in dark)) / 2
        cy = (min(p[1] for p in dark) + max(p[1] for p in dark)) / 2
    else:
        cx, cy = src.width / 2, src.height / 2
    side = min(112, src.width, src.height)
    images = []
    for n in (16, 24, 32, 48, 64, 128, 256):
        k = side * (0.85 if n <= 24 else 1)  # en pequeño, más cerca de los ojos
        big = src.resize((n * 4, n * 4), Image.LANCZOS, box=(cx - k / 2, cy - k / 2, cx + k / 2, cy + k / 2))
        mask = Image.new("L", big.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, big.width - 1, big.height - 1), fill=255)
        big.putalpha(Image.composite(big.getchannel("A"), mask, mask))
        images.append(big.resize((n, n), Image.LANCZOS))
    images[-1].save(ICO, format="ICO", sizes=[im.size for im in images], append_images=images[:-1])


def main():
    make_icon()
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "Jarvis",
        "--icon", str(ICO), "--add-data", f"{ICO};.",
        "--distpath", str(WORK / "dist"), "--workpath", str(WORK / "work"), "--specpath", str(WORK),
        "--collect-all", "vosk", "--hidden-import", "pystray._win32", "--hidden-import", "comtypes.client",
        # openWakeWord es opcional y pesa mucho: el .exe usa Vosk
        "--exclude-module", "openwakeword", "--exclude-module", "onnxruntime", "--exclude-module", "scipy",
        "--exclude-module", "matplotlib", "--exclude-module", "pyinstaller",
        str(APP / "jarvis.py"),
    ]
    subprocess.run(cmd, check=True, cwd=APP)
    out = WORK / "dist" / "Jarvis"
    shutil.rmtree(ROOT / "_internal", ignore_errors=True)
    shutil.copytree(out / "_internal", ROOT / "_internal")
    shutil.copy2(out / "Jarvis.exe", ROOT / "Jarvis.exe")
    print(f"\nListo: {ROOT / 'Jarvis.exe'}")


if __name__ == "__main__":
    main()
