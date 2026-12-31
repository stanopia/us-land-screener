-- What are the top 3 parcels near each city?
WITH ranked AS (
    SELECT county_fips, nearest_city, prop_id, score, grade, gis_acres,
           ROW_NUMBER() OVER (
               PARTITION BY county_fips, nearest_city
               ORDER BY score DESC, gis_acres DESC, prop_id
           ) AS city_rank
    FROM parcels
)
SELECT nearest_city, city_rank, prop_id, score, grade, gis_acres
FROM ranked
WHERE city_rank <= 3
ORDER BY nearest_city, county_fips, city_rank;
