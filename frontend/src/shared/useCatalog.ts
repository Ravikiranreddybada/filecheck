import { useEffect, useState } from "react";
import { getSamples, getSpecs, type Sample, type Spec } from "./api";

let cache: Promise<[Spec[], Sample[]]> | null = null;
const load = () => (cache ??= Promise.all([getSpecs(), getSamples().catch(() => [] as Sample[])]).catch((e) => { cache = null; throw e; }));

/** Specs and samples, fetched once per page load and shared by Home, the group page and All specs. */
export function useCatalog() {
  const [state, setState] = useState<{ specs: Spec[] | null; samples: Sample[]; error: string | null }>({ specs: null, samples: [], error: null });
  useEffect(() => {
    let live = true;
    load().then(([specs, samples]) => live && setState({ specs, samples, error: null }))
      .catch((e: Error) => live && setState({ specs: null, samples: [], error: e.message }));
    return () => { live = false; };
  }, []);
  return state;
}
