-- Among cities with at least 80 nearby parcels, which has the highest share of A grades?
-- The minimum keeps a city with a handful of parcels from topping the list by luck.
SELECT nearest_city,
       COUNT(*) AS parcels,
       SUM(CASE WHEN grade = 'A' THEN 1 ELSE 0 END) AS a_parcels,
       ROUND(100.0 * SUM(CASE WHEN grade = 'A' THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_a
FROM parcels
GROUP BY county_fips, nearest_city
HAVING COUNT(*) >= 80
ORDER BY pct_a DESC, nearest_city;
