-- What is the average appraised value per acre by grade, leaving out suspicious values?
WITH checked AS (
    SELECT p.grade,
           p.value_per_acre,
           EXISTS (
               SELECT 1 FROM parcel_flags AS f
               WHERE f.county_fips = p.county_fips
                 AND f.prop_id = p.prop_id
                 AND f.flag = 'value_suspect'
           ) AS is_suspect
    FROM parcels AS p
)
SELECT grade,
       SUM(is_suspect) AS left_out,
       ROUND(AVG(CASE WHEN is_suspect = 0 THEN value_per_acre END)) AS avg_value_per_acre,
       ROUND(AVG(value_per_acre)) AS avg_if_nothing_left_out
FROM checked
GROUP BY grade
ORDER BY grade;
