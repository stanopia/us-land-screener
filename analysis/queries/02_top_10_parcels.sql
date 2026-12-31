-- Which 10 parcels score highest, and where are they?
-- Uses score, not rank, because rank restarts in each county.
SELECT county_fips, prop_id, score, gis_acres, nearest_city, dist_city_mi, nearest_major_road
FROM parcels
ORDER BY score DESC, gis_acres DESC, prop_id
LIMIT 10;
