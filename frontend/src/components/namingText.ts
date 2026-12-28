import type { PathStatus, PathTemplate, SavedNaming } from '../api';

/** Unsaved edits, with the saved version they started from. */
export interface NamingDraft {
  version: number;
  template: PathTemplate;
}

export const STATUS_WORDS: Record<PathStatus, string> = {
  moves: 'Would change',
  unchanged: 'No change',
  clash: 'Clash',
  no_title: 'No title, so left alone',
  reserved: 'Reserved folder, so left alone',
};

/** What the editor shows before anything has been changed. */
export function startingTemplate(saved: SavedNaming): PathTemplate {
  // A space after each comma, so the list reads normally in its text box.
  const articles = saved.template.articles.map((word, i) => (i ? ` ${word}` : word));
  return { ...saved.template, articles };
}

/** The template as sent: the article list is kept as typed until then. */
export function cleanTemplate(template: PathTemplate): PathTemplate {
  return { ...template, articles: template.articles.map((word) => word.trim()).filter(Boolean) };
}

export function sameTemplate(a: PathTemplate, b: PathTemplate): boolean {
  // Field by field, because the server's key order need not be ours.
  const parts = (t: PathTemplate) => {
    const c = cleanTemplate(t);
    return JSON.stringify([
      c.folder.preset, c.folder.pattern, c.filename.preset, c.filename.pattern, c.track_digits, c.replacement,
      c.articles, c.article_style, c.max_name_bytes,
      c.fallbacks.artist, c.fallbacks.album, c.fallbacks.year, c.fallbacks.genre,
    ]);
  };
  return parts(a) === parts(b);
}
