# Sensors

## Result sensors

Entity names are translated (English and Swedish bundled; other languages fall back to English), and HA generates entity IDs from the translated names at install time. Default IDs on an English-language instance:

| Entity | Unit | Description |
|--------|------|-------------|
| `sensor.wolta_optimisation_grade` | % | Holistic optimisation score: the share of the battery's theoretically perfect total value your actual operation captured. It is normally 0–100, but the sensor can show anything from −100 to 105. Below 0 means the battery gave a worse result than not using it at all, after wear. Appears as a **preliminary** score after about 7 days of data (server v0.43.0+) and matures at 30 days — the attributes `preliminary` and `n_days` tell you which; a preliminary score can swing from day to day. Under the own-values rule (v0.58.0+) `preliminary` is also true, for your own grade and the comparison grade on both grade sensors, while the battery's capacity is not measured yet (the capacity sensor's `state` is `preliminary`), as on wolta.se. If you have set a grade window on wolta.se, the sensor shows the grade for that window instead of the comparison grade. Once Wolta runs its own-values rule (v0.58.0+, see [Battery values](#battery-values-v0580)), your grade sits between the two: the sensor shows the window grade if you set a window, otherwise your own grade, otherwise the comparison grade. The attribute `basis` says which one (`window`, `own` or `comparison`), and `period_start` and `period_end` are the dates of the grade shown. `on_own_values` says whether the grade shown is calculated on values you entered yourself, and `own_quantities` lists which ones (for example `capacity`, `eff`). With `basis: own`, `measured_score` is the same grade calculated on Wolta's measured values instead of yours. Details that describe the comparison grade (`peer_percentile`, `peer_n`, `benchmark`, `annual_basis`, `measured_period_sek`, `measured_wear_sek`, `price_skill`, `components`, `external_control`) are on this sensor only while it shows the comparison grade; with a window set they are on `sensor.wolta_comparison_grade`. The attribute `benchmark` (`method`, `comparable`, `reasons`) says whether the comparison grade can be compared with other installations or is a grade of your own, and why (for example `no_soc`: no state-of-charge sensor; see [State of charge (SoC) monitoring](configuration.md#state-of-charge-soc-monitoring)). It is present once the server computes grades against the data-driven benchmark. From v0.58.0 the plain attribute `in_comparison` (true or false) says whether your plant is in the comparison, and `comparison_reasons` (a list of reason codes) says why the grade cannot be compared, when that is the case. `in_comparison` is also false when the comparison with others is switched off for your plant or for a copy of it on wolta.se; `comparison_reasons` is then absent, unless the grade could not be compared anyway. The two attributes describe your plant, so they are on this sensor and on `sensor.wolta_comparison_grade` whichever grade is shown. Without a battery-values rule on the server the sensor behaves as before. All price zones. |
| `sensor.wolta_comparison_grade` | % | The grade over the comparison period, the one that is compared with other installations, always the same grade whether or not you have set a grade window. The period is the last 12 full months, or less if the battery data or current control system starts later. Attributes `peer_percentile` and `peer_n` give your percentile among comparable installations and how many there are; `period_start` and `period_end` are the dates it covers; `benchmark` says whether the grade can be compared at all (and why not); from v0.58.0 `in_comparison` says whether your plant is in the comparison and `comparison_reasons` why the grade cannot be compared, next to `annual_basis`, `measured_period_sek`, `measured_wear_sek`, `price_skill`, `components` and `external_control`. |
| `sensor.wolta_battery_value_per_year` | SEK / EUR | The battery's **own** annual value — the incremental saving vs. the same plant without a battery. Measured from your actual flows once the window is **180 days** old (server v0.71.1+); before that it falls back to the modelled battery share — a short window multiplied up to a year is not an honest measured figure (a 32-day summer window has read 55 % high). Attribute `source` tells you which (`measured`/`modelled`); `plant_total_sek` carries the plant total. It is the same measured figure Wolta's economics (payback, IRR) are anchored on. Once the grade is computed against the data-driven benchmark, the grade can cover a different period than the economics, so this figure can differ from what wolta.se shows as "You captured" next to the grade. All price zones. Solar's value is **not** included — it belongs to the solar investment. |
| `sensor.wolta_plant_savings_per_year` | SEK / EUR | Total annual saving of the whole plant (solar + battery), i.e. what a combined solar-plus-battery investment earns. Attributes `battery_sek`/`solar_sek` give the split. SE zones only. |
| `sensor.wolta_internal_rate_of_return_irr` | % | IRR of the **battery investment**: the battery-only savings stream against what you paid for the battery (incremental cash-flow principle). Can be negative — that means the battery alone does not carry its cost. SE zones only. |
| `sensor.wolta_payback_time` | yr | Payback of the battery investment from the battery-only savings stream. `unknown` when the stream never repays the cost within the projection horizon. SE zones only. |
| `sensor.wolta_actual_savings_this_year` | SEK / EUR | Actual savings this year for the whole plant, solar and battery together. SE zones only. |
| `sensor.wolta_data_status` | timestamp | Last data point uploaded (diagnostic). Always available. |
| `sensor.wolta_status` | enum | Computation status: `done` / `computing` / `waiting_for_data` / `measuring_battery` / `needs_battery_input` / `error` (displayed translated). The two battery states apply only while the backend is measuring a newly declared battery — see [Setup flow](../README.md#setup-flow). Always available. The attribute `grade_withheld` is there only when Wolta's data check has rejected your data, so that no grade is shown; its value is the reason code `data_untrustworthy` (server API 0.173.0 or newer). |

A **Recompute** button lets you trigger an immediate recompute outside the automatic schedule.

Economy sensors that require the decision engine (plant savings, IRR, payback, actual savings) are only available for Swedish price zones (SE1–SE4). The grade and the measured battery value work for all supported zones.

### Battery values (v0.58.0+)

Wolta shows three grades, and they are not the same number. The comparison grade is calculated on Wolta's measured values and can be compared with other installations. Your grade is calculated on your own values. The window grade is calculated over the period you chose yourself. The grade sensor shows one of them and says which in `basis`.

When Wolta uses the own-values rule, the integration adds four diagnostic sensors. They are created on their own when the server switches rule (the integration reloads itself). If the server switches back they are no longer updated and stay in the entity registry as unavailable. They show the battery values Wolta calculates with:

| Entity | Unit | Value | Enabled by default |
|--------|------|-------|--------------------|
| `sensor.wolta_battery_capacity` | kWh | Usable capacity, after the reserve | yes |
| `sensor.wolta_battery_power` | kW | Charge and discharge power | no |
| `sensor.wolta_round_trip_efficiency` | % | Round-trip efficiency, one decimal | yes |
| `sensor.wolta_reserve` | % | The reserve in use, yours or Wolta's | no |

Attributes on all four: `state` and `source` (where the value comes from, as the codes in the tables below), `period_start` and `period_end`. When `state` is `owner`, the attributes `measured_value`, `measured_state` and `measured_source` give Wolta's own value for the same quantity, the one Wolta would use without yours (efficiency in %). Despite the name it is not always a measurement of the battery as it is today: `measured_state` and `measured_source` say whether it is measured, the measurement from before the battery's latest change, a datasheet value or an assumption, with the same codes. On the capacity sensor `measured_value` is the usable capacity, and `measured_gross_kwh` is Wolta's capacity before the reserve, when Wolta reports it that way. If a value is missing, the sensor shows `unknown` and keeps its attributes; it is `unavailable` only when the server sent no battery values at all.

The codes are shown as the server sends them, in English, and are not translated; an unknown code is passed through unchanged.

| `state` / `measured_state` | Meaning |
|----------------------------|---------|
| `owner` | Your own value. |
| `measured` | Wolta has measured the quantity from your data. |
| `preliminary` | Not measured yet, or not since the battery's latest change: the value is a stand-in (see `source`) until the measurement is ready. A grade that rests on a preliminary capacity is marked `preliminary` too. |
| `datasheet` | Wolta cannot measure the quantity on this plant: the value is the nameplate figure you gave, or an assumption (see `source`). |
| `missing` | Wolta has no value. The sensor shows `unknown`. |

| `source` / `measured_source` | Meaning |
|------------------------------|---------|
| `owner` | You entered it. |
| `soc` | Measured from the state-of-charge sensor. |
| `flows` | Measured from the battery's charge and discharge energy. |
| `source_reported` | Reported by the battery system itself (plants connected directly to Wolta). |
| `previous_stage` | The measurement from before the battery's latest change (an expansion or a replacement, entered by you or detected by Wolta). It applies until the battery has been measured again, so `state` is `preliminary`. Used only when there is no datasheet figure for the capacity; power and efficiency use it either way. |
| `datasheet` | The nameplate figure. |
| `assumed` | An assumption: 90 % round-trip efficiency, 0 % reserve. |

Your own values are set in **Configure → Settings** (see [Your own values](configuration.md#your-own-values-v0580)). A value you enter that equals Wolta's own value is not stored by the server, so the field is empty the next time you open the form; the form says so after saving (*Not saved as your own value*). A reserve equal to the floor Wolta has worked out from the state of charge (`measured_source: soc`) is the exception and is stored.

Reason codes in `comparison_reasons`, with the sentences wolta.se shows for them. The full explanation, with the numbers behind it, is on the *My battery* card on wolta.se; the integration shows the codes as they are, and an unknown code is passed through unchanged. There is no code for having switched off the comparison with others: if that is the only reason, `in_comparison` is false and `comparison_reasons` is absent.

| Code | Meaning |
|------|---------|
| `no_soc` | The plant has no state-of-charge (SoC) sensor to build the comparison on. |
| `soc_gate:window` | The state of charge covers the whole cell window, and the conversion to the usable part is not known. |
| `soc_gate:count` | The SoC data has too few discharges to measure the capacity reliably. |
| `soc_gate:spread` | The SoC data does not show an even capacity from one discharge to the next. |
| `soc_gate:roundtrip` | The SoC data gives a round-trip efficiency outside the plausible range, or has no charging or discharging to calculate on. |
| `soc_gate:method_b` | The capacity from the SoC data could not be confirmed by a second method. |
| `soc_gate:coverage` | The SoC data is not enough to measure capacity and efficiency for every battery and level in the period. |
| `multi_unit_soc` | The battery reports state of charge from several units, which Wolta could not read as one battery. The grade is therefore not compared. |
| `power_unknown` | Wolta has no measured power for the battery, only the nameplate power. The grade is therefore not compared. |
| `data_untrustworthy` | The flows from the plant failed the data check, for example swapped charge fields or an energy balance that does not add up. No grade is shown until this is corrected (server API 0.173.0 or newer; older servers show the grade but do not compare it). |
| `owner_window` | You have set a grade window of your own. |
| `reservation` | The battery is reserved for services to Svenska kraftnät. |
| `reserve_high` | The reserve in use is above 20 %. The code is only found on older stored grades. |
| `reserve_floor_high` | Wolta has worked out a reserve above 20 % from the state of charge. A reserve you have entered, or one the battery reports, does not keep the grade out of the comparison. If the reserve has applied since an earlier date, enter it on wolta.se. |
| `period_short` | The comparison period is too short. |
| `flex_share` | Too large a share of the time the battery was controlled externally. |
| `no_benchmark` | No benchmark could be built for the plant, so it is not compared. |
| `no_measured_capacity` | Wolta cannot measure the battery's capacity from the data, so the grade is calculated on the values you entered. |
| `no_measured_power` | Wolta cannot measure the battery's power from the data, so the grade is calculated on the values you entered. |

### Why battery value ≠ plant savings

Before v0.5.0 the battery-value sensor showed the whole plant's saving (solar + battery),
which overstated the battery. A battery's value is the *incremental* value versus running
the same plant without it — standard methodology in battery-retrofit economics (NREL
solar-plus-storage analyses, Solcellskollen's Swedish calculations) and investment
appraisal (incremental cash-flow principle). If you want the big number, it is still
there: `sensor.wolta_plant_savings_per_year`, correctly labelled.

## Monthly cost (v0.59.0+)

Four sensors show what electricity costs per kWh this month and what the battery has saved. They read the monthly figures Wolta's server computes for the plant, so they are `unavailable` until the server has that block for your plant. Entity IDs below are the defaults on an English-language instance.

| Entity | Unit | Description |
|--------|------|-------------|
| `sensor.wolta_electricity_cost_per_consumed_kwh_month` | SEK/kWh or EUR/kWh | What each kWh the household consumed cost this month, with the battery: net cost of purchases minus sales, divided by consumed kWh. Self-used solar counts as free. Extra attributes: `consumed_kwh`, `cost`, `cost_without_battery`. |
| `sensor.wolta_electricity_cost_per_consumed_kwh_without_battery_month` | SEK/kWh or EUR/kWh | The same figure for the same plant without the battery. |
| `sensor.wolta_average_price_of_purchased_electricity_month` | SEK/kWh or EUR/kWh | What each purchased kWh cost this month. Extra attributes: `without_battery` (the same figure without the battery), `spot_part` (the spot price part of it) and `bought_kwh`. |
| `sensor.wolta_battery_saving_month` | SEK / EUR | The battery's saving so far this month: cost without the battery minus cost with it. A total that restarts at the start of the month (it reports `last_reset`), so long-term statistics sum it per month. Extra attribute: `previous_month_stored_delta_kwh`. |

Attributes on all four:

- `month`: the month the value covers, as `YYYY-MM`.
- `source`, `preliminary`: describe the running month. Wolta always computes the running month from the stored flows, so `source` is `preliminary` and `preliminary` is true; the month is never final while it runs.
- `through`, `days_covered`, `days_in_month`: the last date the data reaches and how many of the month's days that covers.
- `previous_month`, `previous_month_value`: the previous month and this sensor's value for it.
- `previous_month_source`, `previous_month_complete`: where the previous month's figure comes from (`analysis` when Wolta's analysis covers the month, otherwise `preliminary`, computed from the stored flows) and whether it is complete. A closed month with `analysis` and `complete: true` is the final figure.

**Two ways to measure.** The cost per consumed kWh shows what the battery is worth: it is net of sales, so it can be compared with the figure without the battery. The average price of purchased electricity is for checking against the invoice. It can fall even when the battery cost money: purchases can be cheaper per kWh while more kWh are bought, because of the battery's losses. Read the saving sensor, not the purchase price, to see whether the battery paid.

**Why the figures are lower than the invoice.** Fixed fees (subscription, grid fee) are not included, and self-used solar counts as free. The figures are therefore lower than the invoice total divided by kWh.

**Update and limits.**

- The sensors update when the integration polls results (every 6 hours, more often while a server computation runs). The running month can change until Wolta has analysed it.
- The figures are estimates, not a billing basis.
- If the battery is metered on the DC side, inverter losses end up in the house load. That raises both averages and narrows the gap between the figure with and without the battery.
- `avg_cost_consumed_month` can be negative, for example in summer with a large export.
- Each average is unavailable while the month has less than 1 kWh to divide by: on the first day of the month, or when almost nothing is bought. Right after the month changes the sensors can be unavailable until the new month has flows.
- Energy left in the battery at the month boundary is not adjusted. `previous_month_stored_delta_kwh` on the saving sensor shows how much it was for the previous month, when the figure comes from the analysis; it is empty otherwise.
- Long-term statistics for the saving sensor will not match the month's final saving exactly: polling every 6 hours misses the end of the month, and later analysis corrections never reach the statistics. For a closed month, `previous_month_value` is the better figure.

## Spot price sensors

Two extra sensors show the day-ahead spot price (a third one, [*Purchase price*](#purchase-price-sensor), shows what you actually pay, including VAT, and [*Sale price*](#sale-price-and-forecast-price-sensors) what you are paid for sold electricity). They exist for the **Swedish price zones SE1–SE4 only**, because the prices are converted to SEK with Swedish VAT; for any other zone they are not created and the integration makes no price requests. They are information only: they have no connection to the optimisation grade, the economics or the data the integration uploads, and a problem with the price endpoint only makes the spot price sensors (and the purchase and sale price sensors, which share their poll) unavailable. The forecast never feeds the grade or any of the economy figures.

| Entity | Enabled by default | Description |
|--------|--------------------|-------------|
| `sensor.wolta_spot_price` | Yes | The spot price of the current quarter-hour, in SEK/kWh **excluding VAT**. The state is worked out locally from the `prices` list and flips on the quarter-hour without waiting for the next poll; it is `unavailable` when the data holds no price for the current quarter. The attribute `prices` is a list of `{start, price}` points (UTC start time, SEK/kWh excluding VAT) for today and, once it is published, tomorrow. `vat_factor` is the Swedish VAT multiplier (1.25, i.e. 25 %), so multiply a price by it for a VAT-inclusive figure. `tomorrow_complete` says whether tomorrow's prices are all published. |
| `sensor.wolta_spot_price_with_forecast` | **No** | The same state, but `prices` also carries Wolta's forecast for up to three days ahead: the quarters of tomorrow that have no published price yet, and the two days after tomorrow. Each point has `forecast: true` or `false`, and forecast points also have `horizon` (1, 2 or 3). The extra attributes `forecast_issued_at` and `forecast_accuracy` describe tomorrow's forecast, and `forecast_days` lists the issue time and accuracy of days 2 and 3. |

**Enable the forecast sensor** under *Settings → Devices & services → Wolta → entities*: open the disabled *Spot price with forecast* entity and switch it on. The two sensors poll the public Wolta price endpoint every 15 minutes and need no account or token. They are unavailable until the first data has arrived, and while Wolta has no exchange rate to convert the prices to SEK. The zone is read when the integration is set up: if you change it with *Correct the price zone* between a Swedish and a non-Swedish zone, the price sensors become unavailable until the integration is reloaded (or Home Assistant restarted); after a reload they are created, or not, to match the new zone.

**The forecast covers up to three days ahead.** `horizon` says how far ahead a forecast point is: `1` is tomorrow, `2` the day after tomorrow and `3` the day after that. Once the day-ahead prices for tomorrow are out (normally around 13:00), the published prices replace tomorrow's forecast, so forecast points never overlap real prices; from then on the forecast starts at the following day. The list may hold fewer than three forecast days, and when no forecast is available the forecast sensor has no forecast points and behaves like the plain spot price sensor. The points are in time order and no timestamp appears twice. The `horizon` values follow the server (currently 1 to 3). If a template or automation treats every `forecast: true` point as tomorrow, as was true before v0.52.0, filter on `horizon == 1`.

**The further ahead, the less certain the forecast is.** A forecast two or three days out depends on weather forecasts that are further out, so expect it to be worse than tomorrow's; use it to see the rough shape of the coming days (a windy, cheap day or a still, expensive one), not to plan around single quarters. Each day has its own issue time and accuracy. `forecast_issued_at` and `forecast_accuracy` (explained below) describe tomorrow's forecast, and the attribute `forecast_days` holds the same for the later days, without the points (those are in `prices`):

```yaml
forecast_days:
  - date: "2026-10-28"
    horizon: 2
    issued_at: "2026-10-26T09:05:00Z"
    accuracy: { basis: upstream, days: 0, window_days: 30, upstream_mae_ore_kwh: 25 }
  - date: "2026-10-29"
    horizon: 3
    issued_at: "2026-10-26T09:10:00Z"
    accuracy: { basis: upstream, days: 0, window_days: 30, upstream_mae_ore_kwh: 25 }
```

The forecast sensor makes one extra request to the public Wolta price endpoint per poll to get days 2 and 3; the plain spot price sensor makes none, so with the forecast sensor disabled nothing changes. If that extra request fails, the sensor keeps today, tomorrow and tomorrow's forecast, and `forecast_days` is an empty list until the next successful poll. `prices` holds up to roughly 400 points, which is why it is not stored by the recorder (see below).

**What the forecast is based on, and how good it is.** The forecast comes from the open-source [EpexPredictor](https://github.com/b3nn0/EpexPredictor), which predicts day-ahead prices from weather forecasts (Open-Meteo), expected generation and load (energy-charts) and recent price history. Wolta measures how good the forecast was: it compares the forecast that was actually shown before 13:00 with the prices that were then published. The attribute `forecast_accuracy` carries the result:

| Key | Meaning |
| --- | --- |
| `basis` | `wolta` when at least 14 days have been measured for that horizon, otherwise `upstream`. Days 2 and 3 are measured separately from tomorrow, so they show `upstream` for a while. |
| `days`, `window_days` | How many days Wolta has measured, and the window it looks at (30 days). |
| `mae_ore_kwh` | With `basis: wolta`: Wolta's own mean absolute error per quarter, in öre/kWh excluding VAT, over the window. `null` otherwise. |
| `peak_mae_ore_kwh` | With `basis: wolta`: the same error over the day's 8 most expensive quarters, the ones that matter most for charging and discharging decisions. `null` otherwise. |
| `upstream_mae_ore_kwh` | The predictor project's own backtest error for your zone, per horizon: in `forecast_accuracy` it is the figure for tomorrow, and inside each `forecast_days` entry it is the figure for that day's horizon. At current rates it is roughly 18–26 öre/kWh for tomorrow and about 21–29 öre/kWh for days 2 and 3 across SE1–SE4. The developers measured it with actual weather, so the real-world error is larger, and more so for days 2 and 3 than for tomorrow. |

Until Wolta has measured 14 days for a horizon, treat the upstream figure as the best available estimate for it. A forecast with this error is good for judging which hours of tomorrow are likely to be cheap or expensive; it is not a price to rely on to the öre. The `accuracy` of a later day in `forecast_days` has the same keys.

**The `prices` attribute is not stored by the recorder.** With three forecast days it holds up to roughly 400 points (about 100 per day at quarter-hour resolution) and would otherwise be written to the database on every change. Read it live from the state, for example in a template or an automation; it does not appear in the history graph.

**Source.** The `attribution` attribute comes from the server and is in Swedish. On the plain spot price sensor it names the source of the prices only. On the forecast sensor, while a forecast is present, it also names the forecast sources and links to EpexPredictor, energy-charts and Open-Meteo. The integration shows the price data as information and makes no claim about a licence for it.

For an example template that feeds the prices to EMHASS, see [Feeding the prices to EMHASS](emhass.md).

## Purchase price sensor

`sensor.wolta_purchase_price` (v0.53.0+) shows what a kilowatt-hour costs you to buy **right now**, in SEK/kWh **including VAT**, per quarter-hour. It is for controlling consumption and storage against the price you really pay (for example as the import price in EMHASS), not the market price. It is **disabled by default**; enable it like the forecast sensor, under *Settings → Devices & services → Wolta → entities* (open the disabled *Purchase price* entity and switch it on). It exists for the Swedish price zones SE1–SE4, like the spot price sensors, and is information only: it is not part of the optimisation grade, the economics or anything the integration uploads. What you are paid for sold electricity is on its own [Sale price sensor](#sale-price-and-forecast-price-sensors) (v0.54.0+), which is available independently of this one.

**What is in the price:** the spot price, plus your electricity supplier's markup, plus the energy tax (after the reduced energy tax, if you have it), plus your variable grid fee (the price of your time period in a quarter that lies in one, if your tariff has time periods), with 25 % VAT on all of it. The markup, the grid fee and the electricity contract are the ones you saved under *Configure → Settings → Tariffs* (and the time periods set on wolta.se), the same ones the grade and the economy figures use; the server works the price out from them, the integration only reads the result.

**Time periods with a price of their own (v0.54.0+, set on wolta.se).** If your network operator charges a different grid fee at some times (a time-of-use tariff: for example weekdays 06–22 from November to March, or day and night every day of the year), the grid fee has time periods with a price of their own. They are set on wolta.se, not in Home Assistant (*Configure → Link to a wolta.se account* if your plant is not linked yet): each period is a set of months, all days or weekdays (with a holiday rule), and a start and an end hour in Swedish local time. *Grid fee (transfer)* is then the price outside the periods and is required. The options form shows how many periods your grid fee and grid benefit have and never changes them. Each point in `prices` has `grid_fee`: the whole variable grid fee of that quarter in SEK/kWh excluding VAT (the period's price or the base price, plus the percentage of spot), so you can see why the price differs between quarters. The percentage of spot in the grid fee is always counted on the market's spot price, whichever contract you have.

**The electricity contract (v0.54.0+).** *Electricity contract* is the contract you have today: *Quarter-hour price* (the standard: the spot price of each quarter-hour plus your markup), *Monthly price* or *Fixed price*. While the contract that applies today has no type (no type stored, or a contract history whose today's contract has none), the form starts on *Not stated*: Wolta counts quarter-hour price until you choose. If none of your contracts has a type yet, your first choice, *Quarter-hour price* included, applies to all of your history. Saving with *Not stated* sends nothing. A markup change keeps the type not stated, in the contract history too, and your first choice then gives every contract in the history that type, each with its own markup. *Fixed price* is the exception: if any of those contracts has a markup, it was a spot contract, so the fixed price applies from today and the earlier contracts stay not stated. With *Monthly price* the price is the average of the spot price over the calendar month (the plain average of the month's spot prices: quarter-hour from October 2025, hourly before) and it is set after the month is over, so the sensor has no quarter-hour price (`reason: monthly_price_contract`); the grade and the economy figures still use the monthly average. Your retailer's cost for volume weighting is not part of that average: put it in the markup. With *Fixed price* (*Fixed price*, excluding VAT, öre/kWh, including the retailer's own markup) the price is built on that price instead of spot plus markup (the energy tax, the grid fee and VAT are added as usual). A fixed price carries no markup: Wolta removes the markup when you choose it, and the form refuses a markup typed next to a fixed price. **After your first answer, a change applies from today.** Wolta keeps a contract history: a change of the contract or the markup is added as a new contract from today, and the grade and the economy figures keep counting earlier days with the contract you had then, while forward-looking figures (payback, IRR) and the sensor use today's contract. Two first answers apply to all of your history instead, because there was no earlier answer of yours to keep: the first contract type you choose, while no contract in your history has one, and a markup you enter for the first time without changing the contract type. A contract that changed on another day, and a mistake to correct back in time, are fixed in the contract list on wolta.se, which also shows the whole history. Wolta counts per quarter-hour: a contract priced per hour is best entered as *Quarter-hour price*, and the price can then differ within the hour from what your retailer charges. Contracts that mix a fixed price and a spot price are not supported.

**What is not in the price:** fixed charges that cannot be expressed as a price per kWh: the subscription fee to your supplier and to your grid operator, the fuse fee and the power tariff (effektavgift). Contracts that mix a fixed price and a spot price are not supported (see above). If your supplier charges elcertifikat or similar per kWh, include it in your markup.

**The spot price sensors stay excluding VAT.** The two purchase price sensors, with and without forecast, include VAT, and so do the monthly cost sensors' figures per kWh. The exception is the `spot_part` attribute of the monthly average purchase price, which is excluding VAT. In the purchase price sensors' `prices` attribute `purchase` is including VAT and `spot` is the spot price **excluding VAT**, the same figure as `sensor.wolta_spot_price`. Both are SEK/kWh.

| Part | Description |
|------|-------------|
| State | The purchase price of the current quarter-hour, SEK/kWh including VAT. Worked out locally from `prices` and flips on the quarter-hour without waiting for the next poll. |
| `prices` | A list of `{start, purchase, spot, grid_fee}` points (UTC start time, SEK/kWh) for today and, once it is published, tomorrow. `purchase` is `null` for a quarter that has no price (see below). `grid_fee` is the quarter's whole variable grid fee excluding VAT (see above); it is `null` when you have not entered *Grid fee (transfer)* (the country's standard is then used, which is not your figure), when the percentage of spot cannot be counted, and from a server that does not send it. Not stored by the recorder, like the spot price lists. |
| `components` | What the price is built from: `surcharge_ore`, `grid_var_ore` and `grid_var_pct` (your tariff), the grid fee's time periods as they are applied (`grid_fee_periods` and its holiday rule `grid_fee_holidays`, both `null` without periods), today's contract (`retail_price_model`, `retail_fixed_ore`; `surcharge_ore` is `null` with a fixed price), `reduced_energy_tax` (your answer: `true`, `false` or `null` for not answered), `energy_tax_ore` (the energy tax in öre/kWh excluding VAT, after any reduction, per calendar year as `{"2026": ...}`) and `vat_factor`. |
| `reason` | `null` while the sensor has a price; otherwise why it has none (the table below). |
| `tomorrow_complete` | Whether all of tomorrow's quarters are published. |

**When the sensor has no price, `reason` says what to do.** The state is then `unknown` (not `unavailable`, because Home Assistant hides every attribute of an unavailable entity and `reason` is the point). Most fixes below are in *Configure → Settings → Tariffs* (for a view-only plant the tariff is set on wolta.se instead); the last three rows (`fx_missing`, `zone_not_supported`, `monthly_price_contract`) say what to do instead:

| `reason` | What it means and what you do |
|----------|-------------------------------|
| `tariff_not_set` | You have not entered both the grid fee and the supplier markup. Wolta does not guess them: set both under *Configure → Settings → Tariffs*. `0` counts as set. |
| `grid_fixed_missing` | Your grid fee is a percentage of spot without a fixed part. Fill in the fixed part of the grid fee (öre/kWh excluding VAT, `0` if you only have a percentage) under *Configure → Settings → Tariffs*. The *Wolta: your grid fee needs its fixed part* repair says the same. |
| `energy_tax_unconfirmed` | In SE1–SE3 Wolta needs to know whether your municipality has the reduced energy tax: answer *Reduced energy tax* under *Configure → Settings → Tariffs* (*Yes* or *No*). SE4 is not asked. |
| `fx_missing` | Wolta has no EUR/SEK exchange rate at the moment, so neither the spot price nor the purchase price can be converted. Nothing to do on your side: it comes back when the rate does. |
| `zone_not_supported` | The plant's price zone is not SE1–SE4, where Wolta prices electricity. Correct the zone under *Configure → Correct the price zone* if it is wrong. |
| `monthly_price_contract` | Your *Electricity contract* is *Monthly price*: the price is set after the month is over, so there is no quarter-hour price to show. Nothing is wrong. The sale sensors are not affected. Choose *Quarter-hour price* or *Fixed price* under *Configure → Settings → Tariffs* if that describes your contract better. |

A single quarter can also have no price (`purchase` is `null` in `prices`, and the state is `unknown` while it lasts) when Wolta does not have the energy-tax rate for that calendar year yet. It never reuses last year's tax.

The state is `unavailable` when the data is missing altogether: the Wolta server could not be reached and there is no earlier answer to fall back on, or the data is out of date. A single failed poll does not do it while the integration holds an earlier answer with prices for your zone: it keeps that answer and the sensor keeps showing the price of the current quarter-hour from it for as long as it covers that quarter-hour; when it no longer does, the state is `unavailable`. An earlier answer in which neither the purchase price nor the sale price was available (both sides have a `reason`), a changed price zone and a saved tariff change all discard the kept answer, so after those a failed fetch makes the sensor `unavailable` straight away. A Wolta server older than **API 0.118.0** does not have the endpoint and answers 404, which also shows as `unavailable`. The integration logs one line when the fetch starts failing and one when it works again, and the spot price sensors are not affected.

**One extra request, only when you use it.** While the sensor is enabled the integration asks the Wolta server for the prices once per 15-minute poll, alongside the spot price request, with your plant's token in the `Authorization` header. With the sensor disabled nothing extra is requested. Saving a changed tariff under *Configure* refreshes it straight away.

## Sale price and forecast price sensors

Three more sensors (v0.54.0+, **disabled by default**, Swedish zones SE1–SE4) read the same answer from the Wolta server as the [Purchase price sensor](#purchase-price-sensor). Enable them the same way, under *Settings → Devices & services → Wolta → entities*. They are information only: not part of the optimisation grade, the economics or anything the integration uploads. **They need a Wolta server with API 0.119.0 or later** (an older server has no sale price: the sale sensors then sit at `unknown`, and the purchase sensors work as before).

| Entity (English / Swedish instances) | Description |
|--------|-------------|
| `sensor.wolta_sale_price` / `sensor.wolta_forsaljningspris` | What you are paid for a sold kWh in the current quarter-hour, SEK/kWh **excluding VAT**. |
| `sensor.wolta_purchase_price_with_forecast` / `sensor.wolta_inkopspris_med_prognos` | The purchase price, with Wolta's forecast days added to `prices`. |
| `sensor.wolta_sale_price_with_forecast` / `sensor.wolta_forsaljningspris_med_prognos` | The sale price, with Wolta's forecast days added to `prices`. |

**What is in the sale price.** The spot price, plus the grid benefit (*nätnytta*) your network operator pays for the quarter (the fixed part, plus the percentage of spot if you entered one), plus your electricity retailer's terms (a premium or a deduction on the spot price), plus the tax reduction for micro-production that applies in the quarter's calendar year (none from 1 January 2026, when it was abolished; `components.export_credit_ore` shows the figure per year). The server works it out from the tariff you saved under *Configure → Settings → Tariffs*, with the same function the grade uses for the export price, so the sensor and the grade cannot disagree about what a sold kWh earns. The integration only reads the result. Small producers (at most 63 A and 43.5 kW) lose their exemption from feed-in fees on 1 January 2027. A network operator can then charge such a fee, and Wolta does not count it.

**Excluding VAT, for a private person.** A private person who sells at most SEK 120,000 of electricity per calendar year does not charge VAT, and the network operator does not add VAT to the grid benefit for someone who is not liable for VAT (source: Skatteverket, *Mikroproduktion av förnybar el*). The sale price is therefore without VAT, unlike the purchase price. If you are VAT-registered, the sensor is not meant for you. The `spot` in the sale price's `prices` is, as everywhere, the spot price excluding VAT.

**The grid benefit can have time periods too.** If your network operator pays a different grid benefit at some times, its time periods are set on wolta.se in the same way as the grid fee's. They are separate from the grid fee's, because an operator can use other hours and days for what it pays than for what it charges, so a quarter can lie in a period on one side only. *Grid benefit* is then the amount outside the periods and is required. Each point in `prices` has `grid_benefit` (SEK/kWh) so you can see which grid benefit a quarter used; it is the whole grid-benefit part of the sale price, its percentage of spot (*Sold electricity, percent of spot*) included, so the sale price is spot + `grid_benefit` + the retailer's terms + the tax reduction. A period covers chosen months, all days or weekdays (minus the days of a holiday rule) and an hour range, so operators with other months, weekends or several periods a day can be described too (at most six periods per list).

| Part | Description |
|------|-------------|
| State | The price of the current quarter-hour, SEK/kWh. Worked out locally from `prices` and flips on the quarter-hour without a poll. |
| `prices` | A list of points in time order, UTC `start`, SEK/kWh. Sale sensors: `{start, sale, spot, grid_benefit}` (`sale` is `null` for a quarter without a sale price). Purchase sensors: `{start, purchase, spot, grid_fee}` as above. `grid_fee` and `grid_benefit` are excluding VAT, and `null` when you have not entered the base price, when a percentage of spot cannot be counted because the spot price is missing, and from a server that does not send them. `grid_fee` includes the grid fee's percentage of spot and `grid_benefit` the grid benefit's: each is the whole grid part of its price, exactly as the server counts it. Not stored by the recorder. |
| `components` | What the prices are built from: for the sale price `grid_benefit_ore`, the grid benefit's time periods (`grid_benefit_periods` and `grid_benefit_holidays`, `null` without periods), `export_extra_ore` (the retailer's terms), `export_extra_pct` and `export_credit_ore` (per calendar year), next to the purchase price's parts. |
| `reason` | `null` while the sensor has a price; otherwise why not. On the sale sensors it is the server's `sale_reason`, on the purchase sensors the `reason` described [above](#purchase-price-sensor). |
| `tomorrow_complete` | Whether all of tomorrow's quarters are published. |

**When the sale sensor has no price, `reason` says what to do.** The state is `unknown` (not `unavailable`, for the same reason as on the purchase sensor), and it is independent of the purchase side: either price can be missing while the other works.

| `reason` | What it means and what you do |
|----------|-------------------------------|
| `grid_benefit_not_set` | You have not entered your grid benefit. Wolta does not guess it: enter it under *Configure → Settings → Tariffs* (*Grid benefit*; `0` counts as set). It is on your network operator's statement. |
| `fx_missing` | Wolta has no EUR/SEK exchange rate at the moment, so the spot price cannot be converted. It comes back when the rate does. |
| `zone_not_supported` | The plant's price zone is not SE1–SE4. |

**The two forecast sensors.** The state is the same as on the plain sensors. `prices` also carries Wolta's forecast for up to three days ahead (the days that have no published price yet), and each point has `forecast: true` or `false`; forecast points also have `horizon` (1 = tomorrow, 2 or 3). The points are in time order and no timestamp appears twice (a published price always wins over a forecast for the same quarter). They are separate sensors, as the spot price with forecast is, so that whoever reads `prices` on the plain sensors does not suddenly get forecast points. The attribute `forecast_days` lists the date, `horizon` and issue time of each forecast day, and `forecast_source` and `attribution` credit the forecast sources (EpexPredictor, energy-charts and Open-Meteo); `forecast_source` is `null` while there are no forecast days. The same uncertainty applies as for the [spot price forecast](#spot-price-sensors): the further ahead, the less certain, and a forecast price is not a price to rely on to the öre. The forecast never feeds the grade or the economy figures. `prices` holds up to roughly 400 points and is not stored by the recorder.

**One request serves all four.** The purchase price, the sale price and the two forecast sensors come from one read of the Wolta server per 15-minute poll, however many of them are enabled; with all of them disabled (the default) nothing is requested. If a poll fails, the sensors keep the last answer while it covers the current quarter-hour and then become `unavailable`, as the purchase sensor does; an earlier answer is kept when either the purchase price or the sale price in it was available. The side of such an answer that had no price (it shows `unknown` with its `reason`) is bounded the same way: once the kept answer no longer covers the current quarter-hour, that sensor becomes `unavailable` too, instead of showing an old `reason` for good.

## When sensors are unavailable

Economy sensors (plant savings, IRR, payback, actual savings) are only available for Swedish price zones (SE1–SE4). They show `unavailable` for other zones.

The four monthly cost sensors (see [Monthly cost](#monthly-cost-v0590)) have their own rules: each is `unavailable` while its value is missing, which happens when the server has no monthly figures for your plant, on a server older than API 0.136.0, below 1 kWh in the month, and right after the month changes until the new month has flows. One missing value does not affect the others.

Most sensors show `unavailable` until the first recompute run completes, which requires at least 7 days of uploaded data (the preliminary optimisation grade, server v0.43.0+). The battery-value and economy sensors (IRR, payback, actual savings) need more: a mature grade (30 days) for IRR/payback/actual savings, and a 180-day window before the battery-value sensor shows a measured figure instead of its modelled fallback. The battery-value sensor also shows the modelled fallback while Wolta reports the charge/discharge direction as reversed (see [Troubleshooting](troubleshooting.md)).

During a recompute (e.g. after changing values), sensors keep their last known values instead of flickering to `unavailable`; retained attributes carry a `computing: true` flag and `sensor.wolta_status` shows **Computing** (`computing`) until the new results land (v0.4.2+). The grade is recomputed first and the economy figures (IRR, payback, actual savings) follow a few minutes later; they hold their previous value in the meantime rather than going `unavailable` (v0.7.1+).

When Wolta's data check has rejected your data, for example because of swapped charge fields or an energy balance that does not add up, no grade is shown (server API 0.173.0 or newer). Both grade sensors are then `unavailable`, also during a recompute, and `sensor.wolta_status` has the attribute `grade_withheld`. The grade comes back by itself when the data for the period is right. See [Troubleshooting](troubleshooting.md).
