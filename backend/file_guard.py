"""Reject active PDF features and malformed images. Optional local clamd INSTREAM."""
import os
import re
import socket
import struct
import zlib

from fastapi import HTTPException


def png_ok(data):
    pos = 8
    image = False
    while pos+12 <= len(data):
        length = int.from_bytes(data[pos:pos+4], "big")
        end = pos+8+length
        kind = data[pos+4:pos+8]
        if end+4 > len(data) or zlib.crc32(data[pos+4:end]) != int.from_bytes(data[end:end+4], "big"):
            return False
        if pos == 8:
            if kind != b"IHDR" or length != 13:
                return False
            w, h = struct.unpack_from(">II", data, pos+8)
            if not 0 < w*h <= 40000000:
                return False
        if kind == b"IDAT" and length:
            image = True
        if kind == b"IEND":
            return image and not length and end+4 == len(data)
        pos = end+4
    return False


def gif_ok(data):
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 14 or b"\x3b" not in data[-16:]:
        return False
    width, height = struct.unpack_from("<HH", data, 6)
    return 0 < width * height <= 40000000


def webp_ok(data):
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False
    return abs(int.from_bytes(data[4:8], "little") - (len(data) - 8)) <= 1


def bmp_ok(data):
    if len(data) < 26 or data[:2] != b"BM":
        return False
    header = int.from_bytes(data[14:18], "little")
    if header == 12:
        width, height = struct.unpack_from("<HH", data, 18)
    elif header >= 40:
        width, height = struct.unpack_from("<ii", data, 18)
    else:
        return False
    return 0 < abs(width) * abs(height) <= 40000000


def inspect_upload(data, ext):
    if ext == "pdf":
        names = re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes([int(m[1],16)]), data)
        if re.search(rb"/(?:JavaScript|JS|Launch|OpenAction|AA|EmbeddedFile|RichMedia|XFA|Encrypt|ObjStm)\b", names, re.I):
            raise HTTPException(400, "PDF 含主动内容、加密或压缩对象，请导出为普通静态 PDF")
        if b"startxref" not in data or b"endobj" not in data:
            raise HTTPException(400, "PDF 结构不完整")
    if ext == "png" and not png_ok(data):
        raise HTTPException(400, "PNG 数据损坏或像素过多")
    if ext in ("jpg", "jpeg") and (b"\xff\xda" not in data or not re.search(rb"\xff[\xc0-\xc3]", data)):
        raise HTTPException(400, "JPEG 结构不完整")
    if ext == "gif" and not gif_ok(data):
        raise HTTPException(400, "GIF 数据损坏或像素过多")
    if ext == "webp" and not webp_ok(data):
        raise HTTPException(400, "WebP 数据损坏")
    if ext == "bmp" and not bmp_ok(data):
        raise HTTPException(400, "BMP 数据损坏或像素过多")
    path = os.getenv("CLAMD_SOCKET")
    if not path:
        return
    if not hasattr(socket, "AF_UNIX"):
        raise HTTPException(503, "当前环境不支持本地扫描服务")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(10)
            sock.connect(path)
            sock.sendall(b"zINSTREAM\0")
            for offset in range(0,len(data),65536):
                part = data[offset:offset+65536]
                sock.sendall(struct.pack(">I",len(part))+part)
            sock.sendall(bytes(4))
            result = sock.makefile("rb").read(1024).rstrip(b"\0")
            if result.endswith(b" FOUND"):
                raise HTTPException(400, "附件未通过病毒检测")
            if result != b"stream: OK":
                raise OSError
    except OSError:
        raise HTTPException(503, "病毒检测暂不可用，请稍后重试")
