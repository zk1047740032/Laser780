"""从矢量原稿生成含多尺寸图像的 Windows 程序图标。"""

import struct
from pathlib import Path

from PyQt5.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtSvg import QSvgRenderer


ASSETS = Path(__file__).resolve().parents[1] / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def main():
    renderer = QSvgRenderer(str(ASSETS / "laser780.svg"))
    if not renderer.isValid():
        raise ValueError("图标 SVG 无法读取")

    images = []
    for size in SIZES:
        image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing, True)
        renderer.render(painter)
        painter.end()

        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise OSError(f"无法生成 {size} 像素图标")
        buffer.close()
        images.append(bytes(data))

    header = struct.pack("<HHH", 0, 1, len(images))
    entries = []
    offset = len(header) + len(images) * 16
    for size, payload in zip(SIZES, images):
        entries.append(struct.pack("<BBBBHHII", size % 256, size % 256,
                                   0, 0, 1, 32, len(payload), offset))
        offset += len(payload)
    (ASSETS / "laser780.ico").write_bytes(header + b"".join(entries + images))
    (ASSETS / "laser780.png").write_bytes(images[-1])


if __name__ == "__main__":
    main()
