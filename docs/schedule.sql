SELECT service_date, technician, time_window, visit, customer, status
FROM final_schedule
WHERE service_date = CURRENT_DATE + 1
ORDER BY technician, time_window;
