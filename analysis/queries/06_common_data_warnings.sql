-- Which data warnings are most common, and what do they mean?
-- no_acq_date is on every Texas parcel by design, so it is left out.
SELECT f.flag,
       COUNT(*) AS parcels,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM parcels), 1) AS pct_of_parcels,
       m.meaning
FROM parcel_flags AS f
JOIN flag_meanings AS m ON m.flag = f.flag
WHERE f.flag <> 'no_acq_date'
GROUP BY f.flag, m.meaning
ORDER BY parcels DESC, f.flag;
