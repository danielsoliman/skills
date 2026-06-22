# Time Scale Calibration Guide

## How the extractor maps Visio x-coordinates to calendar dates

The main schedule page in a Visio TSLD uses x-coordinates (inches from left edge) to represent dates. The extractor auto-detects this mapping by:

1. **Finding year labels** on the background page (any page with text like `2026`, `2027`, etc.)
2. **Recording their PinX positions** (center of each year label shape)
3. **Computing year bounds**: each year's x-range = [this year's label x, next year's label x]
4. **Using calendar-proportional month fractions**: months are sized proportionally to their day count

## When auto-detection works well
- The .vsdx has a background/template page with clearly positioned year labels
- The time scale is proportional to real calendar time (standard for most TSLD templates)
- Year labels are text shapes (not images or embedded objects)

## When to manually calibrate
If auto-detection fails or dates look wrong (off by more than a week), provide the year bounds manually. To do this, note the PinX positions of year label shapes from the Visio page XML and set them in the script call.

## Verifying calibration
After extraction, check a few activities whose start/finish dates you know from the diagram:
- If all dates are consistently off by the same amount, the year start position is wrong
- If dates within a month are wrong but the month is right, the month fraction is slightly off
- Calendar-proportional month fracs are accurate to ±3 days for most diagrams

## Known calibrations
| Project | Year range | Notes |
|---------|------------|-------|
| CCWPB 2026-06-22 | 2026–2032 | Calibrated from background page; matches labels to ±1 day |

## Month fraction formula
```python
DAYS_PER_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
total = sum(DAYS_PER_MONTH)  # 365 (or 366 for leap year)
month_fracs = [cumulative_days[i] / total for i in range(12)]
```