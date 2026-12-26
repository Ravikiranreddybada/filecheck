import { CATEGORY_NAMES } from "./format";

/** The five document groups: the one place for their order, names, URL slugs and page layout.
 *  Home tiles, the group page and the "Choose a document" dialog all read this. */
export type GroupLayout = "gallery" | "cardgrid" | "checklist";

export interface Group {
  slug: string;
  category: string; // matches Spec.category
  short: string;
  title: string;
  blurb: string;
  icon: string;
  layout: GroupLayout;
}

// Banking and KYC first (e2e/kyc.spec.ts).
export const GROUPS: Group[] = [
  { slug: "kyc", category: "kyc", short: "Banking & KYC", title: CATEGORY_NAMES.kyc, icon: "🪪", layout: "gallery",
    blurb: "Selfies, PAN and ID card images, signatures and bank statements for loan and card apps." },
  { slug: "cards", category: "cards", short: "Cards", title: CATEGORY_NAMES.cards, icon: "💳", layout: "cardgrid",
    blurb: "Card art for Apple Pay and Google Pay, app icons, and photos for a custom card." },
  { slug: "passport-visa", category: "passport_visa", short: "Passport & visa", title: CATEGORY_NAMES.passport_visa, icon: "🛂", layout: "gallery",
    blurb: "Passport and visa photos and signatures, cropped to the official size." },
  { slug: "exams", category: "exam", short: "Exams", title: CATEGORY_NAMES.exam, icon: "📝", layout: "gallery",
    blurb: "Photo and signature for exam application forms." },
  { slug: "id-pdfs", category: "document", short: "ID PDFs", title: CATEGORY_NAMES.document, icon: "📄", layout: "checklist",
    blurb: "ID and certificate PDFs, checked and compressed to the page and size limit." },
];

export const groupBySlug = (slug?: string) => GROUPS.find((g) => g.slug === slug);
export const groupByCategory = (category: string) => GROUPS.find((g) => g.category === category);
