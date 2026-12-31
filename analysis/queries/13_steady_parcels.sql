-- Which parcels rank well whichever single factor is removed?
-- worst_rank is a parcel's lowest place across the ten re-rankings and the original.
WITH reranked AS (
    SELECT p.county_fips,
           p.prop_id,
           p.rank,
           ROW_NUMBER() OVER (
               PARTITION BY p.county_fips, s.factor
               ORDER BY ROUND(p.score - s.points, 2) DESC, p.gis_acres DESC, p.prop_id
           ) AS new_rank
    FROM parcels AS p
    JOIN factor_scores AS s ON s.county_fips = p.county_fips AND s.prop_id = p.prop_id
),
steady AS (
    SELECT county_fips, prop_id, MAX(rank, MAX(new_rank)) AS worst_rank
    FROM reranked
    GROUP BY county_fips, prop_id, rank
)
SELECT p.county_fips, p.prop_id, p.rank, s.worst_rank, p.score, p.nearest_city, p.gis_acres,
       k.land_use_check, k.last_deed_date,
       EXISTS (
           SELECT 1 FROM parcel_flags AS f
           WHERE f.county_fips = p.county_fips AND f.prop_id = p.prop_id AND f.flag = 'value_suspect'
       ) AS value_is_suspicious
FROM steady AS s
JOIN parcels AS p ON p.county_fips = s.county_fips AND p.prop_id = s.prop_id
LEFT JOIN parcel_checks AS k ON k.county_fips = p.county_fips AND k.prop_id = p.prop_id
WHERE s.worst_rank <= 200
ORDER BY p.county_fips, s.worst_rank;
