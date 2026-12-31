-- How many A, B and C parcels does each county have?
SELECT c.county_name,
       p.grade,
       COUNT(*) AS parcels,
       ROUND(100.0 * COUNT(*) / c.parcels_loaded, 1) AS pct_of_county
FROM parcels AS p
JOIN counties AS c ON c.county_fips = p.county_fips
GROUP BY c.county_fips, p.grade
ORDER BY c.county_name, p.grade;
