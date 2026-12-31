-- For parcels with no state land-use code, what does the county's own roll say?
SELECT p.county_fips,
       k.land_use_check,
       COUNT(*) AS parcels,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY p.county_fips), 1) AS pct,
       SUM(CASE WHEN p.grade = 'A' THEN 1 ELSE 0 END) AS a_parcels
FROM parcel_checks AS k
JOIN parcels AS p ON p.county_fips = k.county_fips AND p.prop_id = k.prop_id
WHERE k.state_code_blank = 1
GROUP BY p.county_fips, k.land_use_check
ORDER BY p.county_fips, parcels DESC;
