import { useState } from "react";
import { Link, useParams } from "react-router";
import { groupBySlug } from "../shared/groups";
import { useCatalog } from "../shared/useCatalog";
import { Card, ErrorText, Shell, Spinner } from "../shared/ui";
import { ChooseDocument } from "./ChooseDocument";
import { CardArtGrid, PdfChecklist, PhotoGallery } from "./GroupLayouts";

const LAYOUT = { gallery: PhotoGallery, cardgrid: CardArtGrid, checklist: PdfChecklist };

/** One group: a shared frame (back link, title, blurb) and a body laid out to suit what is in it. */
export function GroupPage() {
  const group = groupBySlug(useParams().slug);
  const { specs, samples, error } = useCatalog();
  const [choosing, setChoosing] = useState(false);

  if (!group) {
    return <Shell><Card><h1 className="text-xl font-bold">Group not found</h1><Link to="/" className="mt-2 inline-block font-semibold text-brand underline">Back to home</Link></Card></Shell>;
  }
  const list = (specs ?? []).filter((s) => s.category === group.category);
  const Body = LAYOUT[group.layout];

  return (
    <Shell wide>
      <Link to="/" className="text-sm font-medium text-brand underline">← All groups</Link>
      <header className="mb-6 mt-3 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl"><span aria-hidden className="mr-2">{group.icon}</span>{group.short}</h1>
          <p className="mt-2 max-w-xl text-muted">{group.blurb}</p>
        </div>
        {list.length > 1 && (
          <button type="button" onClick={() => setChoosing(true)} data-testid="group-compare"
            className="min-h-11 rounded-full px-5 text-sm font-semibold text-brand ring-1 ring-line hover:ring-brand-2">
            Compare before and after
          </button>
        )}
      </header>

      <ErrorText error={error} />
      {!specs && !error && <div className="py-10 text-center text-muted"><Spinner /></div>}
      {specs && list.length === 0 && (
        <Card><p className="text-muted">Coming soon. <Link to="/" className="font-semibold text-brand underline">Back to home</Link></p></Card>
      )}
      {list.length > 0 && <Body specs={list} samples={samples} />}
      <ChooseDocument specs={specs ?? []} samples={samples} open={choosing} onClose={() => setChoosing(false)} start={list[0]?.code} />
    </Shell>
  );
}
