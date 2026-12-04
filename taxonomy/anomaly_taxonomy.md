# Anomaly taxonomy (v1, draft for product-owner approval)

| Class | When it fires | Severity | Case and twin |
| --- | --- | --- | --- |
| Cyber-physical | At least one safety rule broken and cyber indicators (3+ unauthorized API attempts or 6+ control commands in 15 minutes) in the same episode | Critical if a critical rule is broken, else high | Yes |
| Physical | Safety rule broken with no cyber indicators | Highest severity among broken rules | Yes, if high or critical |
| Cyber | Cyber indicators with no rule broken | Medium | No |
| Cyber (traffic spike) | Packets at 2.5x or more of the asset median, no rule broken, no unauthorized access | Low | No |
| Behavioral | Model score 0.9 or higher with no rule broken and no cyber indicators | Medium | No |
| Data quality | Any core field missing (voltage, current, power, temperature, SOC) | Low; detection abstains | No |

Episodes: flagged readings on one asset less than 5 minutes apart are one alert. Data-quality readings form their own episodes.

Thresholds above are first-release values chosen for the synthetic data. They are product-owner decisions and should be revisited with real operator input.
