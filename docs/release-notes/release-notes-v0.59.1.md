# v0.59.1 - Corrected texts

## What changed

- **Your own values.** The settings form now says that your capacity, power and efficiency affect both your grade and the economics. The comparison with other installations is not affected.
- **Nameplate power.** The help text now says that Wolta uses it when it is higher than the measured power, so too high a figure lowers the grade.
- **External control.** The help text now explains how the grade handles periods when a flex service controls the battery, and that a large share of such time pulls the grade closer to 100.
- **Price zone.** The setup form no longer says that the zone cannot be changed. You can correct it within the same country, under Configure → Correct the price zone.
- **Change of control system.** The texts now say that you enter the earlier system and the date of the change on wolta.se.
- **State of charge.** The repair now says that without a sensor Wolta measures capacity and efficiency from the charge and discharge energy where it can, and that the grade is then not compared.
- **Comparison.** The setup form now says that your grade is included in the comparison only when it is comparable.
- **Documentation.** The sensor page explains three more reasons why a grade is not compared: `multi_unit_soc`, `reserve_floor_high` and `no_measured_power`. It also gives the grade sensor's full range, −100 to 105.

Only texts have changed. Sensors and calculations are the same.

## What you need to do

Nothing, in most cases. If you have entered a nameplate power, check that it is right. If you have changed your control system, enter the earlier system and the date on wolta.se.
