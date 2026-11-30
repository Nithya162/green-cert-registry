# Data Checker evaluation

- Data: bundled synthetic sample (sunny_farm_hourly.csv, 14 days hourly)
- Farm capacity: 500 kW
- Fake share per run: 10%, runs (random seeds): 50
- Readings checked: 16800 (1243 fake, 15557 genuine)

| Fake type | Caught | Total | Detection rate |
|---|---|---|---|
| night | 449 | 449 | 100.0% |
| double | 184 | 184 | 100.0% |
| spike | 414 | 414 | 100.0% |
| subtle | 1 | 196 | 0.5% |

**Overall detection rate (recall): 84.3%**  
**Precision: 100.0%**  
**False positive rate on genuine readings: 0.00%** (0 of 15557)
