/* Local screenshot checks (spec 10.2): PNG, JPEG or WebP by their magic bytes (never by the file name), at most
   10 MiB, at most 4096 x 4096. The header dimensions are checked before the browser decodes the image, and the decoded
   size is checked again afterwards. Pure functions; the image stays in memory and is never uploaded or saved. */

export const IMAGE_MAX_BYTES = 10 * 1024 * 1024;
export const IMAGE_MAX_DIM = 4096;
export const ACCEPTED_TYPES = "image/png,image/jpeg,image/webp";

export type ImageKind = "png" | "jpeg" | "webp";
export interface Dimensions { width: number; height: number }
export type ImageCheck = { ok: true; kind: ImageKind; width: number; height: number } | { ok: false; error: string };

const ascii = (b: Uint8Array, at: number, n: number): string => String.fromCharCode(...b.subarray(at, at + n));

export function sniffImage(b: Uint8Array): ImageKind | "bmp" | null {
  if (b.length >= 8 && b[0] === 0x89 && ascii(b, 1, 3) === "PNG" && b[4] === 0x0d && b[5] === 0x0a && b[6] === 0x1a && b[7] === 0x0a) return "png";
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "jpeg";
  if (b.length >= 12 && ascii(b, 0, 4) === "RIFF" && ascii(b, 8, 4) === "WEBP") return "webp";
  if (b.length >= 2 && b[0] === 0x42 && b[1] === 0x4d) return "bmp";
  return null;
}

/** The width and height written in the file header, or null when the header is incomplete or corrupt. */
export function headerDimensions(b: Uint8Array, kind: ImageKind): Dimensions | null {
  const be16 = (i: number) => (b[i] << 8) | b[i + 1];
  const be32 = (i: number) => ((b[i] << 24) >>> 0) + (b[i + 1] << 16) + (b[i + 2] << 8) + b[i + 3];
  if (kind === "png") {
    if (b.length < 24 || ascii(b, 12, 4) !== "IHDR") return null;
    return { width: be32(16), height: be32(20) };
  }
  if (kind === "jpeg") {
    let i = 2;
    while (i + 3 < b.length) {
      if (b[i] !== 0xff) return null;
      const m = b[i + 1];
      if (m === 0xff) { i += 1; continue; }                                  // fill byte
      if (m === 0xd8 || m === 0x01 || (m >= 0xd0 && m <= 0xd7)) { i += 2; continue; }   // standalone markers
      if (m === 0xd9 || m === 0xda) return null;                             // end / scan before a frame header
      const len = be16(i + 2);
      if (len < 2) return null;
      if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) {
        if (i + 8 >= b.length) return null;
        return { width: be16(i + 7), height: be16(i + 5) };
      }
      i += 2 + len;
    }
    return null;
  }
  // WebP: the first chunk after "WEBP" is VP8, VP8L or VP8X
  if (b.length < 30) return null;
  const chunk = ascii(b, 12, 4);
  if (chunk === "VP8 ") {
    if (b[23] !== 0x9d || b[24] !== 0x01 || b[25] !== 0x2a) return null;
    return { width: (b[26] | (b[27] << 8)) & 0x3fff, height: (b[28] | (b[29] << 8)) & 0x3fff };
  }
  if (chunk === "VP8L") {
    if (b[20] !== 0x2f) return null;
    return { width: 1 + (((b[22] & 0x3f) << 8) | b[21]), height: 1 + (((b[24] & 0x0f) << 10) | (b[23] << 2) | ((b[22] & 0xc0) >> 6)) };
  }
  if (chunk === "VP8X") {
    return { width: 1 + (b[24] | (b[25] << 8) | (b[26] << 16)), height: 1 + (b[27] | (b[28] << 8) | (b[29] << 16)) };
  }
  return null;
}

export const dimensionError = (d: Dimensions): string | null =>
  d.width < 1 || d.height < 1 ? "The image has no pixels."
    : d.width > IMAGE_MAX_DIM || d.height > IMAGE_MAX_DIM
      ? `The image is ${d.width} × ${d.height}; the maximum is ${IMAGE_MAX_DIM} × ${IMAGE_MAX_DIM}.` : null;

/** Size, content type and header dimensions. `size` is the file size in bytes; `bytes` its content (or a prefix). */
export function checkImageBytes(size: number, bytes: Uint8Array): ImageCheck {
  if (size <= 0) return { ok: false, error: "The file is empty." };
  if (size > IMAGE_MAX_BYTES) return { ok: false, error: "The file is larger than 10 MiB." };
  const kind = sniffImage(bytes);
  if (kind === "bmp") return { ok: false, error: "BMP images are not supported. Use PNG, JPEG or WebP." };
  if (!kind) return { ok: false, error: "Unsupported file format. Use a PNG, JPEG or WebP image." };
  const d = headerDimensions(bytes, kind);
  if (!d) return { ok: false, error: "The image header is incomplete or damaged." };
  const err = dimensionError(d);
  if (err) return { ok: false, error: err };
  return { ok: true, kind, ...d };
}

/** After decoding: the decoded size must also be within the limit and match the header (swapped is allowed: the
    browser applies a JPEG's EXIF orientation). */
export function checkDecoded(header: Dimensions, decoded: Dimensions): string | null {
  const err = dimensionError(decoded);
  if (err) return err;
  const same = decoded.width === header.width && decoded.height === header.height;
  const swapped = decoded.width === header.height && decoded.height === header.width;
  return same || swapped ? null : "The decoded image does not match its header.";
}
