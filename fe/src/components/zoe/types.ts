/** One pose of Zoe: the SVG for the dark and the light theme, animated and still. */
export interface ZoeThemes {
  dark: string;
  light: string;
}

export interface ZoeArt {
  animated: ZoeThemes;
  /** Null for `talking` and `working`: they have no still file, so their animation is stopped. */
  still: ZoeThemes | null;
}
