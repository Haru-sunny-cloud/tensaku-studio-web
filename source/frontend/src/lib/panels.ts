/** これより狭い窓では、左の一覧を横に並べず、上に重ねて出す */
export const NARROW = 900;

export const between = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));
