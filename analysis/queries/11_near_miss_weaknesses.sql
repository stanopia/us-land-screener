-- Which B parcels are within 5 points of an A, and what holds them back?
-- RANK keeps ties, so a parcel with two equally weak factors counts under both,
-- and the percentages add up to more than 100.
WITH near_miss AS (
    SELECT county_fips, prop_id
    FROM parcels
    WHERE grade = 'B' AND score >= 65
),
weakness AS (
    SELECT n.county_fips, n.prop_id, f.factor_label,
           RANK() OVER (
               PARTITION BY n.county_fips, n.prop_id
               ORDER BY s.points / f.max_points
           ) AS weak_rank
    FROM near_miss AS n
    JOIN factor_scores AS s ON s.county_fips = n.county_fips AND s.prop_id = n.prop_id
    JOIN factors AS f ON f.factor = s.factor
)
SELECT factor_label,
       COUNT(*) AS parcels_weakest_here,
       (SELECT COUNT(*) FROM near_miss) AS near_miss_parcels,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM near_miss), 1) AS pct_of_near_miss
FROM weakness
WHERE weak_rank = 1
GROUP BY factor_label
ORDER BY parcels_weakest_here DESC, factor_label;
