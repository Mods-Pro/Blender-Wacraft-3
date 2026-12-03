"""
Warcraft III / Blizzard BLP Texture Decoder for Blender
Supports:
- BLP1 JPEG (literal BGRA planes; disable Pillow CMYK auto-inversion)
- BLP1 Paletted (256-color palette BGRA->RGBA, alpha_bits=0, 1, 4, 8 with separate bitstream alpha unpacking)
- BLP2 (DirectX DXT1, DXT3, DXT5, and raw uncompressed BGRA)
- Fallback loading for other formats (PNG, TGA, DDS, JPG)
"""

import io
import os
import struct
from PIL import Image
from PIL.JpegImagePlugin import JpegImageFile

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False


def jpeg_channel_layout(component_ids):
    """Classify WC3 four-plane JPEG BLP channel data.

    wc3render's decoder treats the four JPEG planes as literal B,G,R,A,
    independent of JPEG component IDs; they are not CMYK values. The returned
    second value records that no inversion is applied.
    """
    ids = tuple(int(x) for x in component_ids)
    if len(ids) == 4:
        return ('bgra', False)
    return None


def _jpeg_component_ids(jpeg_bytes):
    """Return SOF component IDs from a JPEG byte stream, if available."""
    data = bytes(jpeg_bytes)
    if len(data) < 4 or data[:2] != b'\xff\xd8':
        return None
    pos = 2
    while pos + 3 <= len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0xD9):
            continue
        if pos + 2 > len(data):
            break
        length = struct.unpack('>H', data[pos:pos + 2])[0]
        if length < 2 or pos + length > len(data):
            break
        is_sof = (0xC0 <= marker <= 0xC3 or 0xC5 <= marker <= 0xC7 or
                  0xC9 <= marker <= 0xCB or 0xCD <= marker <= 0xCF)
        if is_sof and pos + 8 <= len(data):
            count = data[pos + 7]
            end = pos + 8 + count * 3
            if end <= pos + length:
                return tuple(data[pos + 8:end:3])
        pos += length
    return None


def _jpeg_without_adobe_transform(jpeg_bytes):
    """Remove Adobe APP14 interpretation, not the literal four BLP color planes.

    Disabling CMYK;I only disables output inversion. libjpeg still uses APP14
    transform=2 to convert YCCK, unlike wc3render which decodes raw planes.
    Keep unrelated metadata and never parse marker-looking entropy after SOS.
    """
    data = bytes(jpeg_bytes)
    if not data.startswith(b'\xff\xd8'):
        return data
    output = bytearray(data[:2])
    pos = 2
    while pos < len(data):
        start = pos
        if data[pos] != 0xFF:
            return data
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos >= len(data):
            return data
        marker = data[pos]
        pos += 1
        if marker in (0xDA, 0xD9):
            output.extend(data[start:])
            return bytes(output)
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            output.extend(data[start:pos])
            continue
        if pos + 2 > len(data):
            return data
        length = struct.unpack('>H', data[pos:pos + 2])[0]
        end = pos + length
        if length < 2 or end > len(data):
            return data
        if not (marker == 0xEE and data[pos + 2:end].startswith(b'Adobe')):
            output.extend(data[start:end])
        pos = end
    return bytes(output)


def decode_blp(file_or_path):
    """
    Decodes a BLP file (path, file-like object, or bytes) into a PIL.Image (RGBA).
    """
    if isinstance(file_or_path, str):
        with open(file_or_path, 'rb') as f:
            data = f.read()
    elif hasattr(file_or_path, 'read'):
        data = file_or_path.read()
    else:
        data = bytes(file_or_path)

    if len(data) < 20:
        raise ValueError("Data too short to be a valid BLP image.")

    magic = data[:4]

    if magic == b'BLP1':
        content, alpha_bits, width, height, type_, has_mips = struct.unpack('<6I', data[4:28])
        offsets = struct.unpack('<16I', data[28:92])
        lengths = struct.unpack('<16I', data[92:156])

        if content == 0:  # JPEG compression
            jpeg_header_size = struct.unpack('<I', data[156:160])[0]
            jpeg_header = data[160:160 + jpeg_header_size]
            m0_off = offsets[0]
            m0_len = lengths[0]
            jpeg_stream = jpeg_header + data[m0_off:m0_off + m0_len]

            component_ids = _jpeg_component_ids(jpeg_stream)
            if component_ids is not None and len(component_ids) == 4:
                jpeg_stream = _jpeg_without_adobe_transform(jpeg_stream)
            jpg = JpegImageFile(io.BytesIO(jpeg_stream))
            if jpg.mode == 'CMYK':
                # Disable Pillow Adobe auto-inversion: BLP stores raw BGRA planes.
                # Pillow releases before the namedtuple Tile change expose ordinary tuples.
                tile = jpg.tile[0]
                args = tile.args if hasattr(tile, 'args') else tile[3]
                raw_args = (args[0].replace(';I', ''), args[1])
                raw_tile = (tile._replace(args=raw_args) if hasattr(tile, '_replace')
                            else tile[:3] + (raw_args,))
                jpg.tile = [raw_tile]
                b, g, r, a = jpg.split()
                if alpha_bits <= 0:
                    a = Image.new('L', (width, height), 255)
                return Image.merge('RGBA', (r, g, b, a))
            elif jpg.mode == 'RGB':
                # 3 channels in BGR order
                b, g, r = jpg.split()
                a = Image.new('L', (width, height), 255)
                return Image.merge("RGBA", (r, g, b, a))
            else:
                return jpg.convert("RGBA")

        elif content == 1:  # Paletted (indexed) compression
            pal_raw = data[156:156 + 1024]
            m0_off = offsets[0]
            m0_len = lengths[0]
            num_pixels = width * height
            alpha_off = m0_off + num_pixels

            if HAS_NUMPY:
                # Fast NumPy vectorization
                pal_bgra = np.frombuffer(pal_raw, dtype=np.uint8).reshape((256, 4))
                pal_rgba = np.empty((256, 4), dtype=np.uint8)
                pal_rgba[:, 0] = pal_bgra[:, 2]  # R
                pal_rgba[:, 1] = pal_bgra[:, 1]  # G
                pal_rgba[:, 2] = pal_bgra[:, 0]  # B
                pal_rgba[:, 3] = 255             # default Alpha

                indices = np.frombuffer(data[m0_off:m0_off + num_pixels], dtype=np.uint8)
                out_pixels = pal_rgba[indices].copy()

                if alpha_bits == 1:
                    alpha_bytes = np.frombuffer(data[alpha_off:alpha_off + (num_pixels + 7) // 8], dtype=np.uint8)
                    bits = np.unpackbits(alpha_bytes, bitorder='little')[:num_pixels]
                    out_pixels[:, 3] = bits * 255
                elif alpha_bits == 4:
                    alpha_bytes = np.frombuffer(data[alpha_off:alpha_off + (num_pixels + 1) // 2], dtype=np.uint8)
                    low = alpha_bytes & 0x0F
                    high = (alpha_bytes >> 4) & 0x0F
                    nibbles = np.empty(num_pixels, dtype=np.uint8)
                    half = num_pixels // 2
                    nibbles[0::2] = low[:half + (num_pixels % 2)]
                    nibbles[1::2] = high[:half]
                    out_pixels[:, 3] = nibbles * 17
                elif alpha_bits == 8:
                    out_pixels[:, 3] = np.frombuffer(data[alpha_off:alpha_off + num_pixels], dtype=np.uint8)
                else:
                    out_pixels[:, 3] = 255

                return Image.fromarray(out_pixels.reshape((height, width, 4)), "RGBA")

            else:
                # Pure Python fallback
                palette = []
                for i in range(256):
                    b, g, r, _ = pal_raw[i * 4:(i + 1) * 4]
                    palette.append((r, g, b))

                indices = data[m0_off:m0_off + num_pixels]
                alpha_data = data[alpha_off:]
                rgba = bytearray(num_pixels * 4)

                for i in range(num_pixels):
                    idx = indices[i]
                    r, g, b = palette[idx]
                    if alpha_bits == 0:
                        a = 255
                    elif alpha_bits == 1:
                        byte_val = alpha_data[i // 8]
                        bit = (byte_val >> (i % 8)) & 1
                        a = 255 if bit else 0
                    elif alpha_bits == 4:
                        byte_val = alpha_data[i // 2]
                        nibble = (byte_val >> ((i % 2) * 4)) & 0x0F
                        a = nibble * 17
                    elif alpha_bits == 8:
                        a = alpha_data[i]
                    else:
                        a = 255

                    rgba[i * 4 + 0] = r
                    rgba[i * 4 + 1] = g
                    rgba[i * 4 + 2] = b
                    rgba[i * 4 + 3] = a

                return Image.frombytes("RGBA", (width, height), bytes(rgba))

        else:
            raise ValueError(f"Unsupported BLP1 content type: {content}")

    elif magic == b'BLP2':
        # BLP2 (World of Warcraft / Reforged) - Pillow's BLP2 decoder handles DXT1/3/5 correctly
        im = Image.open(io.BytesIO(data))
        return im.convert("RGBA")

    else:
        # Fallback to standard Pillow format handler
        im = Image.open(io.BytesIO(data))
        return im.convert("RGBA")


def blp_to_png(blp_filepath, output_png_path):
    """
    Decodes blp_filepath and saves it to output_png_path.
    Creates parent directories if necessary.
    """
    img = decode_blp(blp_filepath)
    os.makedirs(os.path.dirname(os.path.abspath(output_png_path)), exist_ok=True)
    img.save(output_png_path, 'PNG')
    return output_png_path
