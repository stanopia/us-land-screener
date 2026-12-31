-- Do bigger parcels score better?
SELECT CASE
           WHEN gis_acres < 25 THEN '1. 10 to 25 acres'
           WHEN gis_acres < 50 THEN '2. 25 to 50 acres'
           WHEN gis_acres < 100 THEN '3. 50 to 100 acres'
           ELSE '4. 100 to 200 acres'
       END AS size_band,
       COUNT(*) AS parcels,
       ROUND(AVG(score), 1) AS avg_score,
       ROUND(100.0 * SUM(CASE WHEN grade = 'A' THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_a
FROM parcels
GROUP BY size_band
ORDER BY size_band;
