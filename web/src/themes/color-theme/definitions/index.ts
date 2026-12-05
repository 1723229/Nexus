import type { ColorThemeDefinition, ColorThemeKey } from "../types";
import { nexusDeepsea } from "./nexus-deepsea";
import { nexusNeutral } from "./nexus-neutral";
import { nexusNeo } from "./nexus-neo";
import { lightPlus } from "./light-plus";
import { solarizedLight } from "./solarized-light";
import { paper } from "./paper";

/**
 * The theme registry.
 *
 * To add a theme: create a sibling module exporting a `ColorThemeDefinition`,
 * add its key to `ColorThemeKey` in `../types.ts`, and register it below.
 */
export const COLOR_THEMES: Record<ColorThemeKey, ColorThemeDefinition> = {
  "nexus-deepsea": nexusDeepsea,
  "nexus-neutral": nexusNeutral,
  "nexus-neo": nexusNeo,
  "light-plus": lightPlus,
  "solarized-light": solarizedLight,
  paper,
};

export const DEFAULT_COLOR_THEME: ColorThemeKey = "light-plus";

export const AVAILABLE_COLOR_THEMES = Object.entries(COLOR_THEMES).map(
  ([key, def]) => ({ key: key as ColorThemeKey, label: def.label }),
);
