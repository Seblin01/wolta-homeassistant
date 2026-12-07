# v0.59.0 - Monthly cost sensors

## What changed

- Four new sensors show the running month's electricity cost and the battery's saving:
  - Electricity cost per consumed kWh, month
  - Electricity cost per consumed kWh without battery, month
  - Average price of purchased electricity, month
  - Battery saving, month
- The per-kWh sensors use the unit `<currency>/kWh`. The saving sensor is monetary and a total with `last_reset` at the start of the month, so long-term statistics sum it per month.
- Attributes on all four: `month`, `source` (`analysis` for a month from Wolta's analysis, `preliminary` for one computed directly from the stored flows), `through`, `days_covered`, `days_in_month`, `preliminary`, `previous_month` and `previous_month_value`. The sensors also carry attributes of their own, listed in the sensor documentation.
- The figures exclude fixed fees, so they are lower than the invoice total divided by kWh. Self-used solar counts as free.
- Energy left in the battery at the month boundary is not adjusted. `stored_delta_kwh` on the saving sensor shows how much, for months from the analysis.
- The sensors update when the integration polls results: every 6 hours, more often while a server computation runs.

## What you need to do

Nothing. The sensors are created when you update.

The sensors need Wolta's server to have computed the monthly figures for your plant. Until it has, they are unavailable.

Works with the current Wolta server.
