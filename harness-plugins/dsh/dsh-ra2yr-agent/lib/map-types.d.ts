/** Browser-safe metadata returned by the map catalog. */
export interface MapEntry {
    path: string;
    fileName: string;
    name: string;
    startingPoints: number;
    waypoints: number[];
    hasPreview: boolean;
}
