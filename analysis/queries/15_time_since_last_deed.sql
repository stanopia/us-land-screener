-- How long since the last deed, and does it differ by grade?
-- Counted to January 1 of the tax year. A deed is not always a sale.
WITH dated AS (
    SELECT p.grade,
           (julianday(c.tax_year || '-01-01') - julianday(k.last_deed_date)) / 365.25 AS years
    FROM parcel_checks AS k
    JOIN parcels AS p ON p.county_fips = k.county_fips AND p.prop_id = k.prop_id
    JOIN counties AS c ON c.county_fips = k.county_fips
)
SELECT grade,
       COUNT(*) AS parcels,
       SUM(CASE WHEN years IS NULL THEN 1 ELSE 0 END) AS no_deed_date,
       SUM(CASE WHEN years <= 0 THEN 1 ELSE 0 END) AS after_tax_date,
       SUM(CASE WHEN years > 20 THEN 1 ELSE 0 END) AS over_20_years,
       ROUND(100.0 * SUM(CASE WHEN years > 20 THEN 1 ELSE 0 END)
             / NULLIF(SUM(CASE WHEN years > 0 THEN 1 ELSE 0 END), 0), 1) AS pct_over_20_of_dated
FROM dated
GROUP BY grade
ORDER BY grade;
