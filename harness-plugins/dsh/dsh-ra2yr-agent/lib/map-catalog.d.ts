import type { MapEntry } from './map-types.js';
export type { MapEntry } from './map-types.js';
/** Scan only immediate ordinary .map files. Bad individual files are reported, not fatal. */
export declare function scanMaps(directory: string): {
    maps: MapEntry[];
    warnings: string[];
};
/** Return a PNG data URL for one valid immediate map; missing sidecars return null. */
export declare function readMapPreview(directory: string, mapPath: string): string | null;
