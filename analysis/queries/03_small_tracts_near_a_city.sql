-- Which parcels are 20 to 50 acres, outside city limits and within 2 miles of a city?
SELECT county_fips, prop_id, grade, score, gis_acres, nearest_city, dist_city_mi
FROM parcels
WHERE gis_acres BETWEEN 20 AND 50
  AND inside_city = 0
  AND dist_city_mi <= 2
ORDER BY score DESC, prop_id;
