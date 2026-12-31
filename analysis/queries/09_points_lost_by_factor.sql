-- Which factors cost parcels the most points?
-- pct_of_max makes factors with different maximums comparable.
SELECT f.factor_label,
       f.max_points,
       ROUND(AVG(s.points), 2) AS avg_points,
       ROUND(AVG(f.max_points - s.points), 2) AS avg_points_lost,
       ROUND(100.0 * AVG(s.points / f.max_points), 1) AS pct_of_max
FROM factor_scores AS s
JOIN factors AS f ON f.factor = s.factor
GROUP BY f.factor, f.factor_label, f.max_points
ORDER BY avg_points_lost DESC;
