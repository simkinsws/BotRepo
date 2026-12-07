/* The locally selected screenshot (spec 10.2-10.3): checked by size, magic bytes and header dimensions before the
   browser decodes it, then by its decoded size. The image stays in memory as one object URL, created from the checked
   bytes with the sniffed content type (never the file name) and revoked on replace, remove and unmount. Nothing is
   uploaded or written to disk. */
import { useCallback, useEffect, useRef, useState } from "react";
import { IMAGE_MAX_BYTES, type ImageKind, checkDecoded, checkImageBytes } from "../state/imageValidation";

export interface LocalImage { url: string; name: string; size: number; width: number; height: number; kind: ImageKind }

export function useLocalImage(onLoaded?: () => void) {
  const [img, setImg] = useState<LocalImage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const urlRef = useRef<string | null>(null);
  const token = useRef(0);
  const loaded = useRef(onLoaded);
  loaded.current = onLoaded;

  const release = () => {
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = null;
  };
  useEffect(() => () => { token.current += 1; release(); }, []);

  const load = useCallback(async (file: Blob, name: string) => {
    const t = ++token.current;
    const stale = () => t !== token.current;
    setBusy(true);
    setError(null);
    try {
      // the size is checked before anything is read
      if (file.size <= 0 || file.size > IMAGE_MAX_BYTES) { setError(file.size <= 0 ? "The file is empty." : "The file is larger than 10 MiB."); return; }
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (stale()) return;
      const c = checkImageBytes(file.size, bytes);
      if (!c.ok) { setError(c.error); return; }
      const url = URL.createObjectURL(new Blob([bytes], { type: `image/${c.kind}` }));
      const el = new Image();
      el.src = url;
      try { await el.decode(); } catch {
        URL.revokeObjectURL(url);
        if (!stale()) setError("The image could not be decoded.");
        return;
      }
      if (stale()) { URL.revokeObjectURL(url); return; }
      const err = checkDecoded(c, { width: el.naturalWidth, height: el.naturalHeight });
      if (err) { URL.revokeObjectURL(url); setError(err); return; }
      release();
      urlRef.current = url;
      setImg({ url, name: name || "Pasted image", size: file.size, width: el.naturalWidth, height: el.naturalHeight, kind: c.kind });
      loaded.current?.();
    } catch {
      if (!stale()) setError("The file could not be read.");
    } finally {
      if (!stale()) setBusy(false);
    }
  }, []);

  const remove = useCallback(() => {
    token.current += 1;
    release();
    setImg(null);
    setError(null);
    setBusy(false);
  }, []);

  return { img, error, busy, load, remove, setError };
}
