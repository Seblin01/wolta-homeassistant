# v0.59.0 - Monthly cost sensors

## What changed

- Four new sensors show the running month's electricity cost and the battery's saving:
  - Electricity cost per consumed kWh, month
  - Electricity cost per consumed kWh without battery, month
  - Average price of purchased electricity, month
  - Battery saving, month
- The per-kWh sensors use the unit `<currency>/kWh`. The saving sensor is monetary and a total with `last_reset` at the start of the month, so long-term statistics sum it per month.
- Attributes on all four: `month`, `source` and `preliminary` (they describe the running month, which is always computed from the stored flows), `through`, `days_covered`, `days_in_month`, `previous_month`, `previous_month_value`, `previous_month_source` and `previous_month_complete`. The sensors also carry attributes of their own, listed in the sensor documentation.
- The figures exclude fixed fees, so they are lower than the invoice total divided by kWh. Self-used solar counts as free.
- Energy left in the battery at the month boundary is not adjusted. `previous_month_stored_delta_kwh` on the saving sensor shows how much it was for the previous month, when that month comes from the analysis.
- The figures are estimates, not a billing basis. The battery is metered on the DC side, so inverter losses end up in the house load and narrow the gap between the figure with and without the battery. `avg_cost_consumed_month` can be negative, and each average is unavailable below 1 kWh.
- Long-term statistics for the saving sensor will not exactly match the month's final saving, because polling every 6 hours misses the end of the month and later analysis corrections never reach the statistics. For a closed month, `previous_month_value` is the better figure.
- The sensors update when the integration polls results: every 6 hours, more often while a server computation runs.
- The setup form now prefills the battery sensors when Home Assistant's Energy dashboard measures the battery per direction (Home Assistant 2026.12): charged = from grid + from solar, discharged = to home + to grid.

## What you need to do

Nothing. The sensors are created when you update.

The sensors need Wolta's server to have computed the monthly figures for your plant. Until it has, they are unavailable.

Needs Wolta API 0.136.0 or later; on an older server the sensors are created but stay unavailable.
