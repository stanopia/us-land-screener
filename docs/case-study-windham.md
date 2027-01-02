# When the score met Vermont's mountains

The ten factors and their weights were set on one flat Texas county. To see how they travel,
we ran Windham County, Vermont, with the same factors, weights and grade cutoffs: 27,009
parcels went in, and 773 were left to rank. **None earned an A.** 44 graded B and 729 C.

For comparison, we also ran a second Texas county. Bastrop, near Austin, had 2,846 parcels
left to rank: 123 A, 1,352 B and 1,371 C.

![Chart of the average share of points earned on each of ten factors. Windham earns 4% on flat land against Bastrop's 78%, 25% against 99% on tree clearing, and 6% against 38% on population growth. Most other factors are close.](images/windham-vs-bastrop.png)

## Why no A

- **Slope.** Points for flat land stop at a 10% slope. 672 of the 773 parcels (87%) are at least
  that steep, against 61 (2%) in Bastrop.
- **Trees.** 712 parcels are more than half covered by trees, against 73 in Bastrop.
- **Growth.** Half the parcels are in census tracts that didn't grow from 2021 to 2024.

Slope alone isn't the reason. With full points for flat land on every parcel, only 4 would reach
an A. The score was built for fast-growing, open country, and this is neither.

## What the top 10 look like

We checked the top 10 against USGS aerial photos, with help from AI. No one visited them.

| In the photo | Parcels |
|---|---:|
| Open farmland, some of it part wooded | 4 |
| Steep forest | 3 |
| Buildings inside the line | 2 |
| What looks like a cemetery | 1 |

**The three steep ones ranked first, second and third.** Their average slopes are 23%, 28% and
43%, too steep for most building. They got there because a road and a nearby village are worth
up to 32 points together, and flat land only 14. A low score for slope never rules a parcel out.

**The cemetery** passed because its tax record shows no building value. The owner filter looks for
words such as "cemetery" and "church", and this owner's name has neither.

## What we take from it

- **A grade isn't a national standard.** A B in Vermont and a B in Texas don't describe similar
  land. Compare ranks inside one county.
- **The weights need evidence from more than one place.** That's the next step on the
  [roadmap](../ROADMAP.md): a score learned from land that really became lots.
- **Look at a photo and the slope before anything else.** Six of these ten have a problem that
  one or the other shows.

We didn't change the weights or add a slope limit to make Windham look better. That would be
tuning to one county again.

## What the data cannot say

- Towns set their own values, in different years, so values aren't comparable between towns.
- Guilford and Stratton, and most of Dover, publish no separate building values. Their
  parcels weren't screened.
- 13 parcels had too few similar ones nearby to compare values, and 2 had no usable value.
- Not checked: zoning, Act 250 permits, title, utilities and legal road access.

Scores are leads to research, not appraisals. Data: Vermont Center for Geographic Information
parcels, 2025, and public federal maps. Run on January 2, 2027. To repeat it:
`uv run parcels run --county 50025`.
