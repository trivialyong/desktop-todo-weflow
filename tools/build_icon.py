"""Build Windows icons from the user's supplied owl image."""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop import create_application
from PySide6.QtCore import Qt, QBuffer, QIODevice, QRectF
from PySide6.QtGui import QImage, QPainter, QPainterPath


def main():
    application = create_application()
    source_path = ROOT/"assets/app-source.png"
    source = QImage(str(source_path if source_path.exists() else ROOT/"桌面日程.jpg"))
    if source.isNull():
        raise RuntimeError("Cannot load 桌面日程.jpg")
    # Render the supplied card into an alpha-backed rounded square at high
    # resolution first, then downsample for smooth transparent corner edges.
    master = QImage(1024, 1024, QImage.Format.Format_ARGB32)
    master.fill(Qt.GlobalColor.transparent)
    painter = QPainter(master)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0,0,1024,1024),240,240)
    painter.setClipPath(path)
    painter.drawImage(QRectF(0,0,1024,1024), source)
    painter.end()
    sizes = [16,24,32,48,64,128,256]
    frames = []
    for size in sizes:
        image = master.scaled(size,size,Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_ARGB32)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer,"PNG")
        frames.append(bytes(buffer.data()))
        if size in (32,256):
            image.save(str(ROOT/f"assets/app-{size}.png"))
    header = struct.pack("<HHH",0,1,len(sizes))
    offset = 6 + 16*len(sizes)
    directory = b""
    for size,frame in zip(sizes,frames):
        directory += struct.pack("<BBBBHHII",size%256,size%256,0,0,1,32,len(frame),offset)
        offset += len(frame)
    icon = header+directory+b"".join(frames)
    (ROOT/"assets/app.ico").write_bytes(icon)
    # A new icon path also invalidates Explorer's old shortcut icon cache.
    (ROOT/"assets/app-rounded.ico").write_bytes(icon)
    print("Built app.ico (16–256 px) and PNG previews")


if __name__=="__main__":
    main()
