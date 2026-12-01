import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import ar from "./locales/ar.json";
import en from "./locales/en.json";

export type Lang = "ar" | "en";
const PREF_KEY = "rag.lang";

export function storedLanguage(): Lang | null {
  try {
    const v = window.localStorage.getItem(PREF_KEY);
    return v === "ar" || v === "en" ? v : null;
  } catch {
    return null;
  }
}

/** Switch UI language and page direction (Arabic RTL, English LTR). */
export function applyLanguage(lang: Lang): void {
  void i18n.changeLanguage(lang);
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  try {
    window.localStorage.setItem(PREF_KEY, lang);
  } catch {
    /* storage unavailable: preference lasts for this page only */
  }
}

void i18n.use(initReactI18next).init({
  resources: { ar: { translation: ar }, en: { translation: en } },
  lng: storedLanguage() ?? "ar",
  fallbackLng: "ar",
  interpolation: { escapeValue: false },
  returnNull: false,
});

export default i18n;
