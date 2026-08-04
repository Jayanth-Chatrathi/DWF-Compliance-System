import { createContext, useContext, useEffect, useState } from "react";
import { translations } from "./translations";

const LanguageContext = createContext(null);

function lookup(dict, path) {
  return path.split(".").reduce((acc, key) => (acc && typeof acc === "object" ? acc[key] : undefined), dict);
}

function interpolate(str, vars) {
  if (!vars) return str;
  return str.replace(/\{\{(\w+)\}\}/g, (_, key) => (vars[key] !== undefined ? vars[key] : `{{${key}}}`));
}

function getInitialLang() {
  const saved = window.localStorage.getItem("dwf_ui_lang");
  if (saved === "en" || saved === "ar") return saved;
  // No explicit choice yet — follow the browser's language, same pattern
  // as the theme toggle following prefers-color-scheme.
  const browserLang = (navigator.language || "").toLowerCase();
  return browserLang.startsWith("ar") ? "ar" : "en";
}

export function LanguageProvider({ children }) {
  const [lang, setLang] = useState(getInitialLang);
  const dir = lang === "ar" ? "rtl" : "ltr";

  useEffect(() => {
    document.documentElement.setAttribute("lang", lang);
    document.documentElement.setAttribute("dir", dir);
    window.localStorage.setItem("dwf_ui_lang", lang);
  }, [lang, dir]);

  function t(key, vars) {
    const value = lookup(translations[lang], key) ?? lookup(translations.en, key);
    if (value === undefined) return key;
    return typeof value === "string" ? interpolate(value, vars) : value;
  }

  function toggleLang() {
    setLang((prev) => (prev === "en" ? "ar" : "en"));
  }

  return (
    <LanguageContext.Provider value={{ lang, setLang, toggleLang, t, dir }}>
      {children}
    </LanguageContext.Provider>
  );
}

export function useLanguage() {
  const ctx = useContext(LanguageContext);
  if (!ctx) throw new Error("useLanguage must be used within a LanguageProvider");
  return ctx;
}
