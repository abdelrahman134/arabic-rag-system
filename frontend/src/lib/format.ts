import type { TFunction } from "i18next";

// Locale-aware formatting. Digits follow the DIGIT_STYLE setting for Arabic text.

const ARABIC_INDIC = "٠١٢٣٤٥٦٧٨٩";

export function toDigitStyle(text: string, style: "western" | "arabic_indic", lang: string): string {
  if (style !== "arabic_indic" || lang !== "ar") return text;
  return text.replace(/[0-9]/g, (d) => ARABIC_INDIC[Number(d)] ?? d);
}

export function formatDate(iso: string | null | undefined, lang: string): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(lang === "ar" ? "ar-SA-u-nu-latn-ca-gregory" : "en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(1)} GB`;
}

export function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`;
}

/** Citation location label: page / slide / sheet. */
export function locationLabel(
  s: { page: number | null; slide: number | null; sheet: string | null; heading_path?: string | null },
  t: TFunction,
): string {
  if (s.page) return t("chat.page", { n: s.page });
  if (s.slide) return t("chat.slide", { n: s.slide });
  if (s.sheet) return t("chat.sheet", { name: s.sheet });
  return s.heading_path ?? "";
}
