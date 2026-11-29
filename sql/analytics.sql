-- Example queries against data/kernellab.db (sqlite3 data/kernellab.db < sql/analytics.sql).

-- 1. Average CPU waiting time per algorithm across every stored workload.
SELECT r.algorithm, COUNT(*) AS runs, ROUND(AVG(m.value), 2) AS avg_waiting_time
FROM runs r
JOIN metrics m ON m.run_id = r.id
WHERE r.module = 'cpu' AND m.metric_name = 'avg_waiting_time'
GROUP BY r.algorithm
ORDER BY avg_waiting_time;

-- 2. Best page-replacement algorithm per workload (fewest faults), using a window function.
SELECT workload_id, algorithm, faults
FROM (
    SELECT r.workload_id, r.algorithm, m.value AS faults,
           RANK() OVER (PARTITION BY r.workload_id ORDER BY m.value) AS rnk
    FROM runs r
    JOIN metrics m ON m.run_id = r.id AND m.metric_name = 'page_faults'
    WHERE r.module = 'vm'
)
WHERE rnk = 1
ORDER BY workload_id;

-- 3. How far each memory algorithm is from the best utilization on the same workload.
SELECT r.workload_id, r.algorithm, ROUND(m.value, 4) AS utilization,
       ROUND(MAX(m.value) OVER (PARTITION BY r.workload_id) - m.value, 4) AS gap_to_best
FROM runs r
JOIN metrics m ON m.run_id = r.id AND m.metric_name = 'utilization'
WHERE r.module = 'memory'
ORDER BY r.workload_id, gap_to_best;

-- 4. Event volume per run (how much work each simulation traced).
SELECT r.id, r.module, r.algorithm, COUNT(e.id) AS events
FROM runs r
LEFT JOIN events e ON e.run_id = r.id
GROUP BY r.id
ORDER BY events DESC
LIMIT 10;

-- 5. Confirm the lookup indexes are used.
EXPLAIN QUERY PLAN
SELECT * FROM runs WHERE workload_id = 1 AND module = 'cpu';
