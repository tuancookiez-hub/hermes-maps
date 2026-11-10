// Line maths with no map dependency, so it can be tested without a browser.

/** The first `share` (0 to 1) of a line, measured along its length in degrees. Good enough to animate. */
export function partialLine(points, share) {
  if (share >= 1 || points.length < 2) return points
  const lengths = points.slice(1).map((point, i) => Math.hypot(point[0] - points[i][0], point[1] - points[i][1]))
  let left = lengths.reduce((sum, length) => sum + length, 0) * Math.max(share, 0)
  const line = [points[0]]
  for (let i = 0; i < lengths.length; i++) {
    if (left >= lengths[i]) {
      line.push(points[i + 1])
      left -= lengths[i]
      continue
    }
    const t = lengths[i] ? left / lengths[i] : 0
    line.push([points[i][0] + (points[i + 1][0] - points[i][0]) * t, points[i][1] + (points[i + 1][1] - points[i][1]) * t])
    break
  }
  return line.length > 1 ? line : [points[0], points[0]]
}
