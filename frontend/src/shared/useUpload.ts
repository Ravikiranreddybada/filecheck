import { useCallback, useEffect, useRef, useState } from "react";
import { uploadFile, type Order, type UploadProgress } from "./api";
import type { ShrinkSpec } from "./shrink";

/** Upload state for one drop box: progress for the bar, a cancel button
 * (plan-ui-speed phase 2), and a local copy of the photo for the checking screen (phase 5). */
export function useUpload() {
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const ctrl = useRef<AbortController | null>(null);
  // The picked photo, shown under the scan band while the server checks it (never uploaded twice).
  const [localUrl, setLocalUrl] = useState<string | null>(null);
  useEffect(() => () => { if (localUrl) URL.revokeObjectURL(localUrl); }, [localUrl]);

  const send = useCallback(async (id: string, token: string, itemId: string, file: File, spec: ShrinkSpec): Promise<Order> => {
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setLocalUrl(file.type.startsWith("image/") ? URL.createObjectURL(file) : null);
    try {
      return await uploadFile(id, token, itemId, file, { spec, signal: c.signal, onProgress: setProgress });
    } finally {
      if (ctrl.current === c) ctrl.current = null;
      setProgress(null);
    }
  }, []);

  const cancel = useCallback(() => ctrl.current?.abort(), []);
  return { progress, send, cancel, localUrl };
}
