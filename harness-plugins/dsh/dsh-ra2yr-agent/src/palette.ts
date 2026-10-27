/**
 * The lobby colour table behind `spawn.ini`'s `Color=` slot value.
 *
 * Two independent sources agree on the mapping: ModEnc's `[Colors]` page lists
 * the multiplayer colour IDs and names, and the vendored engine header
 * `vendor/ra2yrcpp/3rdparty/YRpp/ColorScheme.h` pins the same colours to their
 * indices in the engine's colour-scheme table. That second number is the
 * `color_scheme` the score screen reports, which is why it is kept here.
 *
 * The exact RGB of each colour lives in `rulesmd.ini`'s `[Colors]` section,
 * inside the game's MIX archives, so no swatch is shipped: a preview stays
 * pending until the values are read out and verified.
 *
 * @module dsh-ra2yr-agent/palette
 */

/** One selectable lobby colour. */
export interface PlayerColor {
  /** Value written to `spawn.ini` as `Color=`. */
  index: number
  /** Name used by the game and by the modding documentation. */
  name: string
  /** Index in the engine's colour-scheme table, as reported by `match_scores`. */
  scheme: number
}

/** Lobby colours 0–7; `8` is the special/random entry and has no scheme. */
export const PLAYER_COLORS: readonly PlayerColor[] = [
  { index: 0, name: '金黄', scheme: 3 },
  { index: 1, name: '深红', scheme: 11 },
  { index: 2, name: '深蓝', scheme: 21 },
  { index: 3, name: '深绿', scheme: 29 },
  { index: 4, name: '橙色', scheme: 13 },
  { index: 5, name: '深天蓝', scheme: 25 },
  { index: 6, name: '紫色', scheme: 17 },
  { index: 7, name: '品红', scheme: 15 },
]

/** Value the spawner treats as random/special. */
export const RANDOM_COLOR_INDEX = 8
