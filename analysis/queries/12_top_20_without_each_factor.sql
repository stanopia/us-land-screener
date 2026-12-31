-- How much does the top 20 in each county depend on any one factor?
-- Removes each factor in turn, ranks again, and counts who stays in the top 20.
WITH reranked AS (
    SELECT p.county_fips,
           s.factor,
           p.rank AS old_rank,
           ROW_NUMBER() OVER (
               PARTITION BY p.county_fips, s.factor
               ORDER BY ROUND(p.score - s.points, 2) DESC, p.gis_acres DESC, p.prop_id
           ) AS new_rank
    FROM parcels AS p
    JOIN factor_scores AS s ON s.county_fips = p.county_fips AND s.prop_id = p.prop_id
)
SELECT r.county_fips,
       f.factor_label AS factor_removed,
       SUM(CASE WHEN r.new_rank <= 20 THEN 1 ELSE 0 END) AS still_in_top_20
FROM reranked AS r
JOIN factors AS f ON f.factor = r.factor
WHERE r.old_rank <= 20
GROUP BY r.county_fips, f.factor, f.factor_label
ORDER BY r.county_fips, still_in_top_20, f.factor_label;
