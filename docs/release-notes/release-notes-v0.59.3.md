# v0.59.3 - No grade while the data check rejects your data

## What changed

- **No old grade.** From Wolta API 0.173.0, no grade is shown while Wolta's data check has rejected your metering data, for example because the charge and discharge sensors are swapped or the energy balance does not add up. Both grade sensors are then unavailable. Before, the earlier grade could come back during a recompute.
- **The reason is on the status sensor.** `sensor.wolta_status` gets the attribute `grade_withheld` with the value `data_untrustworthy` when this is why there is no grade.
- **Repairs.** The repairs about the energy balance and about swapped charging and discharging now say that no grade is shown until the data is right. They used to say that you still saw your grade, or that it was only kept out of the comparison.

Your data is still uploaded and stored. The grade comes back by itself when the data for the period is right.

## What you need to do

Nothing, in most cases. If you have one of these repairs, follow it to correct the sensors. An automation or a card that uses a grade sensor should handle that it can be unavailable.
