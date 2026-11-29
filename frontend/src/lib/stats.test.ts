import { describe, expect, it } from "vitest";
import { fmt, mean, pairedDifference, sd, summarize, tCritical95 } from "./stats";

describe("statistics helpers", () => {
  it("computes mean and sample standard deviation", () => {
    expect(mean([1, 2, 3, 4])).toBe(2.5);
    expect(sd([2, 4, 4, 4, 5, 5, 7, 9])).toBeCloseTo(2.13809, 4); // n-1 denominator
    expect(Number.isNaN(sd([1]))).toBe(true);
  });

  it("uses Student's t quantiles", () => {
    expect(tCritical95(1)).toBe(12.706);
    expect(tCritical95(4)).toBe(2.776);
    expect(tCritical95(30)).toBe(2.042);
    expect(tCritical95(1000)).toBe(1.96);
    expect(Number.isNaN(tCritical95(0))).toBe(true);
  });

  it("builds a 95% t-interval (hand-checked)", () => {
    // n = 5, mean 3, sd = sqrt(2.5) = 1.5811, half-width = 2.776 * 1.5811 / sqrt(5) = 1.963
    const s = summarize([1, 2, 3, 4, 5])!;
    expect(s.n).toBe(5);
    expect(s.mean).toBe(3);
    expect(s.low!).toBeCloseTo(3 - 1.963, 3);
    expect(s.high!).toBeCloseTo(3 + 1.963, 3);
  });

  it("has no interval for a single value and ignores non-finite values", () => {
    expect(summarize([4])).toMatchObject({ n: 1, mean: 4, low: null, high: null });
    expect(summarize([Number.NaN, 2, 4])).toMatchObject({ n: 2, mean: 3 });
    expect(summarize([])).toBeNull();
  });

  it("pairs differences by index (common random numbers)", () => {
    const d = pairedDifference([1, 2, 3], [2, 3, 4.5])!;
    expect(d.mean).toBeCloseTo((1 + 1 + 1.5) / 3, 10);
    expect(() => pairedDifference([1], [1, 2])).toThrow();
  });

  it("formats missing values as a dash, never as zero", () => {
    expect(fmt(null)).toBe("—");
    expect(fmt(Number.NaN)).toBe("—");
    expect(fmt(1234.567, 1)).toBe("1,234.6");
  });
});
