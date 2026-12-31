-- What share of the parcels entering each screening step does it remove?
SELECT county_fips,
       step,
       stage_label,
       remaining + removed AS entered,
       removed,
       ROUND(100.0 * removed / (remaining + removed), 1) AS pct_removed
FROM funnel
WHERE step > 1  -- step 1 is the starting count, so it removes nothing
ORDER BY county_fips, step;
