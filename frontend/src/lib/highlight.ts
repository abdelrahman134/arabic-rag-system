// Find which parts of a unit a cited excerpt came from, so the viewer can highlight them.
// Matching is on normalised word overlap (Arabic diacritics/alef/yaa/taa-marbuta folded),
// because the excerpt is chunk text, not a byte-exact slice of the unit.

export function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/[ً-ٰٟـ]/g, "") // harakat, superscript alef, tatweel
    .replace(/[إأآٱ]/g, "ا")
    .replace(/ى/g, "ي")
    .replace(/ة/g, "ه")
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));
}

export function words(text: string): string[] {
  return normalize(text).match(/[\p{L}\p{N}]+/gu) ?? [];
}

/** Share of a block's words that occur in the excerpt (0..1). */
export function overlap(block: string, excerptWords: Set<string>): number {
  const w = words(block);
  if (w.length === 0) return 0;
  return w.filter((x) => excerptWords.has(x)).length / w.length;
}

/** Indexes of the blocks that belong to the excerpt (best match always included). */
export function matchBlocks(blocks: string[], excerpt: string, threshold = 0.6): number[] {
  const ex = new Set(words(excerpt));
  if (ex.size === 0) return [];
  const scores = blocks.map((b) => overlap(b, ex));
  const best = scores.reduce((bi, s, i) => (s > (scores[bi] ?? 0) ? i : bi), 0);
  const hits = scores.flatMap((s, i) => (s >= threshold && words(blocks[i] ?? "").length >= 2 ? [i] : []));
  if ((scores[best] ?? 0) > 0 && !hits.includes(best)) hits.push(best);
  return hits.sort((a, b) => a - b);
}
